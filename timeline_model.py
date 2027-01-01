# -*- coding: utf-8 -*-

from dataclasses import dataclass, field

from PySide6.QtCore import QCoreApplication, QObject, Signal


def ms_to_frame(ms, fps):
    """毫秒 → 帧号。取整策略：四舍五入到最近帧，避免长片累积偏差。

    fps <= 0 视为无效，返回 0，不做除以零。

    English: Milliseconds -> frame number. Rounding rule: round to the nearest frame,
    so a long project does not drift.

    fps <= 0 counts as invalid and returns 0; the code never divides by zero.
    """
    if fps <= 0:
        return 0
    return int(round(float(ms) / 1000.0 * float(fps)))


class TimelineHistory(object):
    """撤销 / 重做：存“改之前 / 之后”两份快照，最多留 MAX_STEPS 步。

    用法（界面侧）：
        history.begin()            # 改模型之前先登记
        ...改模型...
        history.commit("移动片段")  # 模型真的变了才入栈，没变就丢弃这一笔

    连续拖动这类一直在改模型的操作，只在按下时 begin、松开时 commit 一次。
    这里不画 Qt 对象，也不发信号 —— 恢复后由 TimelineModel 自己发，只发一次。

    English: Undo / redo: keep two snapshots -- "before" and "after" -- and hold at most
    MAX_STEPS steps.

    How to use it (UI side):
        history.begin()            # register the state before touching the model
        ...modify the model...
        history.commit("Move clip")  # only pushed when the model really changed; dropped otherwise

    For continuous work such as dragging, where the model keeps changing all the way, call
    begin once on press and commit once on release.
    No Qt object is drawn and no signal is emitted here; TimelineModel emits them itself
    after restoring, once per restore.
    """

    MAX_STEPS = 100

    def __init__(self, model, max_steps=MAX_STEPS):
        self._model = model
        self._max_steps = max(1, int(max_steps))
        self._pending = None
        self._pending_label = ""
        self._undo = []
        self._redo = []

    def begin(self, label=""):
        """记下改之前的状态，还没入栈；嵌套调用只记第一次。

        English: Record the state before the change, not pushed yet; a nested call only
        records the first one.
        """
        if self._pending is None:
            self._pending = self._model.snapshot_state()
            self._pending_label = label

    def commit(self, label=None):
        """begin 之后模型真的变了才入栈；返回是否入栈。

        English: Push the step only when the model really changed since begin; returns
        whether it was pushed.
        """
        if self._pending is None:
            return False
        before, self._pending = self._pending, None
        name = label or self._pending_label
        after = self._model.snapshot_state()
        if before == after:
            return False
        self._undo.append((name, before, after))
        self._redo = []
        if len(self._undo) > self._max_steps:
            self._undo.pop(0)
        return True

    def cancel(self):
        """放弃这次 begin（改动没成功或被取消）。

        English: Drop this begin (the change did not go through, or was cancelled).
        """
        self._pending = None

    def can_undo(self):
        return bool(self._undo)

    def can_redo(self):
        return bool(self._redo)

    def undo_label(self):
        return self._undo[-1][0] if self._undo else ""

    def redo_label(self):
        return self._redo[-1][0] if self._redo else ""

    def undo(self):
        """撤回一步，返回这一步的名字；没有可撤的步骤时返回 None。

        English: Undo one step and return its name; returns None when there is nothing to
        undo.
        """
        if not self._undo:
            return None
        name, before, after = self._undo.pop()
        self._model.restore_state(before)
        self._redo.append((name, before, after))
        return name

    def redo(self):
        """重做一步，返回这一步的名字；没有可重做的步骤时返回 None。

        English: Redo one step and return its name; returns None when there is nothing to
        redo.
        """
        if not self._redo:
            return None
        name, before, after = self._redo.pop()
        self._model.restore_state(after)
        self._undo.append((name, before, after))
        return name

    def clear(self):
        self._pending = None
        self._undo = []
        self._redo = []


def frame_to_ms(frame, fps):
    """帧号 → 毫秒，与 `ms_to_frame` 互逆；整份代码只有这一份换算实现。

    English: Frame number -> milliseconds, the inverse of `ms_to_frame`; this is the only
    conversion implementation in the codebase.
    """
    if fps <= 0:
        return 0.0
    return float(frame) / float(fps) * 1000.0


