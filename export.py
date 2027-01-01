# -*- coding: utf-8 -*-

import ctypes
import hashlib
import json
import logging
import os
import tomllib

import project_file

log = logging.getLogger(__name__)

PROGRESS_VERSION = 1
FRAMES_SUFFIX = ".frames"
PROGRESS_SUFFIX = ".frames.toml"
DEFAULT_WIDTH = 1280
DEFAULT_HEIGHT = 720
DEFAULT_FPS = 30.0
PROGRESS_EVERY = 30


class ExportError(Exception):
    """导出失败；消息是给人看的。

    English: Export failed; the message is meant for humans to read.
    """


class ExportCancelled(Exception):
    """用户取消导出；进度已保留，下次可以续传。

    English: The user cancelled the export; the progress is kept so it can resume later.
    """


def bridge_module():
    """取 ffmpeg_bridge（同名目录会遮住模块，按文件路径兜底）。

    English: Get ffmpeg_bridge (the directory of the same name shadows the module, so fall
    back to loading by file path).
    """
    try:
        import ffmpeg_bridge as module
        if hasattr(module, "FFmpegExporter"):
            return module
    except ImportError:
        pass
    import importlib.util
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.join(here, "ffmpeg_bridge", "ffmpeg_bridge.py")
    spec = importlib.util.spec_from_file_location("ffmpeg_bridge_glue", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def progress_paths(output_path):
    """由输出路径算出两个路径：导帧文件与进度文件。

    English: From the output path, work out the two paths: the frame dump file and the
    progress file.
    """
    return output_path + FRAMES_SUFFIX, output_path + PROGRESS_SUFFIX


def content_range(model, fps):
    """导出范围：**工程内容的开头到结尾**（所有轨道上片段的最早起点到最晚终点）。

    以前这里用时间线画布长度 `model.duration_ms`（默认 120000ms）。30fps 下即 3600 帧，
    所以不管素材多短都会导出 3600 帧，后面全是黑帧。
    现在只导真正的工程内容；没有片段时给出可读的错误，不再导出一堆黑帧。

    返回 `(start_ms, end_ms, frame_total)`。

    English: Export range: **from the start to the end of the project content** (the
    earliest start to the latest end among the clips on all tracks).

    This used to use the timeline canvas length `model.duration_ms` (default 120000ms) --
    at 30fps that is 3600 frames, so no matter how short the assets were it exported 3600
    frames, with nothing but black ones at the end.
    Now only the real project content is exported; with no clips it reports a readable
    error instead of exporting a pile of black frames.

    Returns `(start_ms, end_ms, frame_total)`.
    """
    starts = []
    ends = []
    for index in range(model.track_count):
        for clip in model.track(index).clips:
            starts.append(float(clip.start_ms))
            ends.append(float(clip.end_ms))
    if not ends:
        raise ExportError("时间线上没有片段，没有可导出的内容")
    start_ms = max(0.0, min(starts))
    end_ms = max(ends)
    if end_ms <= start_ms:
        raise ExportError("时间线内容长度为 0，没有可导出的内容")
    frame_total = max(1, int(round((end_ms - start_ms) / 1000.0 * float(fps))))
    return start_ms, end_ms, frame_total


def output_size(model, renderer, fallback=(DEFAULT_WIDTH, DEFAULT_HEIGHT)):
    """导出尺寸：取第一个有素材的片段那一帧的大小（素材分辨率不一致时由第一段决定）。

    English: Export size: the size of one frame from the first clip that has an asset (with
    mixed resolution assets, the first clip decides).
    """
    for index in range(model.track_count):
        for clip in model.track(index).clips:
            if not clip.source:
                continue
            frame = renderer.frame_at(model, clip.start_ms + 0.5)
            if frame is not None:
                return int(frame[1]), int(frame[2])
    return int(fallback[0]), int(fallback[1])


def fingerprint(model, width, height, fps, base_dir):
    """工程指纹：工程 TOML 文本 + 宽高 + 帧率的 sha256。

    English: Project fingerprint: the sha256 of the project TOML text, the width and height,
    and the frame rate.
    """
    text = project_file.dump_project(model, base_dir)
    digest = hashlib.sha256(text.encode("utf-8"))
    digest.update(("%dx%d@%.6f" % (int(width), int(height), float(fps))).encode("ascii"))
    return digest.hexdigest()


def read_progress(path):
    """读断点文件；读不到或格式不对返回 None。

    English: Read the resume file; returns None when it cannot be read or is malformed.
    """
    try:
        with open(path, "rb") as stream:
            data = tomllib.load(stream)
    except FileNotFoundError:
        return None
    except (OSError, tomllib.TOMLDecodeError) as exc:
        log.warning("Cannot read the resume file (%s), treating it as absent", exc)
        return None
    section = data.get("export")
    if not isinstance(section, dict):
        return None
    return section


def write_progress(path, data):
    """原子写断点文件（临时文件 + 替换）。

    English: Atomically write the resume file (temp file + replace).
    """
    lines = ["[export]"]
    for key, value in data.items():
        if isinstance(value, bool):
            lines.append("%s = %s" % (key, "true" if value else "false"))
        elif isinstance(value, (int, float)):
            lines.append("%s = %r" % (key, value))
        else:
            lines.append("%s = %s" % (key, json.dumps(str(value), ensure_ascii=False)))
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8", newline="\n") as stream:
        stream.write("\n".join(lines) + "\n")
    os.replace(temp, path)


def export_project(model, output_path, renderer, *, width=None, height=None,
                   fps=None, should_cancel=None, on_progress=None,
                   keep_raw=False, bridge=None, audio=None, codec=None,
                   quality=0, audio_bitrate=0):
    """把时间线导出成 mp4，返回结果字典；失败抛 ExportError，取消抛 ExportCancelled。

    `should_cancel`：每帧问一次要不要停；`on_progress(stage, done, total)`：
    stage 是 "render" 或 "encode"。两个都是可选的。
    `audio`：给一个 `render.TimelineAudio` 就混 AAC 进去，None 是纯视频（设置里的开关）。
    `codec`：编码器名（`"libopenh264"` / `"mpeg4"`）；None 交给桥接层自己挑，
    先用 openh264，缺失时回退 mpeg4，不引入 GPL 编码器。
    `quality`：0..100 的码率旋钮（`render.ui` 里那根滑杆）；0 = 不指定，跟没这个参数一样。
    `audio_bitrate`：AAC 音频码率（bps）；0 = 默认 128 kbps（新建工程的“音频质量”设它）。

    English: Export the timeline to an mp4 and return a result dict; raises ExportError on
    failure and ExportCancelled on cancel.

    `should_cancel`: asked once per frame "should we stop?"; `on_progress(stage, done, total)`:
    stage is "render" or "encode". Both are optional.
    `audio`: pass a `render.TimelineAudio` to mix AAC in; None means video only (the switch
    in the settings).
    `codec`: the encoder name (`"libopenh264"` / `"mpeg4"`); None lets the bridge layer pick
    -- openh264 first, falling back to mpeg4 when it is missing, so no GPL encoder is
    introduced.
    `quality`: a 0..100 bitrate knob (the slider in `render.ui`); 0 = unspecified, same as
    not passing this parameter at all.
    `audio_bitrate`: the AAC audio bitrate (bps); 0 = the default 128 kbps (set by "audio
    quality" in the new project dialog).
    """
    log.info("Export starting: %s (%dx%d @ %.3f fps, codec %s, quality %s, audio bitrate %s)",
             output_path, width or 0, height or 0, float(fps or 0), codec, quality,
             audio_bitrate)
    bridge = bridge or bridge_module()
    fps = float(fps or model.fps or DEFAULT_FPS)
    if fps <= 0:
        fps = DEFAULT_FPS
    if width is None or height is None:
        width, height = output_size(model, renderer)
    width, height = int(width), int(height)
    if width <= 0 or height <= 0:
        raise ExportError("导出尺寸不对：%dx%d" % (width, height))
    frame_bytes = width * height * 3
    start_ms, end_ms, frame_total = content_range(model, fps)
    frames_path, progress_path = progress_paths(output_path)
    base_dir = os.path.dirname(os.path.abspath(output_path))
    mark = fingerprint(model, width, height, fps, base_dir)

    resumed = False
    frames_done = 0
    previous = read_progress(progress_path)
    if previous is not None:
        if previous.get("fingerprint") != mark:
            log.warning("Resume file does not match the current project; exporting from the start")
        elif int(previous.get("frames_total", -1)) != frame_total:
            log.warning("Frame count in the resume file does not match the current project; exporting from the start")
        elif not os.path.isfile(frames_path):
            log.warning("Frame dump file not found; exporting from the start")
        else:
            frames_done = max(0, min(int(previous.get("frames_done", 0)), frame_total))
            resumed = frames_done > 0
            leftover = os.path.getsize(frames_path) - frames_done * frame_bytes
            if leftover < 0:
                log.warning("Frame dump file is incomplete; exporting from the start")
                frames_done = 0
                resumed = False

    progress = {"version": PROGRESS_VERSION, "output": os.path.basename(output_path),
                "width": width, "height": height, "fps": fps,
                "start_ms": start_ms, "end_ms": end_ms,
                "frames_total": frame_total, "frames_done": frames_done,
                "fingerprint": mark}

    # ---------------------------------------------------------------- 阶段一：导帧
    # ---------------------------------------------------------------- stage one: frame dump
    if frames_done < frame_total:
        mode = "r+b" if frames_done > 0 else "wb"
        try:
            stream = open(frames_path, mode)
        except OSError as exc:
            raise ExportError("写不了临时导帧文件：%s" % exc)
        with stream:
            stream.seek(frames_done * frame_bytes)
            stream.truncate()
            # 一帧只分配一次缓冲区，之后每帧复用它（大分辨率下内存与拷贝都省下来）
            # Allocate the buffer for one frame once and reuse it for every frame after
            # (that saves both memory and copying at large resolutions)
            frame_buffer = (ctypes.c_ubyte * frame_bytes)()
            for index in range(frames_done, frame_total):
                if should_cancel is not None and should_cancel():
                    progress["frames_done"] = index
                    write_progress(progress_path, progress)
                    raise ExportCancelled("已在第 %d 帧取消" % index)
                if not _fill_frame(model, renderer, index, fps, width, height,
                                   frame_buffer, bridge, start_ms):
                    ctypes.memset(frame_buffer, 0, frame_bytes)   # 没素材 → 黑帧 / No asset -> black frame
                try:
                    stream.write(memoryview(frame_buffer))
                except OSError as exc:
                    raise ExportError("写导帧文件失败：%s" % exc)
                frames_done = index + 1
                if frames_done % PROGRESS_EVERY == 0 or frames_done == frame_total:
                    progress["frames_done"] = frames_done
                    write_progress(progress_path, progress)
                if on_progress is not None:
                    on_progress("render", frames_done, frame_total)
            progress["frames_done"] = frames_done
            write_progress(progress_path, progress)
    if on_progress is not None:
        on_progress("render", frame_total, frame_total)

    # ---------------------------------------------------------------- 阶段二：编码
    # ---------------------------------------------------------------- stage two: encode
    exporter = None
    audio_rate = 0
    audio_channels = 0
    if audio is not None:
        audio_rate = int(getattr(audio, "RATE", 48000))
        audio_channels = int(getattr(audio, "CHANNELS", 2))
    audio_written = 0
    try:
        exporter = bridge.FFmpegExporter()
        exporter.open(output_path, width, height, fps, codec, audio_rate,
                      audio_channels, quality, audio_bitrate)
        with open(frames_path, "rb") as stream:
            frame_buffer = bytearray(frame_bytes)     # 复用：不再每帧都 read 出新 bytes / Reused: no fresh bytes from read on every frame
            for index in range(frame_total):
                if should_cancel is not None and should_cancel():
                    raise ExportCancelled("已在编码第 %d 帧取消" % index)
                got = stream.readinto(frame_buffer)
                if got != frame_bytes:
                    raise ExportError("导帧文件在第 %d 帧处断了，重新导出即可" % index)
                exporter.write_frame(frame_buffer)
                if audio is not None:
                    # 每个视频帧配一段等长音频（按累计取整，避免帧率不是整数时越走越偏）
                    # Pair every video frame with an equally long stretch of audio (rounded on
                    # the running total, so a non-integer frame rate does not drift)
                    target = int(round((index + 1) * 1000.0 / fps / 1000.0 * audio_rate))
                    want = target - audio_written
                    if want > 0:
                        pcm = audio.samples(
                            model, start_ms + audio_written * 1000.0 / audio_rate, want)
                        exporter.write_audio(pcm)
                        audio_written += want
                if on_progress is not None:
                    on_progress("encode", index + 1, frame_total)
        if not exporter.close():
            exporter = None
            raise ExportError("编码器没有正常收尾")
        exporter = None
    except ExportCancelled:
        _close_quietly(exporter)
        _remove_quietly(output_path)          # 不留半成品 mp4，但保留导帧与进度 / No half-written mp4 left, but the frame dump and progress stay
        log.info("Export cancelled: %s (frame dump and progress kept, resume next time)", output_path)
        raise
    except (OSError, bridge.DecoderError) as exc:
        _close_quietly(exporter)
        _remove_quietly(output_path)
        raise ExportError("编码失败：%s" % exc)
    except ExportError:
        _close_quietly(exporter)
        _remove_quietly(output_path)
        raise

    if not keep_raw:
        _remove_quietly(frames_path)
        _remove_quietly(progress_path)
    log.info("Export finished: %s (%d frames, %s)", output_path, frame_total,
             "resumed from the last export" if resumed else "exported from the start")
    return {"output": output_path, "frames": frame_total, "width": width,
            "height": height, "fps": fps, "resumed": resumed,
            "start_ms": start_ms, "end_ms": end_ms}


def _fill_frame(model, renderer, index, fps, width, height, buffer, bridge,
                start_ms=0.0):
    """把第 index 帧写进 buffer（优先零拷贝）；写进去了返回 True，没素材返回 False。

    `start_ms` 是导出范围的起点：第 0 帧取的是工程内容的第一帧。
    内存考虑：先试 `renderer.frame_at_into`，像素由解码器直接写进 buffer；
    尺寸不一致或渲染器不支持时才退回 bytes 路径。

    English: Write frame number index into buffer (zero copy preferred); returns True when it
    was written, False when there is no asset.

    `start_ms` is the start of the export range: frame 0 is the first frame of the project
    content.
    Memory note: try `renderer.frame_at_into` first, so the decoder writes the pixels straight
    into buffer; only fall back to the bytes path when the sizes do not match or the renderer
    does not support it.
    """
    time_ms = float(start_ms) + index * 1000.0 / fps
    if hasattr(renderer, "frame_at_into"):
        filled = renderer.frame_at_into(model, time_ms, buffer)
        if filled is not None:
            _, got_width, got_height = filled
            if got_width == width and got_height == height:
                return True
    frame = renderer.frame_at(model, time_ms)
    if frame is None:
        return False
    rgb, source_width, source_height = frame
    if source_width == width and source_height == height:
        ctypes.memmove(buffer, bytes(rgb), len(buffer))
        return True
    scaled = bridge.scale_rgb(rgb, source_width, source_height, width, height)
    ctypes.memmove(buffer, bytes(scaled), len(buffer))
    return True


def _close_quietly(exporter):
    if exporter is not None:
        try:
            exporter.close()
        except (OSError, ValueError, TypeError) as exc:
            log.warning("Failed to close the encoder: %s", exc)


def _remove_quietly(path):
    """删临时文件；删不掉只记日志。

    English: Delete a temp file; when it cannot be deleted, only log it.
    """
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError as exc:
        log.warning("Cannot delete %s: %s", path, exc)
