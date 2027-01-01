# -*- coding: utf-8 -*-

import json
import logging
import os
import tempfile
import tomllib
from dataclasses import dataclass, field

from timeline_model import TimelineClip, TimelineMarker, TimelineTrack

log = logging.getLogger(__name__)

PROJECT_VERSION = 1
DEFAULT_FPS = 30.0
DEFAULT_DURATION_MS = 60000.0

_TOP_LEVEL_KEYS = ("project", "track", "marker")
_CLIP_KEYS = ("label", "start_ms", "duration_ms", "source", "source_in_ms",
              "source_duration_ms", "gain", "fade_in_ms", "fade_out_ms")
_TRACK_KEYS = ("title", "muted", "hidden", "locked", "clip")
_PROJECT_KEYS = ("version", "fps", "duration_ms", "width", "height",
                 "video_quality", "audio_bitrate")


class ProjectReadError(Exception):
    """工程文件根本读不了（不存在或不是合法 TOML）；这一层错误要提示用户。

    English: The project file cannot be read at all (it does not exist, or it is not valid
    TOML); this level of error has to be shown to the user.
    """


@dataclass
class ProjectData:
    """读出来的工程内容（纯数据，不含 Qt 对象）。

    English: The project content that was read (plain data, no Qt objects).
    """

    version: int = PROJECT_VERSION
    fps: float = DEFAULT_FPS
    duration_ms: float = DEFAULT_DURATION_MS
    # 工程级参数：画布大小、视频质量、音频码率，新建工程时设
    # Project-level parameters: canvas size, video quality, audio bitrate
    # (set when a new project is created)
    width: int = 1280
    height: int = 720
    video_quality: int = 50
    audio_bitrate: int = 128000
    tracks: list = field(default_factory=list)
    markers: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def write_project(path, model):
    """把时间线模型写成 TOML 文件；失败抛 OSError，由调用方提示用户。

    English: Write the timeline model as a TOML file; raises OSError on failure so the
    caller can tell the user.
    """
    directory = os.path.dirname(os.path.abspath(path))
    text = dump_project(model, directory)
    os.makedirs(directory, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(
        dir=directory, prefix=".project-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        os.replace(temp_name, path)
    except OSError:
        _remove_quietly(temp_name)
        raise
    log.info("Project written to disk: %s (%d tracks)", path, model.track_count)
    return True


def dump_project(model, base_dir):
    """把模型转成 TOML 文本（单独拆出来，单元测试不必落盘）。

    English: Turn the model into TOML text (split out on its own so unit tests do not have
    to touch the disk).
    """
    lines = ["[project]",
             "version = %d" % PROJECT_VERSION,
             "fps = %s" % _format_float(model.fps),
             "duration_ms = %s" % _format_float(model.duration_ms),
             "width = %d" % int(getattr(model, "width", 1280)),
             "height = %d" % int(getattr(model, "height", 720)),
             "video_quality = %d" % int(getattr(model, "video_quality", 50)),
             "audio_bitrate = %d" % int(getattr(model, "audio_bitrate", 128000)),
             ""]
    for track in model.tracks():
        lines.append("[[track]]")
        lines.append("title = %s" % _format_string(track.title))
        lines.append("muted = %s" % _format_bool(track.muted))
        lines.append("hidden = %s" % _format_bool(track.hidden))
        lines.append("locked = %s" % _format_bool(track.locked))
        lines.append("")
        for clip in track.clips:
            lines.append("[[track.clip]]")
            lines.append("label = %s" % _format_string(clip.label))
            lines.append("start_ms = %s" % _format_float(clip.start_ms))
            lines.append("duration_ms = %s" % _format_float(clip.duration_ms))
            lines.append("source = %s" % _format_string(
                store_path(clip.source, base_dir)))
            lines.append("source_in_ms = %s" % _format_float(clip.source_in_ms))
            lines.append("source_duration_ms = %s"
                         % _format_float(clip.source_duration_ms))
            # 音量与淡入淡出：默认值不写进文件，保持老工程文件干净
            # Gain and fades: default values are not written to the file, keeping old
            # project files clean
            if abs(clip.gain - 1.0) > 1e-9:
                lines.append("gain = %s" % _format_float(clip.gain))
            if clip.fade_in_ms > 1e-9:
                lines.append("fade_in_ms = %s" % _format_float(clip.fade_in_ms))
            if clip.fade_out_ms > 1e-9:
                lines.append("fade_out_ms = %s" % _format_float(clip.fade_out_ms))
            lines.append("")
    for marker in model.markers():
        lines.append("[[marker]]")
        lines.append("at_ms = %s" % _format_float(marker.at_ms))
        lines.append("label = %s" % _format_string(marker.label))
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def read_project(path):
    """读工程文件，返回 ProjectData；字段级问题进 `warnings`，不抛异常。

    English: Read a project file and return ProjectData; field-level problems go into
    `warnings` without raising.
    """
    data = ProjectData()
    base_dir = os.path.dirname(os.path.abspath(path))
    try:
        with open(path, "rb") as stream:
            raw = tomllib.load(stream)
    except FileNotFoundError:
        raise ProjectReadError("找不到工程文件：%s" % os.path.basename(path))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ProjectReadError("工程文件读不出来：%s" % exc)

    for key in raw:
        if key not in _TOP_LEVEL_KEYS:
            data.warnings.append("忽略了不认识的顶层字段：%s" % key)

    project = raw.get("project")
    if not isinstance(project, dict):
        data.warnings.append("缺少 [project] 段，按默认值处理")
        project = {}
    for key in project:
        if key not in _PROJECT_KEYS:
            data.warnings.append("忽略了不认识的 project 字段：%s" % key)

    data.version = _read_int(project.get("version"), PROJECT_VERSION,
                             "project.version", data)
    if data.version > PROJECT_VERSION:
        data.warnings.append(
            "工程由更新的版本保存（version = %d，本程序支持 %d），有一部分字段可能读不懂"
            % (data.version, PROJECT_VERSION))
    data.width = _read_int(project.get("width"), 1280, "project.width", data)
    data.height = _read_int(project.get("height"), 720, "project.height", data)
    data.video_quality = _read_int(project.get("video_quality"), 50,
                                   "project.video_quality", data)
    data.audio_bitrate = _read_int(project.get("audio_bitrate"), 128000,
                                   "project.audio_bitrate", data)
    data.fps = _read_float(project.get("fps"), DEFAULT_FPS, "project.fps", data)
    if data.fps <= 0:
        data.warnings.append("project.fps 不是正数，改用默认值 %.1f" % DEFAULT_FPS)
        data.fps = DEFAULT_FPS
    data.duration_ms = _read_float(project.get("duration_ms"),
                                   DEFAULT_DURATION_MS, "project.duration_ms",
                                   data)

    raw_tracks = raw.get("track")
    if raw_tracks is None:
        data.warnings.append("没有 [[track]] 段，时间线是空的")
        raw_tracks = []
    if not isinstance(raw_tracks, list):
        data.warnings.append("[[track]] 格式不对，按空时间线处理")
        raw_tracks = []
    for number, raw_track in enumerate(raw_tracks, 1):
        data.tracks.append(
            _read_track(raw_track, number, base_dir, data))
    data.markers = _read_markers(raw, data)
    log.info("Project read: %s (%d tracks, %d markers, %d tolerant-read notes)",
             path, len(data.tracks), len(data.markers), len(data.warnings))
    for warning in data.warnings:
        log.warning("Reading project: %s", warning)
    return data


def _read_markers(raw, data):
    """读 `[[marker]]` 标记点；坏条目跳过并告警。

    English: Read the `[[marker]]` markers; bad entries are skipped with a warning.
    """
    raw_markers = raw.get("marker")
    if raw_markers is None:
        return []
    if not isinstance(raw_markers, list):
        data.warnings.append("[[marker]] 格式不对，已忽略标记点")
        return []
    markers = []
    for number, raw_marker in enumerate(raw_markers, 1):
        if not isinstance(raw_marker, dict):
            data.warnings.append("第 %d 个 marker 不是表，已跳过" % number)
            continue
        if "at_ms" not in raw_marker:
            data.warnings.append("第 %d 个 marker 缺少 at_ms，已跳过" % number)
            continue
        label = raw_marker.get("label")
        markers.append(TimelineMarker(
            _read_float(raw_marker.get("at_ms"), 0.0, "marker.at_ms", data),
            label if isinstance(label, str) else ""))
    return markers


def apply_project(model, data):
    """把 ProjectData 装进 TimelineModel；信号只发一次，不重复通知。

    English: Load ProjectData into the TimelineModel; signals are emitted once, with no
    duplicate notifications.
    """
    model.set_duration(data.duration_ms)
    model.set_fps(data.fps)
    model.set_canvas(getattr(data, "width", 1280), getattr(data, "height", 720))
    model.set_quality(getattr(data, "video_quality", 50),
                      getattr(data, "audio_bitrate", 128000))
    tracks = []
    for number, entry in enumerate(data.tracks, 1):
        title = entry.title or model.default_track_title(number)
        tracks.append(TimelineTrack(title, entry.muted, entry.hidden,
                                    list(entry.clips)))
    model.replace_tracks(tracks)
    model.set_markers(data.markers)
    return model


def store_path(path, base_dir):
    """素材路径尽量存成相对工程目录，工程文件不写死绝对路径。

    English: Store the asset path relative to the project directory where possible, so the
    project file does not hard-code an absolute path.
    """
    if not path:
        return ""
    try:
        relative = os.path.relpath(path, base_dir)
    except ValueError:
        # 跨盘符时没法相对：存成规范化的绝对路径，并统一用正斜杠
        # Across drives a relative path is impossible: store a normalized absolute path
        # and always use forward slashes
        return os.path.normpath(path).replace("\\", "/")
    return relative.replace("\\", "/")


def load_path(stored, base_dir):
    """把工程文件里存的素材路径还原成当前机器上可用的路径。

    English: Turn an asset path stored in the project file back into a path that works on
    this machine.
    """
    if not stored:
        return ""
    if os.path.isabs(stored):
        return os.path.normpath(stored)
    return os.path.normpath(os.path.join(base_dir, stored))


def _read_track(raw_track, number, base_dir, data):
    """读一条轨道；坏的轨道退化成空轨并告警，不让整个工程读不出来。

    English: Read one track; a bad track degrades into an empty track with a warning, so the
    whole project does not fail to load.
    """
    if not isinstance(raw_track, dict):
        data.warnings.append("第 %d 条 track 不是表，已跳过" % number)
        return TimelineTrack("")
    for key in raw_track:
        if key not in _TRACK_KEYS:
            data.warnings.append("第 %d 条 track 有不认识的字段：%s" % (number, key))
    title = raw_track.get("title")
    if not isinstance(title, str):
        title = ""
    track = TimelineTrack(title, bool(raw_track.get("muted", False)),
                          bool(raw_track.get("hidden", False)), [],
                          bool(raw_track.get("locked", False)))
    raw_clips = raw_track.get("clip") or []
    if not isinstance(raw_clips, list):
        data.warnings.append("第 %d 条 track 的 clip 段格式不对，按空轨处理" % number)
        raw_clips = []
    for position, raw_clip in enumerate(raw_clips, 1):
        clip = _read_clip(raw_clip, number, position, base_dir, data)
        if clip is not None:
            track.clips.append(clip)
    return track


def _read_clip(raw_clip, track_number, position, base_dir, data):
    """读一个片段；缺 start_ms / duration_ms 的片段会被跳过并告警。

    English: Read one clip; a clip missing start_ms / duration_ms is skipped with a warning.
    """
    where = "track %d 的第 %d 个 clip" % (track_number, position)
    if not isinstance(raw_clip, dict):
        data.warnings.append("%s 不是表，已跳过" % where)
        return None
    for key in raw_clip:
        if key not in _CLIP_KEYS:
            data.warnings.append("%s 有不认识的字段：%s" % (where, key))
    if "start_ms" not in raw_clip or "duration_ms" not in raw_clip:
        data.warnings.append("%s 缺少 start_ms 或 duration_ms，已跳过" % where)
        return None
    start_ms = _read_float(raw_clip.get("start_ms"), 0.0, where + ".start_ms", data)
    duration_ms = _read_float(raw_clip.get("duration_ms"), 0.0,
                              where + ".duration_ms", data)
    if duration_ms < 0 or start_ms < 0:
        data.warnings.append("%s 的位置或时长为负数，已按 0 处理" % where)
        start_ms = max(0.0, start_ms)
        duration_ms = max(0.0, duration_ms)
    label = raw_clip.get("label")
    stored_source = raw_clip.get("source")
    return TimelineClip(start_ms, duration_ms,
                        label if isinstance(label, str) else "",
                        load_path(stored_source, base_dir)
                        if isinstance(stored_source, str) else "",
                        _read_float(raw_clip.get("source_in_ms"), 0.0,
                                    where + ".source_in_ms", data),
                        _read_float(raw_clip.get("source_duration_ms"), 0.0,
                                    where + ".source_duration_ms", data),
                        _read_float(raw_clip.get("gain"), 1.0,
                                    where + ".gain", data),
                        _read_float(raw_clip.get("fade_in_ms"), 0.0,
                                    where + ".fade_in_ms", data),
                        _read_float(raw_clip.get("fade_out_ms"), 0.0,
                                    where + ".fade_out_ms", data))


def _read_float(value, default, name, data):
    """取浮点数；类型不对或缺失时用默认值并告警。

    English: Read a float; when the type is wrong or the field is missing, use the default
    and warn.
    """
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        data.warnings.append("%s 不是数字（%r），改用默认值 %s" % (name, value, default))
        return default
    return float(value)


def _read_int(value, default, name, data):
    """取整数；缺失或类型不对时用默认值并告警。

    English: Read an int; when it is missing or the type is wrong, use the default and warn.
    """
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        data.warnings.append("%s 不是整数（%r），改用默认值 %s" % (name, value, default))
        return default
    return int(value)


def _format_float(value):
    """浮点数 → TOML 字面量；保证是浮点写法（带小数点），人眼能看出单位。

    English: Float -> TOML literal; always written as a float (with a decimal point) so a
    human can see the unit at a glance.
    """
    return repr(float(value))


def _format_bool(value):
    return "true" if value else "false"


def _format_string(value):
    """字符串 → TOML 基本字符串（json 的转义规则对 TOML 基本字符串是安全的）。

    English: String -> TOML basic string (the json escaping rules are safe for TOML basic
    strings).
    """
    return json.dumps(str(value), ensure_ascii=False)


def _remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass
