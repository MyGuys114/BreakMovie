#include <cstdint>
#include <cstring>
#include <string>

extern "C" {
#include <libavformat/avformat.h>
#include <libavcodec/avcodec.h>
#include <libavutil/audio_fifo.h>
#include <libavutil/channel_layout.h>
#include <libavutil/imgutils.h>
#include <libavutil/opt.h>
#include <libswresample/swresample.h>
#include <libswscale/swscale.h>
}

#ifdef _WIN32
#define BMK_EXPORT __declspec(dllexport)
#else
#define BMK_EXPORT
#endif

namespace {

struct Exporter {
    AVFormatContext* fmt = nullptr;
    AVCodecContext* codec = nullptr;
    AVStream* stream = nullptr;
    SwsContext* sws = nullptr;
    AVFrame* frame = nullptr;      // YUV420P frame handed to the encoder
    AVFrame* src = nullptr;        // RGB24 frame we copy the caller bytes into
    AVPacket* packet = nullptr;
    unsigned char* src_buffer = nullptr;
    int width = 0;
    int height = 0;
    long long frames = 0;
    bool header_written = false;
    // 音频侧（TODO 音频编码）：AAC 编码器、FIFO 缓冲、s16 到 fltp 的转换。
    // Audio side (TODO audio encoding): AAC encoder, FIFO buffer, s16 to fltp conversion.
    AVCodecContext* acodec = nullptr;
    AVStream* astream = nullptr;
    AVAudioFifo* afifo = nullptr;
    SwrContext* aswr = nullptr;
    AVFrame* aframe = nullptr;
    AVPacket* apacket = nullptr;
    int audio_rate = 0;
    int audio_channels = 0;
    long long audio_frames = 0;
    std::string error;
};

void set_error(Exporter* e, const std::string& message) {
    e->error = message;
}

void set_error(Exporter* e, const std::string& message, int av_err) {
    char buf[AV_ERROR_MAX_STRING_SIZE] = {0};
    av_strerror(av_err, buf, sizeof(buf));
    e->error = message + ": " + buf;
}

void free_exporter(Exporter* e) {
    if (e->apacket) av_packet_free(&e->apacket);
    if (e->aframe) av_frame_free(&e->aframe);
    if (e->aswr) swr_free(&e->aswr);
    if (e->afifo) av_audio_fifo_free(e->afifo);
    if (e->acodec) avcodec_free_context(&e->acodec);
    if (e->packet) {
        av_packet_free(&e->packet);
    }
    if (e->src) {
        av_frame_free(&e->src);
    }
    if (e->frame) {
        av_frame_free(&e->frame);
    }
    if (e->src_buffer) {
        av_freep(&e->src_buffer);
    }
    if (e->sws) {
        sws_freeContext(e->sws);
    }
    if (e->codec) {
        avcodec_free_context(&e->codec);
    }
    if (e->fmt) {
        if (e->fmt->pb && !(e->fmt->oformat->flags & AVFMT_NOFILE)) {
            avio_closep(&e->fmt->pb);
        }
        avformat_free_context(e->fmt);
    }
    delete e;
}

// Packet timestamp: encoder time_base -> stream time_base, rounded.
long long rescale_pts(Exporter* e, long long pts) {
    AVRational from = e->codec->time_base;
    AVRational to = e->stream->time_base;
    return av_rescale_q(pts, from, to);
}

int write_packet(Exporter* e, AVPacket* packet) {
    av_packet_rescale_ts(packet, e->codec->time_base, e->stream->time_base);
    packet->stream_index = e->stream->index;
    int ret = av_interleaved_write_frame(e->fmt, packet);
    if (ret < 0) {
        set_error(e, "cannot write packet", ret);
        return ret;
    }
    return 0;
}


// 打开阶段失败时把错误留在全局里，并把 handle 释放掉（Python 侧拿到 NULL 就能报错）。
// On a failure while opening, keep the error in the global slot and free the handle
// (Python gets NULL and can report the reason).
std::string g_open_error;

Exporter* fail_open(Exporter* e) {
    if (e) {
        g_open_error = e->error;
        free_exporter(e);
    }
    return nullptr;
}

}  // namespace

