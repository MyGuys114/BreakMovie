# -*- coding: utf-8 -*-

import logging
import os

log = logging.getLogger(__name__)

# 素材内要往前解码多远才重新 seek（毫秒）；顺序渲染时可以一路往前解，省掉反复 seek
# How far we decode forward inside an asset before we are willing to seek again (ms);
# during sequential rendering we can just keep decoding forward and skip the repeated seeks
FORWARD_DECODE_MS = 2000.0
# 帧时间戳比较的容差（毫秒）
# Tolerance when comparing frame timestamps (ms)
SEEK_TOLERANCE_MS = 1.0
# 同时开着的解码器上限（像素缓冲不能无限累积）。
# 2 个够用：时间线通常在“当前片段 + 下一段”两个源之间切换；再少会频繁重开。
# Cap on how many decoders can be open at once (pixel buffers must not pile up forever).
# 2 is enough: the timeline usually switches between two sources, "current clip + next clip";
# any fewer and decoders get reopened too often.
MAX_DECODERS = 2


class TimelineAudio(object):
    """时间线音频：给一段时刻区间，产出 48kHz 立体声 S16 采样（TODO 音频编码）。

    规则与画面一致，只多一条：**静音（muted）的轨道不出声**。
    轨道号小的优先，即最上面那条有声音、没被静音、没被隐藏的轨道。
    没素材的时段补静音。

    English: Timeline audio: given a time range, produce 48kHz stereo S16 samples (TODO
    audio encoding).

    The rules match the picture, with one extra: **muted tracks make no sound**.
    The smaller track number wins, that is, the topmost track that has sound, is not muted
    and is not hidden.
    Stretches with no asset are filled with silence.
    """

    RATE = 48000
    CHANNELS = 2
    SEEK_TOLERANCE_MS = 40.0
    # 同时开着的音频读取器上限；另外记下没有音轨的素材，避免每帧都去试一次
    # Cap on how many audio readers can be open at once; also remember assets "with no audio
    # track" so we do not retry them every frame
    MAX_READERS = 2

    def __init__(self, bridge=None, rate=RATE, channels=CHANNELS,
                 max_readers=MAX_READERS):
        self._bridge = bridge
        self._rate = int(rate)
        self._channels = int(channels)
        self._max_readers = max(1, int(max_readers))
        self._readers = {}          # 路径 → {"reader", "position_ms"} / Path -> {"reader", "position_ms"}
        self._order = []
        self._silent = set()        # 打不开或没有音轨的素材，记住它、不再重试 / Assets that cannot be opened or have no audio track: remember them, do not retry

    def _bridge_module(self):
        if self._bridge is None:
            import export as _export
            self._bridge = _export.bridge_module()
        return self._bridge

    def active_clip(self, model, time_ms):
        """该时刻出声的片段：跳过隐藏与静音轨道，轨道号小的优先。

        English: The clip that makes sound at that moment: hidden and muted tracks are
        skipped, and the smaller track number wins.
        """
        if model is None or time_ms is None:
            return None
        for index in range(model.track_count):
            track = model.track(index)
            if track.hidden or track.muted:
                continue
            clip = model.clip_at(index, time_ms)
            if clip is not None and clip.source:
                return index, clip
        return None

    def samples(self, model, start_ms, count):
        """从 `start_ms` 起取 `count` 个采样帧的 PCM 字节；不够的部分是静音。

        English: Take the PCM bytes of `count` sample frames starting at `start_ms`; what is
        missing stays silence.
        """
        count = int(count)
        if count <= 0:
            return b""
        frame_bytes = 2 * self._channels
        out = bytearray(count * frame_bytes)
        cursor_ms = float(start_ms)
        written = 0
        while written < count:
            found = self.active_clip(model, cursor_ms)
            if found is None:
                break
            _, clip = found
            entry = self._reader_for(clip.source)
            if entry is None:
                break
            source_ms = clip.source_in_ms + (cursor_ms - clip.start_ms)
            if (entry["position_ms"] is None
                    or abs(source_ms - entry["position_ms"]) > self.SEEK_TOLERANCE_MS
                    or source_ms < entry["position_ms"] - self.SEEK_TOLERANCE_MS):
                try:
                    entry["reader"].seek(max(0.0, source_ms))
                except Exception as exc:            # 音频坏了就当静音，不让导出崩 / Broken audio counts as silence, do not let the export crash
                    log.warning("Audio seek failed (%s): %s", clip.source, exc)
                    break
                entry["position_ms"] = max(0.0, source_ms)
            # 这一段最多能取到片段结尾；片段边界之外的部分由下一轮循环重新挑片段
            # This round can reach at most the end of the clip; anything past the clip
            # boundary is handled by the next loop iteration picking a clip again
            left_ms = clip.end_ms - cursor_ms
            max_frames = max(1, int(round(left_ms / 1000.0 * self._rate)))
            want = min(count - written, max_frames)
            try:
                pcm = entry["reader"].read(want)
            except Exception as exc:                # 解码失败 → 补静音继续 / Decode failed -> fill with silence and carry on
                log.warning("Audio decode failed (%s): %s", clip.source, exc)
                break
            got = len(pcm) // frame_bytes
            if got <= 0:
                break
            pcm = self._apply_clip_audio(entry["reader"], clip, pcm, cursor_ms)
            out[written * frame_bytes:(written + got) * frame_bytes] = pcm
            entry["position_ms"] += got * 1000.0 / self._rate
            written += got
            cursor_ms += got * 1000.0 / self._rate
        return bytes(out)

    def _apply_clip_audio(self, reader, clip, pcm, cursor_ms):
        """给这一段加上片段的音量与淡入淡出（采样运算在 C++ 里）。

        淡入淡出按**整段片段**的时长算：本块在片段里的起始位置即已经走过的毫秒数。

        English: Apply the clip's gain and fades to this chunk (the sample maths is in C++).

        The fades are measured against the duration of the **whole clip**: where this block
        starts inside the clip is the number of milliseconds already gone by.
        """
        gain = float(getattr(clip, "gain", 1.0) or 1.0)
        fade_in_ms = float(getattr(clip, "fade_in_ms", 0.0) or 0.0)
        fade_out_ms = float(getattr(clip, "fade_out_ms", 0.0) or 0.0)
        if abs(gain - 1.0) < 1e-9 and fade_in_ms <= 0 and fade_out_ms <= 0:
            return pcm
        clip_frames = max(1, int(round(clip.duration_ms / 1000.0 * self._rate)))
        offset_ms = max(0.0, float(cursor_ms) - clip.start_ms)
        offset_frames = int(round(offset_ms / 1000.0 * self._rate))
        return reader.apply_gain_fade(
            pcm, self._channels, gain, offset_frames, clip_frames,
            int(round(fade_in_ms / 1000.0 * self._rate)),
            int(round(fade_out_ms / 1000.0 * self._rate)))

    def _reader_for(self, path):
        """按路径缓存音频读取器；用完由 close 统一关闭，超出上限关掉最久未用的那个。

        English: Cache audio readers by path; close() shuts them all down at the end, and
        past the cap the least recently used one is closed.
        """
        key = os.path.normcase(os.path.abspath(path))
        entry = self._readers.get(key)
        if entry is not None:
            if key in self._order:
                self._order.remove(key)
            self._order.append(key)
            return entry
        if key in self._silent:
            return None
        if not path or not os.path.isfile(path):
            log.warning("Audio asset not found: %s", path)
            self._silent.add(key)
            return None
        bridge = self._bridge_module()
        reader = None
        try:
            reader = bridge.AudioReader()
            reader.open(path, self._rate, self._channels)
        except (OSError, bridge.DecoderError) as exc:
            # 没有音轨或打不开：记下来，之后不再重试（每帧重试既费内存也费时间）
            # No audio track or cannot open: remember it and do not keep retrying
            # (retrying every frame costs both memory and time)
            log.warning("Cannot open audio (%s): %s", path, exc)
            if reader is not None:
                reader.close()
            self._silent.add(key)
            return None
        entry = {"reader": reader, "position_ms": None}
        self._readers[key] = entry
        self._order.append(key)
        while len(self._order) > self._max_readers:
            oldest = self._order.pop(0)
            old_entry = self._readers.pop(oldest, None)
            if old_entry is not None:
                old_entry["reader"].close()
        return entry

    def peaks(self, path, start_ms, duration_ms, buckets):
        """某段音频的波形峰值（0..255 的整数列表，长度 ≤ buckets）；取不到返回 []。

        用**独立**的 AudioReader，不动播放用的那个读取器，否则会把播放位置搅乱。
        采样运算在 C++ 里（`bmk_audio_peaks`）；这里只做参数装配。

        English: The waveform peaks of a stretch of audio (a list of ints 0..255, length
        <= buckets); returns [] when nothing can be read.

        Uses a **separate** AudioReader and leaves the playback reader alone, since it would
        otherwise scramble the playback position.
        The sample maths is in C++ (`bmk_audio_peaks`); this only assembles the arguments.
        """
        buckets = int(buckets)
        if not path or buckets <= 0 or duration_ms <= 0:
            return []
        bridge = self._bridge_module()
        reader = None
        try:
            reader = bridge.AudioReader()
            reader.open(path, self._rate, self._channels)
        except (OSError, bridge.DecoderError) as exc:
            log.warning("Waveform read failed (%s): %s", path, exc)
            return []
        try:
            reader.seek(max(0.0, float(start_ms)))
            frames = int(round(float(duration_ms) / 1000.0 * self._rate))
            # 最多看 60 秒：长素材只看前 60 秒的波形，避免拖动时卡顿
            # Look at 60 seconds at most: for a long asset only the first 60 seconds of
            # waveform are built, so dragging does not get stuck
            frames = max(1, min(frames, self._rate * 60))
            pcm = reader.read(frames)
            return reader.peaks(pcm, self._channels, buckets)
        except Exception as exc:                 # 解码失败当“没有波形”，不打断绘制 / A decode failure counts as "no waveform" and does not interrupt drawing
            log.warning("Waveform calculation failed (%s): %s", path, exc)
            return []
        finally:
            if reader is not None:
                reader.close()

    def close(self):
        """关掉所有音频读取器；可重复调用。

        English: Close all audio readers; safe to call repeatedly.
        """
        for entry in self._readers.values():
            entry["reader"].close()
        self._readers.clear()
        self._order = []