@dataclass
class TimelineClip:
    """时间线上的一段片段。

    字段（单位写在名字里）：
        start_ms            片段在时间线上的起点
        duration_ms         片段在时间线上占的时长
        label               显示名（一般是素材文件名）
        source              素材路径（空字符串表示还没有素材源的占位片段）
        source_in_ms        从素材的第几毫秒开始取
        source_duration_ms  素材总时长（用于判断截取是否越界）

    English: One clip on the timeline.

    Fields (the unit is in the name):
        start_ms            where the clip starts on the timeline
        duration_ms         how long the clip occupies on the timeline
        label               display name (usually the asset file name)
        source              asset path (an empty string means a placeholder clip with no source yet)
        source_in_ms        which millisecond of the asset to start from
        source_duration_ms  total length of the asset (used to tell whether the trim is out of range)
    """

    start_ms: float
    duration_ms: float
    label: str = ""
    source: str = ""
    source_in_ms: float = 0.0
    source_duration_ms: float = 0.0
    gain: float = 1.0            # 音量（1.0 = 原样；0 = 静音；可到 2.0） / Volume (1.0 = as is; 0 = silent; can go up to 2.0)
    fade_in_ms: float = 0.0      # 淡入时长 / Fade-in length
    fade_out_ms: float = 0.0     # 淡出时长 / Fade-out length

    @property
    def end_ms(self):
        """片段在时间线上的终点（起点 + 时长）。

        English: Where the clip ends on the timeline (start + duration).
        """
        return self.start_ms + self.duration_ms

    def source_out_ms(self):
        """片段用到的素材终点 = 素材内入点 + 片段时长。

        English: The end point of the asset used by the clip = source in point + clip
        duration.
        """
        return self.source_in_ms + self.duration_ms


@dataclass
class TimelineMarker:
    """时间线上的标记点（MAD/AMV 打谱卡点用，标画面节拍位置）。

    English: A marker on the timeline (used for beat-sync charts in MAD/AMV, to mark where
    the picture hits the beat).
    """

    at_ms: float
    label: str = ""


@dataclass
class TimelineTrack:
    """一条轨道。

    `locked` 放在最后：老的 `TimelineTrack(title, muted, hidden, clips)` 位置参数写法照旧可用。
    锁定是数据层不变量：锁上的轨道不许增删改片段，界面只负责把它显示出来。

    English: One track.

    `locked` comes last: the old positional call `TimelineTrack(title, muted, hidden, clips)`
    still works.
    Locking is a data-layer invariant -- a locked track may not have clips added, removed or
    changed; the UI only shows that state.
    """

    title: str
    muted: bool = False
    hidden: bool = False
    clips: list = field(default_factory=list)
    locked: bool = False


