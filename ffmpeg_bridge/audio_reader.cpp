#include <cstdint>
#include <cstring>
#include <string>

extern "C" {
#include <libavformat/avformat.h>
#include <libavcodec/avcodec.h>
#include <libswresample/swresample.h>
#include <libavutil/opt.h>
#include <libavutil/samplefmt.h>
}

#ifdef _WIN32
#define BMK_EXPORT __declspec(dllexport)
#else
#define BMK_EXPORT
#endif

namespace {

struct AudioReader {
    AVFormatContext* fmt = nullptr;
    AVCodecContext* codec = nullptr;
    AVStream* stream = nullptr;
    int stream_index = -1;
    SwrContext* swr = nullptr;
    AVPacket* packet = nullptr;
    AVFrame* frame = nullptr;
    int out_rate = 0;
    int out_channels = 0;
    bool frame_ready = false;     // decoded frame waiting to be converted
    bool pending_valid = false;   // packet the decoder refused, to resend
    bool flushed = false;
    bool eof = false;
    long long duration_ms = 0;
    std::string error;
};

std::string g_open_error;

void set_error(AudioReader* a, const std::string& message) {
    a->error = message;
}

void set_error(AudioReader* a, const std::string& message, int av_err) {
    char buf[AV_ERROR_MAX_STRING_SIZE] = {0};
    av_strerror(av_err, buf, sizeof(buf));
    a->error = message + ": " + buf;
}

void free_reader(AudioReader* a) {
    if (a->packet) av_packet_free(&a->packet);
    if (a->frame) av_frame_free(&a->frame);
    if (a->swr) swr_free(&a->swr);
    if (a->codec) avcodec_free_context(&a->codec);
    if (a->fmt) avformat_close_input(&a->fmt);
    delete a;
}

// Pull one decoded audio frame; same EAGAIN/flush discipline as decoder.cpp.
int decode_frame(AudioReader* a) {
    while (true) {
        int ret = avcodec_receive_frame(a->codec, a->frame);
        if (ret == 0) {
            a->frame_ready = true;
            return 0;
        }
        if (ret == AVERROR_EOF) {
            a->eof = true;
            return ret;
        }
        if (ret != AVERROR(EAGAIN)) {
            set_error(a, "audio decode failed", ret);
            return ret;
        }
        if (!a->pending_valid) {
            ret = av_read_frame(a->fmt, a->packet);
            while (ret >= 0 && a->packet->stream_index != a->stream_index) {
                av_packet_unref(a->packet);
                ret = av_read_frame(a->fmt, a->packet);
            }
            if (ret < 0) {
                if (!a->flushed) {
                    a->flushed = true;
                    avcodec_send_packet(a->codec, nullptr);
                    continue;
                }
                a->eof = true;
                return AVERROR_EOF;
            }
            a->pending_valid = true;
        }
        ret = avcodec_send_packet(a->codec, a->packet);
        if (ret == AVERROR(EAGAIN)) {
            continue;
        }
        a->pending_valid = false;
        av_packet_unref(a->packet);
        if (ret < 0) {
            set_error(a, "audio decode send failed", ret);
            return ret;
        }
    }
}

int configure_swr(AudioReader* a, int out_rate, int out_channels) {
    if (a->swr && a->out_rate == out_rate && a->out_channels == out_channels) {
        return 0;
    }
    if (a->swr) {
        swr_free(&a->swr);
    }
    AVChannelLayout in_layout;
    AVChannelLayout out_layout;
    av_channel_layout_default(&in_layout, a->codec->ch_layout.nb_channels > 0
                               ? a->codec->ch_layout.nb_channels : 2);
    av_channel_layout_default(&out_layout, out_channels);
    int ret = swr_alloc_set_opts2(&a->swr,
                                  &out_layout, AV_SAMPLE_FMT_S16, out_rate,
                                  &in_layout, a->codec->sample_fmt, a->codec->sample_rate,
                                  0, nullptr);
    av_channel_layout_uninit(&in_layout);
    av_channel_layout_uninit(&out_layout);
    if (ret < 0 || swr_init(a->swr) < 0) {
        set_error(a, "cannot configure audio converter");
        return -1;
    }
    a->out_rate = out_rate;
    a->out_channels = out_channels;
    return 0;
}

}  // namespace