class TimelineRenderer(object):
    """把“时间线模型 + 时刻”变成一帧 RGB888 画面。

    用法：
        renderer = TimelineRenderer()
        rgb, width, height = renderer.frame_at(model, 1234.0)   # 没画面时返回 None
        renderer.close()

    解码器按路径缓存并带使用顺序，用完必须 `close()` 释放资源。

    English: Turn "timeline model + moment" into one RGB888 frame.

    How to use it:
        renderer = TimelineRenderer()
        rgb, width, height = renderer.frame_at(model, 1234.0)   # None when there is no picture
        renderer.close()

    Decoders are cached by path and kept in use order; you must `close()` them when done.
    """

    def __init__(self, bridge=None, max_decoders=MAX_DECODERS):
        self._audio_only_paths = set()     # 只有音频、没有画面的素材 / Assets with audio only, no picture
        self._has_video_paths = set()      # 确认有画面的素材 / Assets confirmed to have picture
        self._bridge = bridge
        self._max_decoders = max(1, int(max_decoders))
        self._entries = {}
        self._order = []

    # ------------------------------------------------------------------ 选择片段
    # ------------------------------------------------------------------ pick a clip

    def active_clip(self, model, time_ms):
        """该时刻画面上用哪个片段；返回轨道号与片段，找不到时返回 None。

        纯音频片段（mp3/wav 之类）**不参与画面**：它没有帧可解，若让它赢下这一格，
        下面那层视频就会变黑。

        English: Which clip is used for the picture at that moment; returns the track number
        and the clip, or None when there is none.

        An audio-only clip (mp3/wav and the like) **takes no part in the picture**: it has no
        frame to decode, and if it "won" this slot the video layer below would go black.
        """
        if model is None or time_ms is None:
            return None
        for index in range(model.track_count):
            track = model.track(index)
            if track.hidden:
                continue
            clip = model.clip_at(index, time_ms)
            if clip is not None and not self._audio_only(clip):
                return index, clip
        return None

    def _audio_only(self, clip):
        """这个片段的素材是不是只有音频、没有画面；结果按路径缓存。

        English: Whether this clip's asset is audio only, with no picture; the result is
        cached by path.
        """
        source = getattr(clip, "source", "")
        if not source:
            return False
        key = os.path.normcase(os.path.abspath(source))
        if key in self._audio_only_paths:
            return True
        if key in self._has_video_paths:
            return False
        # 先按扩展名快速判定，看不出来的才真的去解一帧
        # Judge quickly by extension first; only the ones the extension cannot tell really
        # get a frame decoded
        if source.lower().endswith((".wav", ".mp3", ".flac", ".ogg", ".oga",
                                    ".m4a", ".aac", ".opus", ".wma")):
            self._audio_only_paths.add(key)
            return True
        entry = self._decoder_for(source)
        if entry is None:
            self._audio_only_paths.add(key)
            return True
        self._has_video_paths.add(key)
        return False

    def source_time(self, clip, time_ms):
        """片段内时刻 → 素材内时刻（毫秒）。

        English: Moment inside the clip -> moment inside the asset (milliseconds).
        """
        return clip.source_in_ms + (float(time_ms) - clip.start_ms)

    def frame_at(self, model, time_ms):
        """返回 (rgb, width, height)；该时刻没有可显示的素材就返回 None。

        English: Return (rgb, width, height); returns None when there is no asset to show at
        that moment.
        """
        found = self.active_clip(model, time_ms)
        if found is None:
            return None
        _, clip = found
        if not clip.source:
            return None                       # 占位片段没有素材源 / A placeholder clip has no source
        entry = self._decoder_for(clip.source)
        if entry is None:
            return None
        want_ms = self.source_time(clip, time_ms)
        duration = entry["duration_ms"]
        if duration > 0:
            want_ms = max(0.0, min(want_ms, duration - 0.001))
        rgb = self._decode_at(entry, want_ms)
        if rgb is None:
            return None
        return rgb, entry["width"], entry["height"]

    def frame_at_into(self, model, time_ms, buffer):
        """与 `frame_at` 同样选帧，但把像素**直接写进调用方缓冲区**（导出零拷贝）。

        返回 `(pts_ms, width, height)`；该时刻没有素材、或素材尺寸与 buffer 不匹配
        （调用方得自己缩放）时返回 None。

        English: Picks the frame the same way as `frame_at`, but writes the pixels **straight
        into the caller's buffer** (zero copy for export).

        Returns `(pts_ms, width, height)`; returns None when there is no asset at that moment,
        or when the asset size does not match the buffer (the caller has to scale it itself).
        """
        found = self.active_clip(model, time_ms)
        if found is None:
            return None
        _, clip = found
        if not clip.source:
            return None
        entry = self._decoder_for(clip.source)
        if entry is None:
            return None
        if entry["width"] * entry["height"] * 3 > len(buffer):
            return None
        want_ms = self.source_time(clip, time_ms)
        duration = entry["duration_ms"]
        if duration > 0:
            want_ms = max(0.0, min(want_ms, duration - 0.001))
        return self._decode_into(entry, want_ms, buffer)

    def _decode_into(self, entry, want_ms, buffer):
        """解到 `want_ms` 那一帧，像素写进 buffer，不生成一帧大小的 Python 对象。

        English: Decode up to the frame at `want_ms` and write the pixels into buffer,
        without creating a Python object the size of a frame.
        """
        decoder = entry["decoder"]
        entry["rgb"] = None                 # 走了 0 拷贝路径后，旧字节缓存就失效了 / After the zero-copy path, the old byte cache is stale
        pts_ms = entry["pts_ms"]
        if (pts_ms is None
                or want_ms < pts_ms - SEEK_TOLERANCE_MS
                or want_ms - pts_ms > FORWARD_DECODE_MS):
            try:
                decoder.seek(want_ms)
            except (OSError, self._bridge_module().DecoderError) as exc:
                log.warning("Seek failed (%s ms): %s", want_ms, exc)
                return None
            entry["pts_ms"] = None
        while True:
            pts = decoder.next_frame_into(buffer)
            if pts is None:
                break
            entry["pts_ms"] = float(pts)
            if float(pts) >= want_ms - SEEK_TOLERANCE_MS:
                break
        if entry["pts_ms"] is None:
            return None
        return entry["pts_ms"], entry["width"], entry["height"]

    # ------------------------------------------------------------------ 解码器缓存
    # ------------------------------------------------------------------ decoder cache

    def _bridge_module(self):
        """取 ffmpeg_bridge 模块（调用方可以注入假桥，便于测试）。

        注意 `ffmpeg_bridge` 既是目录名又是模块名，直接 `import ffmpeg_bridge` 拿到的
        可能是**命名空间包**，里面没有 FFmpegDecoder。所以先试正常 import，
        拿不到符号再按文件路径加载 `ffmpeg_bridge/ffmpeg_bridge.py`。

        English: Get the ffmpeg_bridge module (the caller can inject a fake bridge for
        testing).

        Note that `ffmpeg_bridge` is both a directory name and a module name, so a plain
        `import ffmpeg_bridge` may hand back a **namespace package** with no FFmpegDecoder.
        So try a normal import first, and if the symbol is not there, load
        `ffmpeg_bridge/ffmpeg_bridge.py` by file path.
        """
        if self._bridge is not None:
            return self._bridge
        try:
            import ffmpeg_bridge as module
            if hasattr(module, "FFmpegDecoder"):
                self._bridge = module
                return module
        except ImportError:
            pass
        import importlib.util
        here = os.path.dirname(os.path.abspath(__file__))
        path = os.path.join(here, "ffmpeg_bridge", "ffmpeg_bridge.py")
        spec = importlib.util.spec_from_file_location("ffmpeg_bridge_glue", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self._bridge = module
        return module

    def _decoder_for(self, path):
        """取该素材的解码器；没开过就开一个，开不了返回 None。

        English: Get the decoder for that asset; open one if it is not open yet, return None
        when it cannot be opened.
        """
        key = os.path.normcase(os.path.abspath(path))
        entry = self._entries.get(key)
        if entry is not None:
            if key in self._order:
                self._order.remove(key)
            self._order.append(key)
            return entry
        if not path or not os.path.isfile(path):
            log.warning("Asset not found: %s", path)
            return None
        bridge = self._bridge_module()
        decoder = None
        try:
            decoder = bridge.FFmpegDecoder()
            decoder.open(path)
        except (OSError, bridge.DecoderError) as exc:
            log.warning("Cannot open asset %s: %s", path, exc)
            if decoder is not None:
                decoder.close()
            return None
        entry = {"decoder": decoder, "width": decoder.width,
                 "height": decoder.height, "duration_ms": float(decoder.duration_ms),
                 "pts_ms": None, "rgb": None, "path": path}
        self._entries[key] = entry
        self._order.append(key)
        self._evict()
        return entry

    def _evict(self):
        """超出上限就关掉最久没用的那个解码器。

        English: Past the cap, close the decoder that has gone unused the longest.
        """
        while len(self._order) > self._max_decoders:
            oldest = self._order.pop(0)
            entry = self._entries.pop(oldest, None)
            if entry is not None:
                entry["decoder"].close()

    def close(self):
        """关掉所有解码器（用完必须调用；可重复调用）。

        English: Close all decoders (you must call it when done; safe to call repeatedly).
        """
        for entry in self._entries.values():
            entry["decoder"].close()
        self._entries.clear()
        self._order = []

    # ------------------------------------------------------------------ 解码到指定时刻
    # ------------------------------------------------------------------ decode to a given moment

    def _decode_at(self, entry, want_ms):
        """解到 `want_ms` 那一帧，返回 RGB 数据（拿不到就返回 None）。

        DLL 的 seek 是“跳到目标之前的关键帧”（AVSEEK_FLAG_BACKWARD），
        所以要再往前解码到目标时刻；顺序渲染时这一步本来就要走，不额外 seek。

        English: Decode up to the frame at `want_ms` and return the RGB data (None when it
        cannot be obtained).

        The DLL's seek is "jump to the key frame before the target" (AVSEEK_FLAG_BACKWARD),
        so we then decode forward to the target moment -- during sequential rendering this
        step is on the way anyway, so no extra seek is needed.
        """
        decoder = entry["decoder"]
        pts_ms = entry["pts_ms"]
        if (pts_ms is None
                or want_ms < pts_ms - SEEK_TOLERANCE_MS
                or want_ms - pts_ms > FORWARD_DECODE_MS):
            try:
                decoder.seek(want_ms)
            except (OSError, self._bridge_module().DecoderError) as exc:
                log.warning("Seek failed (%s ms): %s", want_ms, exc)
                return None
            entry["pts_ms"] = None
            entry["rgb"] = None
        while True:
            pts, rgb = decoder.next_frame()
            if pts is None:
                break                                  # 到文件尾就保留已有的最后一帧 / End of file: keep the last frame we have
            entry["pts_ms"] = float(pts)
            entry["rgb"] = rgb
            if float(pts) >= want_ms - SEEK_TOLERANCE_MS:
                break
        return entry["rgb"]
