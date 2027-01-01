#include <cstdint>
#include <cstring>
#include <string>

extern "C" {
#include <libavformat/avformat.h>
#include <libavcodec/avcodec.h>
#include <libavutil/imgutils.h>
#include <libswscale/swscale.h>
}

#ifdef _WIN32
#define BMK_EXPORT __declspec(dllexport)
#else
#define BMK_EXPORT
#endif

namespace {

struct Decoder {
    AVFormatContext* fmt = nullptr;
    AVCodecContext* codec = nullptr;
    AVStream* stream = nullptr;
    int stream_index = -1;
    SwsContext* sws = nullptr;
    AVPacket* packet = nullptr;
    AVFrame* frame = nullptr;   // decoded YUV frame
    AVFrame* rgb = nullptr;     // converted RGB24 frame
    int width = 0;
    int height = 0;
    double fps = 0.0;
    long long duration_ms = 0;
    long long last_pts_ms = -1;
    long long prev_pts_ms = -1;
    // 解码管线的两个状态。解码器吃不下一个包时必须重发同一个包，否则那一帧就丢了；
    // EOF 之后只能 flush 一次，再往后是真的没有帧了。
    // The decode pipeline has two states. When the decoder cannot take a packet, the same
    // packet has to be sent again or that frame is lost; after EOF you may only flush
    // once, beyond that there really are no more frames.
    bool pending_valid = false;
    bool flushed = false;
    std::string error;
};

void set_error(Decoder* d, const std::string& message) {
    d->error = message;
}

void set_error(Decoder* d, const std::string& message, int av_err) {
    char buf[AV_ERROR_MAX_STRING_SIZE] = {0};
    av_strerror(av_err, buf, sizeof(buf));
    d->error = message + ": " + buf;
}

void cleanup(Decoder* d) {
    if (d->rgb) {
        av_frame_free(&d->rgb);
    }
    if (d->frame) {
        av_frame_free(&d->frame);
    }
    if (d->packet) {
        av_packet_free(&d->packet);
    }
    if (d->sws) {
        sws_freeContext(d->sws);
    }
    if (d->codec) {
        avcodec_free_context(&d->codec);
    }
    if (d->fmt) {
        avformat_close_input(&d->fmt);
    }
    d->stream = nullptr;
    d->stream_index = -1;
}

// Pull packets until one decoded video frame is available.
// Returns 0 with *out pointing to the frame, AVERROR_EOF at end,
// or another negative error code.
int decode_one_frame(Decoder* d, AVFrame** out) {
    while (true) {
        // 1) 先把解码器里排队的帧取出来
        // 1) Drain the frames the decoder already has queued.
        int ret = avcodec_receive_frame(d->codec, d->frame);
        if (ret == 0) {
            *out = d->frame;
            return 0;
        }
        if (ret == AVERROR_EOF) {
            return ret;
        }
        if (ret != AVERROR(EAGAIN)) {
            set_error(d, "video decode failed", ret);
            return ret;
        }

        // 2) 解码器需要新的压缩数据：先补发上次没被收下的包，再去读下一个包。
        //    以前这里在 send_packet 返回 EAGAIN 时直接把包丢掉，那会丢帧（25fps 的导出
        //    文件就少最后一帧）。现在改成没被收下的包留到下一轮再发。
        // 2) The decoder wants new compressed data: first resend the packet it did not take
        //    last time, only then read the next one. This code used to throw the packet away
        //    when send_packet returned EAGAIN, which lost a frame (a 25fps export came out one
        //    frame short), so now a rejected packet is kept and resent next round.
        if (!d->pending_valid) {
            ret = av_read_frame(d->fmt, d->packet);
            while (ret >= 0 && d->packet->stream_index != d->stream_index) {
                av_packet_unref(d->packet);
                ret = av_read_frame(d->fmt, d->packet);
            }
            if (ret < 0) {
                // 读到文件结尾：flush 一次，把解码器里缓冲的帧取出来。
                // Hit end of file: flush once to push the frames buffered in the decoder out.
                if (!d->flushed) {
                    d->flushed = true;
                    avcodec_send_packet(d->codec, nullptr);
                    continue;
                }
                return AVERROR_EOF;
            }
            d->pending_valid = true;
        }
        ret = avcodec_send_packet(d->codec, d->packet);
        if (ret == AVERROR(EAGAIN)) {
            continue;                     // 解码器仍满：回到第 1 步再取帧 / decoder is still full: go back to step 1 and drain again
        }
        d->pending_valid = false;
        av_packet_unref(d->packet);
        if (ret < 0) {
            set_error(d, "video decode send failed", ret);
            return ret;
        }
    }
}

long long frame_pts_ms(const Decoder* d, const AVFrame* frame) {
    int64_t ts = frame->best_effort_timestamp;
    if (ts == AV_NOPTS_VALUE) {
        ts = frame->pts;
    }
    if (ts == AV_NOPTS_VALUE) {
        return -1;
    }
    double seconds = static_cast<double>(ts) * av_q2d(d->stream->time_base);
    return static_cast<long long>(seconds * 1000.0 + 0.5);
}

}  // namespace