extern "C" {

BMK_EXPORT void* bmk_export_open(const char* path, int width, int height,
                                 double fps, const char* codec_name,
                                 int audio_rate, int audio_channels,
                                 int quality, int audio_bitrate) {
    if (!path || width <= 0 || height <= 0 || fps <= 0.0) {
        return nullptr;
    }
    Exporter* e = new Exporter();
    e->width = width;
    e->height = height;

    AVRational frame_rate = av_d2q(fps, 1000000);
    if (avformat_alloc_output_context2(&e->fmt, nullptr, nullptr, path) < 0 || !e->fmt) {
        set_error(e, "cannot guess output format from file name");
        return fail_open(e);
    }
    // Prefer libopenh264 (BSD-2, ships with the LGPL build); fall back to
    // the native mpeg4 encoder so export never depends on one codec.
    const AVCodec* codec = nullptr;
    if (codec_name && codec_name[0]) {
        codec = avcodec_find_encoder_by_name(codec_name);
        if (!codec) {
            set_error(e, std::string("encoder not found: ") + codec_name);
            return fail_open(e);
        }
    } else {
        codec = avcodec_find_encoder_by_name("libopenh264");
        if (!codec) {
            codec = avcodec_find_encoder(AV_CODEC_ID_MPEG4);
        }
    }
    if (!codec) {
        set_error(e, "no usable video encoder in this FFmpeg build");
        return fail_open(e);
    }

    e->stream = avformat_new_stream(e->fmt, nullptr);
    if (!e->stream) {
        set_error(e, "cannot create stream");
        return fail_open(e);
    }
    e->codec = avcodec_alloc_context3(codec);
    if (!e->codec) {
        set_error(e, "cannot allocate encoder context");
        return fail_open(e);
    }
    e->codec->width = width;
    e->codec->height = height;
    e->codec->pix_fmt = AV_PIX_FMT_YUV420P;
    e->codec->time_base = av_inv_q(frame_rate);
    e->codec->framerate = frame_rate;
    e->codec->gop_size = 12 * (frame_rate.num / (frame_rate.den > 0 ? frame_rate.den : 1));
    if (e->codec->gop_size < 1) {
        e->codec->gop_size = 12;
    }
    // Bitrate: raw pixels/20 by default, scaled by `quality` (0..100, 50 = the default).
    // That default keeps output size modest on low-end machines. quality <= 0 means
    // "unset" and behaves exactly like before, so old callers keep the same output size.
    double scale = 1.0;
    if (quality > 0) {
        if (quality > 100) {
            quality = 100;
        }
        scale = 0.25 + (static_cast<double>(quality) / 100.0) * 1.5;   // 0 -> 0.25x, 50 -> 1.0x, 100 -> 1.75x
    }
    e->codec->bit_rate = static_cast<int64_t>(static_cast<double>(width) * height * fps / 20.0 * scale);
    if (e->codec->bit_rate < 200000) {
        e->codec->bit_rate = 200000;
    }
    if (e->fmt->oformat->flags & AVFMT_GLOBALHEADER) {
        e->codec->flags |= AV_CODEC_FLAG_GLOBAL_HEADER;
    }

    int ret = avcodec_open2(e->codec, codec, nullptr);
    if (ret < 0) {
        set_error(e, "cannot open encoder", ret);
        return fail_open(e);
    }
    ret = avcodec_parameters_from_context(e->stream->codecpar, e->codec);
    if (ret < 0) {
        set_error(e, "cannot copy codec parameters", ret);
        return fail_open(e);
    }
    e->stream->time_base = e->codec->time_base;
    // 让 muxer 知道帧率，末帧的时长才算得出来。否则 stts 里最后一个样本 duration = 0，
    // 25fps 时最后那一帧就解不出来，见编码后的帧数自检。
    // Tell the muxer the frame rate so the last frame's duration can be computed. Otherwise
    // the last sample in stts has duration = 0, and at 25fps that frame cannot be decoded.
    // See the frame-count self check after encoding.
    e->stream->avg_frame_rate = frame_rate;
    e->stream->r_frame_rate = frame_rate;

    // 音频流，只有 audio_rate > 0 时才带：AAC 编码加 FIFO 缓冲（TODO 音频编码）。
    // Audio stream, only when audio_rate > 0: AAC encode plus FIFO buffer (TODO audio encoding).
    if (audio_rate > 0 && audio_channels > 0) {
        const AVCodec* aac = avcodec_find_encoder(AV_CODEC_ID_AAC);
        if (!aac) {
            set_error(e, "no AAC encoder in this FFmpeg build");
            return fail_open(e);
        }
        e->astream = avformat_new_stream(e->fmt, nullptr);
        if (!e->astream) {
            set_error(e, "cannot create audio stream");
            return fail_open(e);
        }
        e->acodec = avcodec_alloc_context3(aac);
        if (!e->acodec) {
            set_error(e, "cannot allocate audio encoder");
            return fail_open(e);
        }
        e->acodec->sample_rate = audio_rate;
        av_channel_layout_default(&e->acodec->ch_layout, audio_channels);
        // FFmpeg 8 起 AVCodec 不再直接给 sample_fmts，要走 avcodec_get_supported_config
        // Since FFmpeg 8, AVCodec no longer exposes sample_fmts directly; go through
        // avcodec_get_supported_config instead.
        const void* supported_fmts = nullptr;
        int supported_count = 0;
        avcodec_get_supported_config(e->acodec, aac, AV_CODEC_CONFIG_SAMPLE_FORMAT, 0,
                                     &supported_fmts, &supported_count);
        e->acodec->sample_fmt = (supported_fmts && supported_count > 0)
            ? static_cast<const enum AVSampleFormat*>(supported_fmts)[0]
            : AV_SAMPLE_FMT_FLTP;
        // 音频码率由调用方给出，0 表示原来的行为 128 kbps。
        // The audio bitrate comes from the caller; 0 means the old behaviour of 128 kbps.
    e->acodec->bit_rate = audio_bitrate > 0 ? audio_bitrate : 128000;
        e->acodec->time_base = AVRational{1, audio_rate};
        if (e->fmt->oformat->flags & AVFMT_GLOBALHEADER) {
            e->acodec->flags |= AV_CODEC_FLAG_GLOBAL_HEADER;
        }
        int aret = avcodec_open2(e->acodec, aac, nullptr);
        if (aret < 0) {
            set_error(e, "cannot open AAC encoder", aret);
            return fail_open(e);
        }
        aret = avcodec_parameters_from_context(e->astream->codecpar, e->acodec);
        if (aret < 0) {
            set_error(e, "cannot copy audio parameters", aret);
            return fail_open(e);
        }
        e->astream->time_base = AVRational{1, audio_rate};
        e->afifo = av_audio_fifo_alloc(AV_SAMPLE_FMT_S16, audio_channels, 4096);
        AVChannelLayout layout;
        av_channel_layout_default(&layout, audio_channels);
        aret = swr_alloc_set_opts2(&e->aswr, &layout, e->acodec->sample_fmt, audio_rate,
                                   &layout, AV_SAMPLE_FMT_S16, audio_rate, 0, nullptr);
        av_channel_layout_uninit(&layout);
        if (aret < 0 || swr_init(e->aswr) < 0) {
            set_error(e, "cannot configure audio converter");
            return fail_open(e);
        }
        e->aframe = av_frame_alloc();
        e->aframe->format = e->acodec->sample_fmt;
        e->aframe->sample_rate = audio_rate;
        av_channel_layout_default(&e->aframe->ch_layout, audio_channels);
        e->aframe->nb_samples = e->acodec->frame_size > 0 ? e->acodec->frame_size : 1024;
        if (av_frame_get_buffer(e->aframe, 0) < 0) {
            set_error(e, "cannot allocate audio frame");
            return fail_open(e);
        }
        e->apacket = av_packet_alloc();
        e->audio_rate = audio_rate;
        e->audio_channels = audio_channels;
    }

    if (!(e->fmt->oformat->flags & AVFMT_NOFILE)) {
        ret = avio_open(&e->fmt->pb, path, AVIO_FLAG_WRITE);
        if (ret < 0) {
            set_error(e, "cannot open output file", ret);
            return fail_open(e);
        }
    }
    ret = avformat_write_header(e->fmt, nullptr);
    if (ret < 0) {
        set_error(e, "cannot write header", ret);
        return fail_open(e);
    }
    e->header_written = true;

    e->sws = sws_getContext(width, height, AV_PIX_FMT_RGB24,
                            width, height, AV_PIX_FMT_YUV420P,
                            SWS_BILINEAR, nullptr, nullptr, nullptr);
    if (!e->sws) {
        set_error(e, "cannot create colour converter");
        return fail_open(e);
    }
    e->frame = av_frame_alloc();
    e->frame->format = AV_PIX_FMT_YUV420P;
    e->frame->width = width;
    e->frame->height = height;
    if (av_frame_get_buffer(e->frame, 32) < 0) {
        set_error(e, "cannot allocate frame buffer");
        return fail_open(e);
    }
    e->src = av_frame_alloc();
    e->src->format = AV_PIX_FMT_RGB24;
    e->src->width = width;
    e->src->height = height;
    if (av_frame_get_buffer(e->src, 1) < 0) {
        set_error(e, "cannot allocate input buffer");
        return fail_open(e);
    }
    e->packet = av_packet_alloc();
    return e;  // 成功 / success
}

BMK_EXPORT int bmk_export_frame(void* handle, const unsigned char* rgb24) {
    if (!handle || !rgb24) {
        return -1;
    }
    Exporter* e = static_cast<Exporter*>(handle);
    if (!e->header_written || !e->codec) {
        set_error(e, "exporter is not ready: " + e->error);
        return -1;
    }
    // Copy the caller frame into the input frame (row by row: linesize may be padded).
    const int row_bytes = e->width * 3;
    for (int y = 0; y < e->height; ++y) {
        std::memcpy(e->src->data[0] + static_cast<size_t>(y) * e->src->linesize[0],
                    rgb24 + static_cast<size_t>(y) * row_bytes, row_bytes);
    }
    sws_scale(e->sws, e->src->data, e->src->linesize, 0, e->height,
              e->frame->data, e->frame->linesize);
    e->frame->pts = e->frames++;

    int ret = avcodec_send_frame(e->codec, e->frame);
    if (ret < 0) {
        set_error(e, "cannot send frame", ret);
        return -1;
    }
    while (true) {
        ret = avcodec_receive_packet(e->codec, e->packet);
        if (ret == AVERROR(EAGAIN) || ret == AVERROR_EOF) {
            break;
        }
        if (ret < 0) {
            set_error(e, "cannot receive packet", ret);
            return -1;
        }
        if (write_packet(e, e->packet) < 0) {
            return -1;
        }
        av_packet_unref(e->packet);
    }
    return 1;
}

// 编码一小块音频：从 FIFO 取 nb_samples 个 S16 采样，转成编码器格式，再写出包。
// Encode a small chunk of audio: pull nb_samples S16 samples from the FIFO, convert them
// to the encoder's sample format, then write the packet.
int encode_audio_chunk(Exporter* e, int nb_samples) {
    size_t bytes = static_cast<size_t>(nb_samples) * e->audio_channels * sizeof(short);
    short* in_buffer = static_cast<short*>(av_malloc(bytes));
    if (!in_buffer) {
        set_error(e, "out of memory for audio buffer");
        return -1;
    }
    const void* in_ptrs[1] = {static_cast<const void*>(in_buffer)};
    int read = av_audio_fifo_read(e->afifo, const_cast<void**>(in_ptrs), nb_samples);
    if (read < nb_samples) {
        // 不够一帧：补静音（尾帧用）
        // Not a full frame yet: pad with silence (used for the tail frame).
        std::memset(in_buffer + static_cast<size_t>(read) * e->audio_channels, 0,
                    bytes - static_cast<size_t>(read) * e->audio_channels * sizeof(short));
    }
    const uint8_t* in_data[1] = {reinterpret_cast<const uint8_t*>(in_buffer)};
    int got = swr_convert(e->aswr, e->aframe->data, nb_samples, in_data, nb_samples);
    av_free(in_buffer);
    if (got < 0) {
        set_error(e, "audio convert failed");
        return -1;
    }
    e->aframe->nb_samples = got;
    e->aframe->pts = e->audio_frames;
    e->audio_frames += got;
    int ret = avcodec_send_frame(e->acodec, e->aframe);
    if (ret < 0) {
        set_error(e, "cannot send audio frame", ret);
        return -1;
    }
    while (true) {
        ret = avcodec_receive_packet(e->acodec, e->apacket);
        if (ret == AVERROR(EAGAIN) || ret == AVERROR_EOF) {
            break;
        }
        if (ret < 0) {
            set_error(e, "cannot receive audio packet", ret);
            return -1;
        }
        e->apacket->stream_index = e->astream->index;
        av_packet_rescale_ts(e->apacket, e->acodec->time_base, e->astream->time_base);
        if (av_interleaved_write_frame(e->fmt, e->apacket) < 0) {
            set_error(e, "cannot write audio packet");
            return -1;
        }
        av_packet_unref(e->apacket);
    }
    return 0;
}

BMK_EXPORT int bmk_export_audio(void* handle, const short* samples, int nb_samples) {
    if (!handle || !samples || nb_samples <= 0) {
        return -1;
    }
    Exporter* e = static_cast<Exporter*>(handle);
    if (!e->acodec || !e->afifo) {
        return 0;                       // 这个导出没开音频：静默忽略 / audio is off for this export: ignore silently
    }
    const void* in_ptrs[1] = {static_cast<const void*>(samples)};
    if (av_audio_fifo_write(e->afifo, const_cast<void**>(in_ptrs), nb_samples) < nb_samples) {
        set_error(e, "cannot buffer audio samples");
        return -1;
    }
    int frame_size = e->aframe->nb_samples;
    while (av_audio_fifo_size(e->afifo) >= frame_size) {
        if (encode_audio_chunk(e, frame_size) < 0) {
            return -1;
        }
    }
    return 1;
}

BMK_EXPORT int bmk_export_close(void* handle) {
    if (!handle) {
        return 0;
    }
    Exporter* e = static_cast<Exporter*>(handle);
    int ok = 1;
    if (e->header_written && e->acodec) {
        // 把 FIFO 里剩下的采样补成一帧写掉，再 flush 编码器
        // Pad the samples left in the FIFO into one last frame, write it, then flush the encoder.
        int rest = av_audio_fifo_size(e->afifo);
        if (rest > 0 && e->afifo && encode_audio_chunk(e, e->aframe->nb_samples) < 0) {
            ok = 0;
        }
        if (avcodec_send_frame(e->acodec, nullptr) >= 0) {
            while (avcodec_receive_packet(e->acodec, e->apacket) == 0) {
                e->apacket->stream_index = e->astream->index;
                av_packet_rescale_ts(e->apacket, e->acodec->time_base, e->astream->time_base);
                if (av_interleaved_write_frame(e->fmt, e->apacket) < 0) {
                    ok = 0;
                    break;
                }
                av_packet_unref(e->apacket);
            }
        }
    }
    if (e->header_written && e->codec) {
        // Flush whatever the encoder still holds.
        if (avcodec_send_frame(e->codec, nullptr) >= 0) {
            while (avcodec_receive_packet(e->codec, e->packet) == 0) {
                if (write_packet(e, e->packet) < 0) {
                    ok = 0;
                    break;
                }
                av_packet_unref(e->packet);
            }
        }
        if (ok && av_write_trailer(e->fmt) < 0) {
            set_error(e, "cannot write trailer");
            ok = 0;
        }
    }
    free_exporter(e);
    return ok;
}

BMK_EXPORT const char* bmk_export_error(void* handle) {
    if (!handle) {
        return g_open_error.c_str();
    }
    Exporter* e = static_cast<Exporter*>(handle);
    return e->error.c_str();
}

BMK_EXPORT int bmk_export_frames(void* handle) {
    if (!handle) {
        return 0;
    }
    Exporter* e = static_cast<Exporter*>(handle);
    return static_cast<int>(e->frames);
}

// Scale one RGB24 frame to another size (bilinear, via swscale). Used when a
// clip's source resolution differs from the export resolution.
BMK_EXPORT int bmk_scale_rgb24(const unsigned char* src, int sw, int sh,
                               unsigned char* dst, int dw, int dh) {
    if (!src || !dst || sw <= 0 || sh <= 0 || dw <= 0 || dh <= 0) {
        return -1;
    }
    SwsContext* sws = sws_getContext(sw, sh, AV_PIX_FMT_RGB24,
                                     dw, dh, AV_PIX_FMT_RGB24,
                                     SWS_BILINEAR, nullptr, nullptr, nullptr);
    if (!sws) {
        return -1;
    }
    const uint8_t* src_data[4] = {src, nullptr, nullptr, nullptr};
    int src_linesize[4] = {sw * 3, 0, 0, 0};
    uint8_t* dst_data[4] = {dst, nullptr, nullptr, nullptr};
    int dst_linesize[4] = {dw * 3, 0, 0, 0};
    sws_scale(sws, src_data, src_linesize, 0, sh, dst_data, dst_linesize);
    sws_freeContext(sws);
    return 0;
}

}  // extern "C"