extern "C" {

BMK_EXPORT void* bmk_audio_open(const char* path) {
    if (!path) {
        return nullptr;
    }
    AudioReader* a = new AudioReader();
    int ret = avformat_open_input(&a->fmt, path, nullptr, nullptr);
    if (ret < 0) {
        set_error(a, "cannot open file", ret);
        g_open_error = a->error;
        free_reader(a);
        return nullptr;
    }
    if (avformat_find_stream_info(a->fmt, nullptr) < 0) {
        set_error(a, "cannot read stream info");
        g_open_error = a->error;
        free_reader(a);
        return nullptr;
    }
    int best = av_find_best_stream(a->fmt, AVMEDIA_TYPE_AUDIO, -1, -1, nullptr, 0);
    if (best < 0) {
        set_error(a, "no audio stream in this file");
        g_open_error = a->error;
        free_reader(a);
        return nullptr;
    }
    a->stream_index = best;
    a->stream = a->fmt->streams[best];
    const AVCodec* codec = avcodec_find_decoder(a->stream->codecpar->codec_id);
    if (!codec) {
        set_error(a, "no audio decoder for this codec");
        g_open_error = a->error;
        free_reader(a);
        return nullptr;
    }
    a->codec = avcodec_alloc_context3(codec);
    if (!a->codec || avcodec_parameters_to_context(a->codec, a->stream->codecpar) < 0) {
        set_error(a, "cannot allocate audio decoder");
        g_open_error = a->error;
        free_reader(a);
        return nullptr;
    }
    ret = avcodec_open2(a->codec, codec, nullptr);
    if (ret < 0) {
        set_error(a, "cannot open audio decoder", ret);
        g_open_error = a->error;
        free_reader(a);
        return nullptr;
    }
    a->packet = av_packet_alloc();
    a->frame = av_frame_alloc();
    if (a->fmt->duration != AV_NOPTS_VALUE) {
        a->duration_ms = a->fmt->duration / 1000;   // AV_TIME_BASE = 1e6
    }
    return a;
}

BMK_EXPORT int bmk_audio_close(void* handle) {
    if (!handle) {
        return 0;
    }
    free_reader(static_cast<AudioReader*>(handle));
    return 1;
}

BMK_EXPORT const char* bmk_audio_error(void* handle) {
    if (!handle) {
        return g_open_error.c_str();
    }
    return static_cast<AudioReader*>(handle)->error.c_str();
}

BMK_EXPORT int bmk_audio_duration_ms(void* handle) {
    if (!handle) {
        return 0;
    }
    return static_cast<int>(static_cast<AudioReader*>(handle)->duration_ms);
}

BMK_EXPORT int bmk_audio_seek_ms(void* handle, int ms) {
    if (!handle) {
        return -1;
    }
    AudioReader* a = static_cast<AudioReader*>(handle);
    int64_t ts = static_cast<int64_t>(ms) * a->stream->time_base.den
                 / (1000 * a->stream->time_base.num);
    int ret = av_seek_frame(a->fmt, a->stream_index, ts, AVSEEK_FLAG_BACKWARD);
    if (ret < 0) {
        set_error(a, "audio seek failed", ret);
        return ret;
    }
    avcodec_flush_buffers(a->codec);
    a->frame_ready = false;
    a->pending_valid = false;
    a->flushed = false;
    a->eof = false;
    return 0;
}

BMK_EXPORT int bmk_audio_read(void* handle, short* out, int frames, int rate,
                              int channels) {
    if (!handle || !out || frames <= 0 || rate <= 0 || channels <= 0) {
        return -1;
    }
    AudioReader* a = static_cast<AudioReader*>(handle);
    if (configure_swr(a, rate, channels) < 0) {
        return -1;
    }
    int produced = 0;
    while (produced < frames) {
        if (!a->frame_ready) {
            if (a->eof) {
                break;
            }
            int ret = decode_frame(a);
            if (ret < 0) {
                if (a->eof) {
                    break;
                }
                return -1;
            }
            continue;
        }
        int capacity = frames - produced;
        uint8_t* out_ptr[1] = {reinterpret_cast<uint8_t*>(
            out + static_cast<size_t>(produced) * channels)};
        int got = swr_convert(a->swr, out_ptr, capacity,
                              const_cast<const uint8_t**>(a->frame->data),
                              a->frame->nb_samples);
        if (got < 0) {
            set_error(a, "audio convert failed");
            return -1;
        }
        produced += got;
        a->frame_ready = false;
        av_frame_unref(a->frame);
    }
    return produced;
}

}  // extern "C"