extern "C" {

BMK_EXPORT void* bmk_open(const char* path) {
    Decoder* d = new Decoder();
    int ret = 0;

    ret = avformat_open_input(&d->fmt, path, nullptr, nullptr);
    if (ret < 0) {
        set_error(d, "cannot open file", ret);
        cleanup(d);
        delete d;
        return nullptr;
    }

    ret = avformat_find_stream_info(d->fmt, nullptr);
    if (ret < 0) {
        set_error(d, "cannot read stream info", ret);
        cleanup(d);
        delete d;
        return nullptr;
    }

    d->stream_index = av_find_best_stream(d->fmt, AVMEDIA_TYPE_VIDEO, -1, -1, nullptr, 0);
    if (d->stream_index < 0) {
        set_error(d, "no video stream found");
        cleanup(d);
        delete d;
        return nullptr;
    }
    d->stream = d->fmt->streams[d->stream_index];

    const AVCodec* codec = avcodec_find_decoder(d->stream->codecpar->codec_id);
    if (!codec) {
        set_error(d, "no decoder for this codec");
        cleanup(d);
        delete d;
        return nullptr;
    }

    d->codec = avcodec_alloc_context3(codec);
    ret = avcodec_parameters_to_context(d->codec, d->stream->codecpar);
    if (ret < 0) {
        set_error(d, "cannot copy codec parameters", ret);
        cleanup(d);
        delete d;
        return nullptr;
    }

    // 内存优先。FFmpeg 默认用帧级多线程，每个线程都要压住一整帧参考帧，4K 素材
    // 一下就是几百 MB。改成切片多线程（线程共享帧缓冲，不额外囤帧），线程数也压到 2，
    // 以便在低配机器上也能跑。
    // Memory first. FFmpeg defaults to frame-level threading, where every thread holds a
    // whole reference frame, which for 4K source is hundreds of MB at once. Switched to
    // slice threading (threads share the frame buffers, no extra frames buffered) and
    // capped the thread count at 2 so low-spec machines can keep up.
    d->codec->thread_type = FF_THREAD_SLICE;
    d->codec->thread_count = 2;

    ret = avcodec_open2(d->codec, codec, nullptr);
    if (ret < 0) {
        set_error(d, "cannot open decoder", ret);
        cleanup(d);
        delete d;
        return nullptr;
    }

    d->width = d->codec->width;
    d->height = d->codec->height;
    d->fps = av_q2d(av_guess_frame_rate(d->fmt, d->stream, nullptr));
    if (d->fps <= 0.0 || d->fps > 1000.0) {
        d->fps = 25.0;
    }
    if (d->stream->duration != AV_NOPTS_VALUE) {
        d->duration_ms = static_cast<long long>(
            av_q2d(d->stream->time_base) * static_cast<double>(d->stream->duration) * 1000.0 + 0.5);
    }
    if (d->duration_ms <= 0 && d->fmt->duration != AV_NOPTS_VALUE) {
        d->duration_ms = d->fmt->duration / 1000;  // AV_TIME_BASE microseconds
    }

    d->packet = av_packet_alloc();
    d->frame = av_frame_alloc();
    d->rgb = av_frame_alloc();
    if (!d->packet || !d->frame || !d->rgb) {
        set_error(d, "out of memory");
        cleanup(d);
        delete d;
        return nullptr;
    }

    ret = av_image_alloc(d->rgb->data, d->rgb->linesize, d->width, d->height,
                         AV_PIX_FMT_RGB24, 1);
    if (ret < 0) {
        set_error(d, "cannot allocate rgb buffer", ret);
        cleanup(d);
        delete d;
        return nullptr;
    }
    d->rgb->width = d->width;
    d->rgb->height = d->height;
    d->rgb->format = AV_PIX_FMT_RGB24;

    d->sws = sws_getContext(d->width, d->height, d->codec->pix_fmt,
                            d->width, d->height, AV_PIX_FMT_RGB24,
                            SWS_BILINEAR, nullptr, nullptr, nullptr);
    if (!d->sws) {
        set_error(d, "cannot create scaler");
        cleanup(d);
        delete d;
        return nullptr;
    }

    return d;
}

BMK_EXPORT void bmk_close(void* handle) {
    if (!handle) {
        return;
    }
    Decoder* d = static_cast<Decoder*>(handle);
    cleanup(d);
    delete d;
}

BMK_EXPORT int bmk_width(void* handle) {
    return handle ? static_cast<Decoder*>(handle)->width : 0;
}

BMK_EXPORT int bmk_height(void* handle) {
    return handle ? static_cast<Decoder*>(handle)->height : 0;
}

BMK_EXPORT double bmk_fps(void* handle) {
    return handle ? static_cast<Decoder*>(handle)->fps : 0.0;
}

BMK_EXPORT long long bmk_duration_ms(void* handle) {
    return handle ? static_cast<Decoder*>(handle)->duration_ms : 0;
}

BMK_EXPORT const char* bmk_last_error(void* handle) {
    if (!handle) {
        return "null decoder handle";
    }
    return static_cast<Decoder*>(handle)->error.c_str();
}

BMK_EXPORT int bmk_seek_ms(void* handle, long long ms) {
    if (!handle) {
        return -1;
    }
    Decoder* d = static_cast<Decoder*>(handle);
    double seconds = static_cast<double>(ms) / 1000.0;
    int64_t target_ts = static_cast<int64_t>(seconds / av_q2d(d->stream->time_base));
    int ret = av_seek_frame(d->fmt, d->stream_index, target_ts, AVSEEK_FLAG_BACKWARD);
    if (ret < 0) {
        set_error(d, "seek failed", ret);
        return ret;
    }
    avcodec_flush_buffers(d->codec);
    d->last_pts_ms = -1;
    d->prev_pts_ms = -1;
    d->pending_valid = false;
    d->flushed = false;
    return 0;
}

// Copy the converted RGB24 frame into the caller buffer (width*height*3).
void copy_rgb24(Decoder* d, unsigned char* out) {
    int row_bytes = d->width * 3;
    for (int y = 0; y < d->height; ++y) {
        std::memcpy(out + static_cast<size_t>(y) * row_bytes,
                    d->rgb->data[0] + static_cast<size_t>(y) * d->rgb->linesize[0],
                    row_bytes);
    }
}

BMK_EXPORT long long bmk_next_frame(void* handle, unsigned char* rgb24) {
    if (!handle || !rgb24) {
        return -1;
    }
    Decoder* d = static_cast<Decoder*>(handle);
    AVFrame* frame = nullptr;
    int ret = decode_one_frame(d, &frame);
    if (ret < 0) {
        if (ret == AVERROR_EOF) {
            return -1;
        }
        return -1;
    }
    sws_scale(d->sws, frame->data, frame->linesize, 0, d->height,
              d->rgb->data, d->rgb->linesize);
    copy_rgb24(d, rgb24);

    d->prev_pts_ms = d->last_pts_ms;
    d->last_pts_ms = frame_pts_ms(d, frame);
    if (d->last_pts_ms < 0) {
        d->last_pts_ms = d->prev_pts_ms >= 0
            ? d->prev_pts_ms + static_cast<long long>(1000.0 / d->fps + 0.5)
            : 0;
    }
    return d->last_pts_ms;
}

BMK_EXPORT long long bmk_prev_frame(void* handle, unsigned char* rgb24) {
    if (!handle || !rgb24) {
        return -1;
    }
    Decoder* d = static_cast<Decoder*>(handle);
    long long target = 0;
    if (d->prev_pts_ms >= 0) {
        target = d->prev_pts_ms;
    }
    bmk_seek_ms(handle, target);
    return bmk_next_frame(handle, rgb24);
}

}  // extern "C"