class TimelineModel(QObject):
    tracksChanged = Signal()
    trackChanged = Signal(int)
    durationChanged = Signal(float)
    fpsChanged = Signal(float)
    markersChanged = Signal()
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tracks = []
        self._markers = []
        self._duration_ms = 60000.0
        self._fps = 30.0
        # 工程级参数：画布大小、视频质量、音频码率。新建工程时设，
        # 导出设置窗口拿它当默认值，存进工程文件的 [project] 段。
        # Project-level parameters: canvas size, video quality, audio bitrate.
        # Set when a new project is created; the export settings dialog uses them as defaults,
        # and the [project] section of the project file stores them.
        self._width = 1280
        self._height = 720
        self._video_quality = 50
        self._audio_bitrate = 128000

    @property
    def duration_ms(self):
        return self._duration_ms

    @property
    def fps(self):
        return self._fps

    # --- 工程级参数（画布 / 质量）---
    # --- Project-level parameters (canvas / quality) ---
    @property
    def width(self):
        return self._width

    @property
    def height(self):
        return self._height

    @property
    def video_quality(self):
        return self._video_quality

    @property
    def audio_bitrate(self):
        return self._audio_bitrate

    def set_canvas(self, width, height):
        self._width = max(16, int(width))
        self._height = max(16, int(height))
        self.changed.emit()

    def set_quality(self, video_quality=None, audio_bitrate=None):
        if video_quality is not None:
            self._video_quality = max(0, min(100, int(video_quality)))
        if audio_bitrate is not None:
            self._audio_bitrate = max(32000, int(audio_bitrate))
        self.changed.emit()

    @property
    def track_count(self):
        return len(self._tracks)

    def track(self, index):
        return self._tracks[index]

    def tracks(self):
        return tuple(self._tracks)

    def content_end_ms(self):
        """所有轨道上片段的最晚结束时间，即内容有多长；空时间线返回 0。

        画布时长按它自适应，默认不再是固定的 2:00。

        English: The latest end time among the clips on all tracks, that is, how long the
        content is; returns 0 for an empty timeline.

        The canvas duration follows it; the default is no longer a fixed 2:00.
        """
        end = 0.0
        for track in self._tracks:
            for clip in track.clips:
                end = max(end, clip.end_ms)
        return end

    def set_duration(self, ms):
        ms = max(0.0, float(ms))
        if ms == self._duration_ms:
            return
        self._duration_ms = ms
        self.durationChanged.emit(ms)
        self.changed.emit()

    def set_fps(self, fps):
        fps = float(fps)
        if fps == self._fps:
            return
        self._fps = fps
        self.fpsChanged.emit(fps)
        self.changed.emit()

    def add_track(self, title=None):
        if title is None:
            title = self.default_track_title(len(self._tracks) + 1)
        self._tracks.append(TimelineTrack(title))
        self.tracksChanged.emit()
        self.changed.emit()
        return len(self._tracks) - 1

    def insert_track(self, index, title=None):
        """在 `index` 处插一条新轨道（0 = 最上面）；返回插入后的轨道号。

        English: Insert a new track at `index` (0 = the very top); returns the track number
        after inserting.
        """
        index = max(0, min(int(index), len(self._tracks)))
        if title is None:
            title = self.default_track_title(len(self._tracks) + 1)
        self._tracks.insert(index, TimelineTrack(title))
        self.tracksChanged.emit()
        self.changed.emit()
        return index

    def remove_track(self, index):
        """删掉一条轨道，连它的片段一起删；只剩一条时拒绝删除并返回 False（不变量：至少 1 条）。

        English: Remove a track together with its clips; refuses to remove the last one and
        returns False (invariant: at least 1 track).
        """
        if len(self._tracks) <= 1 or not (0 <= index < len(self._tracks)):
            return False
        del self._tracks[index]
        self.tracksChanged.emit()
        self.changed.emit()
        return True

    def move_track(self, index, delta):
        """把轨道上 / 下挪 `delta` 格（+1 = 往下 / 往后，-1 = 往上 / 往前）；返回挪完后的号。

        English: Move the track up / down by `delta` slots (+1 = down / later, -1 = up /
        earlier); returns the track number after moving.
        """
        target = int(index) + int(delta)
        if not (0 <= index < len(self._tracks)):
            return index
        if not (0 <= target < len(self._tracks)) or target == index:
            return index
        track = self._tracks.pop(index)
        self._tracks.insert(target, track)
        self.tracksChanged.emit()
        self.changed.emit()
        return target

    def ensure_track_count(self, count):
        count = max(0, int(count))
        if count <= len(self._tracks):
            return
        while len(self._tracks) < count:
            self._tracks.append(TimelineTrack(
                self.default_track_title(len(self._tracks) + 1)))
        self.tracksChanged.emit()
        self.changed.emit()

    @staticmethod
    def default_track_title(number):
        """默认轨道名（走 .lang）；读工程文件时缺 title 也用它。

        English: Default track name (goes through .lang); also used when a project file has
        no title.
        """
        return QCoreApplication.translate("BakerMovie", u"Track {0}").format(number)

    # ------------------------------------------------------------ 标记点
    # ------------------------------------------------------------ Markers

    def markers(self):
        """所有标记点，按时间排序的元组。

        English: All markers, a tuple sorted by time.
        """
        return tuple(self._markers)

    def add_marker(self, at_ms, label=""):
        """在 `at_ms` 加一个标记点并返回它；同一位置重复添加只保留一个。

        English: Add a marker at `at_ms` and return it; adding twice at the same spot keeps
        only one.
        """
        at_ms = max(0.0, float(at_ms))
        for existing in self._markers:
            if abs(existing.at_ms - at_ms) < 1e-6:
                return existing
        marker = TimelineMarker(at_ms, label or "")
        self._markers.append(marker)
        self._markers.sort(key=lambda item: item.at_ms)
        self.markersChanged.emit()
        self.changed.emit()
        return marker

    def remove_marker(self, marker):
        """删掉一个标记点；不在列表里就返回 False。

        English: Remove a marker; returns False when it is not in the list.
        """
        if marker not in self._markers:
            return False
        self._markers.remove(marker)
        self.markersChanged.emit()
        self.changed.emit()
        return True

    def move_marker(self, marker, at_ms):
        """挪动标记点（拖动用）；返回是否真的变了。

        English: Move a marker (used while dragging); returns whether it really changed.
        """
        if marker not in self._markers:
            return False
        at_ms = max(0.0, float(at_ms))
        if marker.at_ms == at_ms:
            return False
        marker.at_ms = at_ms
        self._markers.sort(key=lambda item: item.at_ms)
        self.markersChanged.emit()
        self.changed.emit()
        return True

    def set_marker_label(self, marker, label):
        """给标记点改个名字（右键菜单 / F2，对应 VEGAS 的 marker name）；返回是否真的变了。

        名字只是备注，不参与混音与导出，所以这里只发信号、不动时长。

        English: Give a marker a new name (context menu / F2, the VEGAS marker name); returns
        whether it really changed.

        The name is only a note -- it takes no part in mixing or export, so this only emits
        signals and leaves the durations alone.
        """
        if marker not in self._markers:
            return False
        label = (label or "").strip()
        if marker.label == label:
            return False
        marker.label = label
        self.markersChanged.emit()
        self.changed.emit()
        return True

    def marker_near(self, at_ms, tolerance_ms):
        """离 `at_ms` 最近、且落在容差内的标记点；没有就返回 None（吸附用）。

        English: The marker closest to `at_ms` that still falls inside the tolerance;
        returns None when there is none (used for snapping).
        """
        best = None
        best_distance = float(tolerance_ms)
        for marker in self._markers:
            distance = abs(marker.at_ms - float(at_ms))
            if distance <= best_distance:
                best = marker
                best_distance = distance
        return best

    def set_markers(self, markers):
        """整体替换标记点（读工程文件 / 撤销恢复时用）；只发一次信号。

        English: Replace all markers at once (used when reading a project file, or restoring
        for undo); emits signals only once.
        """
        self._markers = sorted(
            (TimelineMarker(float(item.at_ms), item.label or "") for item in markers),
            key=lambda item: item.at_ms)
        self.markersChanged.emit()
        self.changed.emit()

    # ------------------------------------------------------------ 快照（供撤销 / 重做用）
    # ------------------------------------------------------------ Snapshots (for undo / redo)

    def snapshot_state(self):
        """把整份时间线内容快照成可比较的纯数据，供撤销 / 重做用，不含界面状态。

        字段顺序固定，所以两份快照可以直接用 `==` 比出有没有真的改过。

        English: Snapshot the whole timeline content into comparable plain data, for undo /
        redo, without any UI state.

        The field order is fixed, so two snapshots can be compared directly with `==` to tell
        whether anything really changed.
        """
        tracks = []
        for track in self._tracks:
            clips = [(float(c.start_ms), float(c.duration_ms), c.label, c.source,
                      float(c.source_in_ms), float(c.source_duration_ms),
                      float(c.gain), float(c.fade_in_ms), float(c.fade_out_ms))
                     for c in track.clips]
            tracks.append((track.title, bool(track.muted), bool(track.hidden),
                           bool(track.locked), tuple(clips)))
        markers = tuple((float(m.at_ms), m.label) for m in self._markers)
        return (float(self._fps), float(self._duration_ms), tuple(tracks), markers)

    def restore_state(self, state):
        """按快照整体恢复（撤销 / 重做）；每个信号只发一次。

        English: Restore everything from a snapshot (undo / redo); each signal is emitted
        only once.
        """
        fps, duration_ms, tracks, markers = state
        self._fps = float(fps)
        self._duration_ms = float(duration_ms)
        self._tracks = []
        for title, muted, hidden, locked, clips in tracks:
            track = TimelineTrack(title, bool(muted), bool(hidden), [], bool(locked))
            for (start_ms, dur_ms, label, source, source_in, source_dur,
                 gain, fade_in, fade_out) in clips:
                track.clips.append(TimelineClip(float(start_ms), float(dur_ms), label,
                                                source, float(source_in),
                                                float(source_dur), float(gain),
                                                float(fade_in), float(fade_out)))
            self._tracks.append(track)
        self._markers = [TimelineMarker(float(at_ms), label) for at_ms, label in markers]
        self.fpsChanged.emit(self._fps)
        self.durationChanged.emit(self._duration_ms)
        self.markersChanged.emit()
        self.tracksChanged.emit()
        self.changed.emit()

    def replace_tracks(self, tracks):
        """整体换掉轨道数据（读工程文件时用）；只发一次 tracksChanged。

        English: Replace the track data as a whole (used when reading a project file); emits
        tracksChanged only once.
        """
        self._tracks = list(tracks)
        self.tracksChanged.emit()
        self.changed.emit()

    def set_track_title(self, index, title):
        track = self._tracks[index]
        if track.title == title:
            return
        track.title = title
        self.trackChanged.emit(index)
        self.changed.emit()

    def set_track_muted(self, index, muted):
        track = self._tracks[index]
        muted = bool(muted)
        if track.muted == muted:
            return
        track.muted = muted
        self.trackChanged.emit(index)
        self.changed.emit()

    def set_track_hidden(self, index, hidden):
        track = self._tracks[index]
        hidden = bool(hidden)
        if track.hidden == hidden:
            return
        track.hidden = hidden
        self.trackChanged.emit(index)
        self.changed.emit()

    def set_track_locked(self, index, locked):
        """锁 / 解锁一条轨道：锁上以后该轨道的片段不许增删改（数据层不变量）。

        English: Lock or unlock a track: once locked, the clips on that track may not be
        added, removed or changed (a data-layer invariant).
        """
        track = self._tracks[index]
        locked = bool(locked)
        if track.locked == locked:
            return
        track.locked = locked
        self.trackChanged.emit(index)
        self.changed.emit()

    def frame_ms(self):
        """一帧有多少毫秒；帧率无效时按 30fps 兜底，不做除零。

        English: How many milliseconds one frame is; falls back to 30fps when the frame rate
        is invalid, and never divides by zero.
        """
        fps = self._fps if self._fps > 0 else 30.0
        return frame_to_ms(1, fps)

    def add_clip(self, index, start_ms, duration_ms, label="", source="",
                 source_in_ms=0.0, source_duration_ms=0.0,
                 gain=1.0, fade_in_ms=0.0, fade_out_ms=0.0):
        """加一个片段到指定轨道并返回它；老调用只给前三个参数也照旧可用。

        轨道被锁定时不动作，返回 None（锁定是数据层不变量，不靠界面自觉）。

        English: Add a clip to the given track and return it; old calls that pass only the
        first three arguments still work.

        Does nothing and returns None when the track is locked (locking is a data-layer
        invariant, not something the UI is trusted to respect).
        """
        track = self._tracks[index]
        if track.locked:
            return None
        clip = TimelineClip(float(start_ms), float(duration_ms), label or "",
                            source or "", float(source_in_ms),
                            float(source_duration_ms), float(gain),
                            float(fade_in_ms), float(fade_out_ms))
        track.clips.append(clip)
        self.trackChanged.emit(index)
        self.changed.emit()
        return clip

    def clip_at(self, index, at_ms):
        """取指定时间点上的片段（可能为 None）；片段按加入顺序排，取第一个命中的。

        English: Get the clip at the given time (may be None); clips are ordered by when
        they were added, and the first hit wins.
        """
        track = self._tracks[index]
        for clip in track.clips:
            if clip.start_ms <= at_ms < clip.end_ms:
                return clip
        return None

    def track_end_ms(self, index):
        """该轨道最后一个片段的结束时间；空轨返回 0。

        English: End time of the last clip on that track; returns 0 for an empty track.
        """
        track = self._tracks[index]
        if not track.clips:
            return 0.0
        return max(clip.end_ms for clip in track.clips)

    def split_clip(self, index, clip, at_ms, min_gap_ms=None):
        """在 `at_ms` 处把片段切成两段，返回左段与右段；切不动时返回 None。

        约束：
          - 两段时长之和等于原时长（浮点直接相加，不做二次换算，避免累积误差）；
          - 右段的素材入点 = 原入点 + 左段时长，两段源入点保持连续；
          - 切点离边缘不足 `min_gap_ms` 时不动作，返回 None；
            `min_gap_ms` 默认取 1 帧（MAD 对帧的最小单位）。
          - 轨道被锁定时不动作。

        English: Split the clip into two at `at_ms` and return the left and right parts;
        returns None when it cannot be cut.

        Constraints:
          - The two durations add up to the original duration (plain float addition, no
            second conversion, so no error accumulates);
          - The right part's source in point = original in point + left duration, so the two
            source in points stay continuous;
          - When the cut point is closer than `min_gap_ms` to an edge, do nothing and return
            None;
            `min_gap_ms` defaults to 1 frame (for MAD the smallest unit is a frame).
          - Does nothing when the track is locked.
        """
        track = self._tracks[index]
        if track.locked or clip not in track.clips:
            return None
        min_gap_ms = self.frame_ms() if min_gap_ms is None else float(min_gap_ms)
        cut_ms = float(at_ms)
        if (cut_ms - clip.start_ms) < min_gap_ms:
            return None
        if (clip.end_ms - cut_ms) < min_gap_ms:
            return None
        # 两段都继承音量与淡入淡出（切一次不该把音量改掉）
        # Both halves inherit the gain and the fades (a cut must not change the volume)
        left = TimelineClip(clip.start_ms, cut_ms - clip.start_ms, clip.label,
                            clip.source, clip.source_in_ms,
                            clip.source_duration_ms, clip.gain,
                            clip.fade_in_ms, clip.fade_out_ms)
        right = TimelineClip(cut_ms, clip.end_ms - cut_ms, clip.label,
                             clip.source, clip.source_in_ms + left.duration_ms,
                             clip.source_duration_ms, clip.gain,
                             clip.fade_in_ms, clip.fade_out_ms)
        position = track.clips.index(clip)
        track.clips[position:position + 1] = [left, right]
        self.trackChanged.emit(index)
        self.changed.emit()
        return left, right

    def remove_clip(self, index, clip):
        track = self._tracks[index]
        if track.locked or clip not in track.clips:
            return
        track.clips.remove(clip)
        self.trackChanged.emit(index)
        self.changed.emit()

    def move_clip(self, index, clip, start_ms):
        track = self._tracks[index]
        if track.locked or clip not in track.clips:
            return
        start_ms = max(0.0, float(start_ms))
        if start_ms == clip.start_ms:
            return
        clip.start_ms = start_ms
        self.trackChanged.emit(index)
        self.changed.emit()

    def resize_clip(self, index, clip, start_ms, duration_ms, source_in_ms=None):
        """改片段的起点与时长（裁剪）；最短一帧，轨道锁定时不动作。

        裁剪行为按一般剪辑软件的习惯定：
          - 裁左边缘（改入点）时**画面内容要待在原处** —— 调用方会把 `source_in_ms`
            一起改掉，这里只负责夹到合法范围；
          - 有素材源的片段不能裁得比素材长：`source_in_ms + duration_ms <= source_duration_ms`；
          - `source_in_ms` 不能小于 0。
        返回 True 表示确实改了，调用方据此刷新。

        English: Change a clip's start and duration (trimming); one frame minimum, and it
        does nothing when the track is locked.

        Trimming follows how ordinary editing software behaves:
          - When trimming the left edge (changing the in point) the **picture content has to
            stay where it is** -- so the caller changes `source_in_ms` along with it, and
            this only clamps to the legal range;
          - A clip with a source cannot be trimmed longer than the asset:
            `source_in_ms + duration_ms <= source_duration_ms`;
          - `source_in_ms` cannot go below 0.
        Returns True when something really changed (the caller refreshes based on that).
        """
        track = self._tracks[index]
        if track.locked or clip not in track.clips:
            return False
        start_ms = max(0.0, float(start_ms))
        duration_ms = max(self.frame_ms(), float(duration_ms))
        source_in = clip.source_in_ms if source_in_ms is None else float(source_in_ms)
        if clip.source and clip.source_duration_ms > 0:
            source_in = max(0.0, min(source_in, clip.source_duration_ms - self.frame_ms()))
            duration_ms = min(duration_ms, clip.source_duration_ms - source_in)
        else:
            source_in = max(0.0, source_in)
        duration_ms = max(self.frame_ms(), duration_ms)
        if (start_ms == clip.start_ms and duration_ms == clip.duration_ms
                and source_in == clip.source_in_ms):
            return False
        clip.start_ms = start_ms
        clip.duration_ms = duration_ms
        clip.source_in_ms = source_in
        self.trackChanged.emit(index)
        self.changed.emit()
        return True

    def clear_clips(self, index=None):
        """清片段；锁定的轨道不动（锁定是数据层不变量）。

        English: Clear the clips; locked tracks are left alone (locking is a data-layer
        invariant).
        """
        if index is None:
            changed = False
            for track in self._tracks:
                if track.clips and not track.locked:
                    track.clips.clear()
                    changed = True
            if not changed:
                return
            self.tracksChanged.emit()
        else:
            track = self._tracks[index]
            if track.locked or not track.clips:
                return
            track.clips.clear()
            self.trackChanged.emit(index)
        self.changed.emit()
