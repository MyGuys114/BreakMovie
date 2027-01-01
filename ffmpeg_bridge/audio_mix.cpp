#include <cstdint>

extern "C" {

#if defined(_WIN32)
#define BMK_EXPORT __declspec(dllexport)
#else
#define BMK_EXPORT
#endif

BMK_EXPORT int bmk_audio_apply(short* pcm, int frames, int channels, double gain,
                               int offset_frames, int clip_frames,
                               int fade_in_frames, int fade_out_frames) {
    if (!pcm || frames <= 0 || channels <= 0) {
        return 0;
    }
    if (gain < 0.0) {
        gain = 0.0;
    }
    if (clip_frames < frames + offset_frames) {
        clip_frames = frames + offset_frames;      // 块比片段长：按块的长度计算 / the block is longer than the clip: count by the block
    }
    const int fade_out_start = clip_frames - (fade_out_frames > 0 ? fade_out_frames : 0);
    const int total_samples = frames * channels;

    for (int frame = 0; frame < frames; ++frame) {
        const int position = offset_frames + frame;     // 本块在片段内的位置（帧） / where this block starts inside the clip (in frames)
        double scale = gain;
        if (fade_in_frames > 0 && position < fade_in_frames) {
            scale *= static_cast<double>(position) / static_cast<double>(fade_in_frames);
        }
        if (fade_out_frames > 0 && position >= fade_out_start) {
            double left = static_cast<double>(clip_frames - position) /
                          static_cast<double>(fade_out_frames);
            if (left < 0.0) {
                left = 0.0;
            }
            if (left < 1.0) {
                scale *= left;
            }
        }
        for (int ch = 0; ch < channels; ++ch) {
            const int index = frame * channels + ch;
            double value = static_cast<double>(pcm[index]) * scale;
            if (value > 32767.0) {
                value = 32767.0;
            } else if (value < -32768.0) {
                value = -32768.0;
            }
            pcm[index] = static_cast<short>(value);
        }
    }
    return frames;
}

BMK_EXPORT int bmk_audio_peaks(const short* pcm, int frames, int channels,
                               int buckets, unsigned char* out) {
    if (!pcm || !out || frames <= 0 || channels <= 0 || buckets <= 0) {
        return 0;
    }
    if (buckets > frames) {
        buckets = frames;
    }
    const double per_bucket = static_cast<double>(frames) / static_cast<double>(buckets);
    int filled = 0;
    for (int bucket = 0; bucket < buckets; ++bucket) {
        // Bucket range [from, to) in frames; always at least one frame wide.
        int from = static_cast<int>(bucket * per_bucket);
        int to = static_cast<int>((bucket + 1) * per_bucket);
        if (to <= from) {
            to = from + 1;
        }
        if (to > frames) {
            to = frames;
        }
        int peak = 0;
        for (int frame = from; frame < to; ++frame) {
            for (int ch = 0; ch < channels; ++ch) {
                int sample = pcm[frame * channels + ch];
                if (sample < 0) {
                    sample = -sample;
                }
                if (sample > peak) {
                    peak = sample;
                }
            }
        }
        int scaled = peak * 255 / 32768;
        out[bucket] = static_cast<unsigned char>(scaled > 255 ? 255 : scaled);
        ++filled;
    }
    return filled;
}

}  // extern "C"
