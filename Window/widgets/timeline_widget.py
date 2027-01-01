# -*- coding: utf-8 -*-

import logging
import math

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap, QRegion
from PySide6.QtWidgets import (QHBoxLayout, QInputDialog, QLineEdit, QMenu,
                               QScrollBar, QVBoxLayout, QWidget)

from Language import text
from Window.formatting import format_timecode
from Window.widgets.asset_list import AssetList
from timeline_model import (TimelineClip, TimelineHistory, TimelineModel,
                            frame_to_ms, ms_to_frame)

log = logging.getLogger(__name__)


class TimelineWidget(QWidget):
    """时间线部件：标尺、轨道、片段、播放头与工作区。

    画法参考 Vegas / AE / AviUtl2。三者都围绕 MAD/AMV 主路径：对帧、卡点、剪切。
      · 标尺（AviUtl2 + Vegas）：上行画时间码，下行画帧号。放大到看得见一帧时补画帧格线。
      · 吸附按帧计算（AviUtl2 的帧格思路）：候选里始终包含最近的帧边界，最小片段长度为 1 帧。
      · 轨道头（Vegas）：双击改轨道名。按钮为静音、隐藏、锁定。行高可以拖动。
      · 片段（Vegas/AE）：Ctrl 点选多选，Shift 在空白处框选，Ctrl+K 在播放头切一刀，
        Ctrl+C / Ctrl+V，Delete 删除。拖动时多选片段一起移动。
      · 工作区（AE）：标尺顶部那条两端可拖的循环预览范围。
      · 键盘：←→ 逐帧（Shift 为十帧），Home/End 到首尾，T 切换时间码与帧号，+/- 缩放。

    缓存与重绘：脏标记在界面侧的实现。
    静态内容画进 `_cache` 位图。只有模型、选择、缩放、滚动与行高变化才整幅重画（`_invalidate`）。
    播放头移动只重绘它离开与进入的两条窄带（`_playhead_dirty_rect`）。

    English: Timeline widget: ruler, tracks, clips, playhead and work area.

    The drawing follows Vegas / AE / AviUtl2. All three centre on the main MAD/AMV path: frame accuracy, beat cuts, cutting.
      - Ruler (AviUtl2 + Vegas): timecode on the upper row, frame numbers on the lower row. Frame grid lines are added once you zoom in far enough to see one frame.
      - Snapping is computed in frames (AviUtl2's frame grid idea): the candidates always include the nearest frame boundary, and the minimum clip length is 1 frame.
      - Track header (Vegas): double-click to rename the track. The buttons are mute, hide and lock. The row height can be dragged.
      - Clips (Vegas/AE): Ctrl-click selects several, Shift in empty space box-selects, Ctrl+K cuts once at the playhead,
        Ctrl+C / Ctrl+V, Delete removes. Dragging moves all selected clips together.
      - Work area (AE): the loop preview range at the top of the ruler, draggable at both ends.
      - Keyboard: Left/Right steps one frame (Shift steps ten frames), Home/End jumps to the ends, T switches timecode and frame numbers, +/- zoom.

    Caching and repaint: the dirty flag implemented on the UI side.
    Static content is drawn into the `_cache` pixmap. The whole scene is repainted only when the model, the selection, the zoom, the scroll or a row height changes (`_invalidate`).
    Moving the playhead repaints only the two narrow strips it leaves and enters (`_playhead_dirty_rect`).
    """

    HEADER_WIDTH = 168
    RULER_HEIGHT = 32
    WORK_BAR_HEIGHT = 6
    WORK_HANDLE_PX = 5.0
    TRACK_HEIGHT = 34
    MIN_ROW_HEIGHT = 20
    MAX_ROW_HEIGHT = 90
    GRIP_PX = 4.0
    LEFT_PADDING = 30
    TRAIL_PADDING = 120
    BTN_W = 20
    BTN_H = 18
    MIN_PPS = 2.0
    MAX_PPS = 4000.0
    TICK_MIN_PX = 8.0
    LABEL_MIN_PX = 80.0
    FRAME_LABEL_MIN_PX = 46.0
    FRAME_GRID_MIN_PX = 6.0
    EDGE_GRAB_PX = 5.0
    MIN_CLIP_MS = 100.0
    SNAP_PX = 8.0
    ONE_CLICK_CLIP_MS = 3000.0

    playheadMoved = Signal(int)
    trackSelected = Signal(int)
    # 从素材列表（或资源管理器）拖进来的文件：路径列表、落到哪条轨道、落点毫秒
    # Files dragged in from the asset list (or the file manager): list of paths, target track, drop time in ms
    assetsDropped = Signal(list, int, float)
    # 时间线位置显示模式变了（"timecode" / "frames"）：按 T 键或设置里改都会发
    # Timeline position display mode changed ("timecode" / "frames"): emitted by the T key or by changing settings
    timeDisplayChanged = Signal(str)
    # 播放控制交给主窗口：时间线本身不负责播放（播放/暂停与 J/K/L 都在外层）
    # Playback control belongs to the main window: the timeline does not play itself (play/pause and J/K/L live outside)
    playPauseRequested = Signal()
    shuttleRequested = Signal(int)          # +1 正放 / -1 倒放 / 0 停（连按加速） / +1 play forward / -1 play backward / 0 stop (press again to speed up)

    def __init__(self, scrollbar=None, parent=None, model=None):
        super().__init__(parent)
        self._model = model if model is not None else TimelineModel(self)
        if model is None:
            self._model.ensure_track_count(3)

        self._pixels_per_second = 100.0
        self._playhead_ms = 0.0
        self._scroll = 0.0
        self._selected = -1
        self._selection = []
        self._clipboard = []
        self._drag_playhead = False
        self._drag_grab = 0.0
        self._clip_drag = None
        self._band = None
        self._band_base = []
        self._marker_drag = None
        self.history = TimelineHistory(self._model)
        self._work = None
        self._work_drag = None
        self._row_resize = None
        self._track_drag = None      # 按住轨道头拖动换序 / Hold and drag the track header to reorder tracks
        self._row_heights = {}
        self._show_frames = False
        self._snap_enabled = True          # 设置里的吸附开关（设置 → 时间线） / The snap switch from settings (Settings -> timeline)
        self._peaks_provider = None        # 波形数据源（由主窗口注入，见 set_peaks_provider） / Waveform data source (injected by the main window, see set_peaks_provider)
        self._thumb_provider = None        # 缩略图数据源（clip.source, at_ms, w, h → QPixmap） / Thumbnail data source (clip.source, at_ms, w, h -> QPixmap)
        self._thumb_cache = {}
        self._clip_style = "plain"         # plain / thumb / strip（设置里的"片段显示方式"） / plain / thumb / strip (the "clip display style" from settings)
        self._show_waveform = True
        self._peaks_cache = {}
        self._title_edit = None
        self._title_edit_index = None
        self._external_scrollbar = scrollbar is not None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)          # 素材可以从素材列表或资源管理器拖进来 / Assets can be dragged in from the asset list or the file manager

        self._cache = None
        self._cache_dirty = True
        self._cache_dpr = 1.0

        self._scrollbar = scrollbar if scrollbar is not None else QScrollBar(Qt.Horizontal)
        self._scrollbar.valueChanged.connect(self._on_scroll_changed)

        if not self._external_scrollbar:
            bar_row = QHBoxLayout()
            bar_row.setContentsMargins(0, 0, 0, 0)
            bar_row.setSpacing(0)
            bar_row.addSpacing(self.HEADER_WIDTH)
            bar_row.addWidget(self._scrollbar)

            root = QVBoxLayout(self)
            root.setContentsMargins(0, 0, 0, 0)
            root.setSpacing(0)
            root.addStretch(1)
            root.addLayout(bar_row)

        self._model.tracksChanged.connect(self._on_tracks_changed)
        self._model.trackChanged.connect(self._on_track_changed)
        self._model.durationChanged.connect(self._on_duration_changed)
        self._sync_min_height()
        self._update_scrollbar()

    @property
    def model(self):
        return self._model

    def set_model(self, model):
        if model is self._model:
            return
        self._model.tracksChanged.disconnect(self._on_tracks_changed)
        self._model.trackChanged.disconnect(self._on_track_changed)
        self._model.durationChanged.disconnect(self._on_duration_changed)
        self._model = model
        self._model.tracksChanged.connect(self._on_tracks_changed)
        self._model.trackChanged.connect(self._on_track_changed)
        self._model.durationChanged.connect(self._on_duration_changed)
        self._selected = -1
        self._selection = []
        self._row_heights = {}
        self.history = TimelineHistory(model)      # 撤销栈跟着换模型（不然会还原到旧模型上） / The undo stack follows the new model (otherwise it would restore onto the old model)
        self._on_tracks_changed()

    def _on_tracks_changed(self):
        self._sync_min_height()
        self._update_scrollbar()
        self._drop_stale_selection()
        self._invalidate()

    def _on_track_changed(self, index):
        self._drop_stale_selection()
        self._invalidate()

    def _on_duration_changed(self, ms):
        self._playhead_ms = min(self._playhead_ms, self._model.duration_ms)
        self._update_scrollbar()
        self._invalidate()

    def _drop_stale_selection(self):
        """把已经不在轨道上的片段从选择里剔除，避免留下悬空引用。

        English: Drop clips that are no longer on a track from the selection, so no dangling references are left.
        """
        kept = []
        for track_index, clip in self._selection:
            if 0 <= track_index < self._model.track_count and clip in self._model.track(track_index).clips:
                kept.append((track_index, clip))
        self._selection = kept

    # ------------------------------------------------------------ 行高与几何
    # ------------------------------------------------------------ Row heights and geometry

    def row_height(self, index):
        """某条轨道当前的行高（没拖过的用默认 TRACK_HEIGHT）。

        English: Current row height of a track (the default TRACK_HEIGHT when it has never been dragged).
        """
        return int(self._row_heights.get(index, self.TRACK_HEIGHT))

    def set_row_height(self, index, height):
        """改一条轨道的行高（Vegas 式拖动行高），并刷新最小高度与滚动条。

        English: Change one track's row height (Vegas-style row height dragging) and refresh the minimum height and the scrollbar.
        """
        height = int(max(self.MIN_ROW_HEIGHT, min(self.MAX_ROW_HEIGHT, height)))
        if self.row_height(index) == height:
            return
        self._row_heights[index] = height
        self._sync_min_height()
        self._update_scrollbar()
        self._invalidate()

    def _row_top(self, index):
        top = self.RULER_HEIGHT
        for k in range(index):
            top += self.row_height(k)
        return top

    def _rows_height(self):
        return sum(self.row_height(k) for k in range(self._model.track_count))

    def _sync_min_height(self):
        extra = 0 if self._external_scrollbar else self._scrollbar.sizeHint().height()
        self.setMinimumHeight(int(self.RULER_HEIGHT + self._rows_height() + extra))

    def _track_at(self, y):
        if y < self.RULER_HEIGHT:
            return None
        cursor = self.RULER_HEIGHT
        for index in range(self._model.track_count):
            height = self.row_height(index)
            if cursor <= y < cursor + height:
                return index
            cursor += height
        return None

    def _row_grip_at(self, y):
        """鼠标落在哪条轨道底边的拖动带上（用于拖行高）；不在带上返回 None。

        English: Which track's bottom-edge grip strip the mouse is on (used for dragging the row height); returns None when it is not on a strip.
        """
        if y < self.RULER_HEIGHT:
            return None
        cursor = self.RULER_HEIGHT
        for index in range(self._model.track_count):
            cursor += self.row_height(index)
            if abs(y - cursor) <= self.GRIP_PX:
                return index
        return None

    def _track_buttons(self, track_index):
        """轨道头右侧三个按钮：静音、隐藏、锁定。

        English: The three buttons on the right of the track header: mute, hide, lock.
        """
        row_h = self.row_height(track_index)
        top = self._row_top(track_index)
        btn_top = top + (row_h - self.BTN_H) / 2.0
        lock_rect = QRectF(self.HEADER_WIDTH - 4 - self.BTN_W, btn_top, self.BTN_W, self.BTN_H)
        hide_rect = QRectF(lock_rect.x() - 2 - self.BTN_W, btn_top, self.BTN_W, self.BTN_H)
        mute_rect = QRectF(hide_rect.x() - 2 - self.BTN_W, btn_top, self.BTN_W, self.BTN_H)
        return mute_rect, hide_rect, lock_rect

    def _title_rect(self, track_index):
        return QRectF(6.0, self._row_top(track_index), self.HEADER_WIDTH - 6 - 3 * (self.BTN_W + 2.0),
                      self.row_height(track_index))

    # ------------------------------------------------------------ 帧与换算
    # ------------------------------------------------------------ Frames and conversion

    def _frame_ms(self):
        """一帧的毫秒数（走 model，帧率无效时有兜底）。

        English: How many milliseconds a frame is (goes through the model; it falls back when the frame rate is invalid).
        """
        return self._model.frame_ms()

    def _px_per_frame(self):
        fps = self._model.fps if self._model.fps > 0 else 30.0
        return self._pixels_per_second / fps

    def _frames_visible(self):
        """当前缩放是否足以画出帧格。

        English: Whether the current zoom is enough to draw the frame grid.
        """
        return self._px_per_frame() >= self.FRAME_GRID_MIN_PX

    def _snap_to_frame(self, ms):
        """就近吸附到帧边界（MAD 的最小时间单位是帧）。

        English: Snap to the nearest frame boundary (the smallest time unit in MAD is a frame).
        """
        frame_ms = self._frame_ms()
        if frame_ms <= 0:
            return ms
        return max(0.0, round(ms / frame_ms) * frame_ms)

    def _x_for_ms(self, ms):
        return (self.HEADER_WIDTH + self.LEFT_PADDING
                + ms / 1000.0 * self._pixels_per_second - self._scroll)

    def _ms_at_x(self, x):
        return ((x - self.HEADER_WIDTH - self.LEFT_PADDING + self._scroll)
                / self._pixels_per_second * 1000.0)

    # ------------------------------------------------------------ 公开接口
    # ------------------------------------------------------------ Public API

    def set_track_count(self, count):
        self._model.ensure_track_count(count)

    def insert_track(self, index):
        """在 `index` 处插一条轨道（进撤销栈）；返回新轨道号。

        English: Insert a track at `index` (goes into the undo stack); returns the new track index.
        """
        self.history.begin("Insert track")
        new_index = self._model.insert_track(index)
        self.history.commit("Insert track")
        self._reset_track_geometry(new_index)
        self._invalidate()
        log.info("Insert track: track %d", new_index + 1)
        return new_index

    def remove_track(self, index):
        """删掉一条轨道（连同片段，进撤销栈）；只剩一条时拒绝，返回 False。

        English: Remove a track (along with its clips, goes into the undo stack); refuses when only one is left and returns False.
        """
        if self._model.track_count <= 1:
            return False
        self.history.begin("Remove track")
        removed = self._model.remove_track(index)
        self.history.commit("Remove track")
        if not removed:
            self.history.undo()
            return False
        self._reset_track_geometry(min(index, self._model.track_count - 1))
        self._invalidate()
        log.info("Remove track: track %d", index + 1)
        return True

    def move_track(self, index, delta):
        """把轨道上/下挪 `delta` 格（进撤销栈）；返回挪完后的轨道号。

        English: Move the track up/down by `delta` positions (goes into the undo stack); returns the track index after the move.
        """
        self.history.begin("Move track")
        target = self._model.move_track(index, delta)
        self.history.commit("Move track")
        if target == index:
            self.history.undo()
            return index
        self._reset_track_geometry(target)
        self._invalidate()
        log.info("Move track: track %d -> track %d", index + 1, target + 1)
        return target

    def _reset_track_geometry(self, select_index):
        """轨道增删或换序之后：选中改为指定轨道，并清掉按序号记的行高与选区（按序号记的数据都已过期）。

        English: After tracks are added, removed or reordered: point the selection at the given track and clear the per-index row heights and selection (everything keyed by index is stale).
        """
        self._selection = []
        self._row_heights = {}
        self._selected = max(0, min(int(select_index), self._model.track_count - 1))
        self.trackSelected.emit(self._selected)

    def add_track(self, title=None):
        return self._model.add_track(title)

    @property
    def track_count(self):
        return self._model.track_count

    @property
    def fps(self):
        return self._model.fps

    @property
    def pixels_per_second(self):
        return self._pixels_per_second

    def set_fps(self, fps):
        self._model.set_fps(fps)

    def set_duration(self, ms):
        self._model.set_duration(ms)

    def set_pixels_per_second(self, pps):
        new = max(self.MIN_PPS, min(self.MAX_PPS, float(pps)))
        if new == self._pixels_per_second:
            return
        self._pixels_per_second = new
        self._update_scrollbar()
        self._check_scroll()
        self._invalidate()

    def zoom_in(self):
        self.set_pixels_per_second(self._pixels_per_second * 1.5)

    def zoom_out(self):
        self.set_pixels_per_second(self._pixels_per_second / 1.5)

    def set_playhead(self, ms):
        ms = max(0.0, min(float(ms), self._model.duration_ms))
        if ms == self._playhead_ms:
            return
        old_x = self._playhead_x()
        self._playhead_ms = ms
        if self._cache is None or self._cache_dirty:
            self.update()
            return
        new_x = self._playhead_x()
        region = QRegion(self._playhead_dirty_rect(old_x))
        region = region.united(QRegion(self._playhead_dirty_rect(new_x)))
        self.update(region)

    def playhead_ms(self):
        return self._playhead_ms

    def playhead_frame(self):
        """播放头当前的帧号（换算走 timeline_model.ms_to_frame）。

        English: The playhead's current frame number (the conversion goes through timeline_model.ms_to_frame).
        """
        return ms_to_frame(self._playhead_ms, self._model.fps)

    def add_clip(self, track_index, start_ms, duration_ms, label=None, source="",
                 source_in_ms=0.0, source_duration_ms=0.0,
                 gain=1.0, fade_in_ms=0.0, fade_out_ms=0.0):
        """加一个片段并返回它（越界或轨道锁定时返回 None）。自动进撤销栈。

        English: Add a clip and return it (returns None when out of range or the track is locked). It goes into the undo stack automatically.
        """
        if 0 <= track_index < self._model.track_count:
            self.history.begin("Add clip")
            clip = self._model.add_clip(track_index, start_ms, duration_ms,
                                        label or "", source, source_in_ms,
                                        source_duration_ms, gain,
                                        fade_in_ms, fade_out_ms)
            self.history.commit("Add clip")
            self._invalidate()
            log.info("Add clip: track %d, from %.0f ms, length %.0f ms, %s",
                     track_index + 1, start_ms, duration_ms, label or source or "?")
            return clip
        return None

    def clear_clips(self, track_index=None):
        """清掉片段，自动进撤销栈。

        English: Clear the clips; it goes into the undo stack automatically.
        """
        self.history.begin("Clear clips")
        if track_index is None:
            self._model.clear_clips(None)
        elif 0 <= track_index < self._model.track_count:
            self._model.clear_clips(track_index)
        self.history.commit("Clear clips")

    def set_track_title(self, track_index, title):
        if 0 <= track_index < self._model.track_count:
            self._model.set_track_title(track_index, title)

    def set_track_muted(self, track_index, muted):
        if 0 <= track_index < self._model.track_count:
            self._model.set_track_muted(track_index, muted)

    def set_track_hidden(self, track_index, hidden):
        if 0 <= track_index < self._model.track_count:
            self._model.set_track_hidden(track_index, hidden)

    def set_track_locked(self, track_index, locked):
        if 0 <= track_index < self._model.track_count:
            self._model.set_track_locked(track_index, locked)

    def selected_track(self):
        """当前选中的轨道号；未选中或越界时返回 0。

        English: Index of the currently selected track; returns 0 when nothing is selected or the index is out of range.
        """
        if 0 <= self._selected < self._model.track_count:
            return self._selected
        return 0

    def selected_clips(self):
        """当前选中的片段，每项为（轨道号，片段）二元组。

        English: The currently selected clips, each item a (track index, clip) pair.
        """
        return tuple(self._selection)

    def clear_selection(self):
        if self._selection:
            self._selection = []
            self._invalidate()

    # ------------------------------------------------------------ 吸附开关
    # ------------------------------------------------------------ Snap switch

    def snap_enabled(self):
        """吸附是否开启。关闭后拖动只按帧对齐，不再吸附播放头、片段边缘、标记点与时间刻度。

        English: Whether snapping is on. Once it is off, dragging only aligns to frames and no longer snaps to the playhead, clip edges, markers or time ticks.
        """
        return self._snap_enabled

    def set_snap_enabled(self, enabled):
        """设置里的吸附开关；不影响"最小 1 帧"这种时长下限（那是数据层不变量）。

        English: The snap switch from settings; it does not affect duration floors like "minimum 1 frame" (that is a data-layer invariant).
        """
        self._snap_enabled = bool(enabled)

    # ------------------------------------------------------------ 时间显示
    # ------------------------------------------------------------ Time display

    def time_display(self):
        return "frames" if self._show_frames else "timecode"

    def set_time_display(self, mode):
        """切换时间码与帧号显示（T 键），同时发一次 playheadMoved 让标签刷新。

        English: Switch between timecode and frame number display (T key), and emit playheadMoved once so the labels refresh.
        """
        if mode not in ("timecode", "frames"):
            return
        show_frames = (mode == "frames")
        if self._show_frames == show_frames:
            return
        self._show_frames = show_frames
        self.playheadMoved.emit(self.playhead_frame())
        self.timeDisplayChanged.emit(mode)      # 让设置文件记住（按 T 键也算改了设置） / Let the settings file remember it (pressing T counts as changing a setting too)

    def toggle_time_display(self):
        self.set_time_display("timecode" if self._show_frames else "frames")

    def format_position(self, ms, total_ms=None):
        """按当前显示模式把位置写成时间码或帧号，模板取自 .lang。

        English: Write a position as a timecode or a frame number according to the current display mode; the template comes from the .lang file.
        """
        if total_ms is None:
            total_ms = self._model.duration_ms
        fps = self._model.fps
        if self._show_frames:
            return text("ui", "frames_text", current=ms_to_frame(ms, fps),
                        total=ms_to_frame(total_ms, fps))
        return text("ui", "time_text", current=format_timecode(ms),
                    total=format_timecode(total_ms))

    # ------------------------------------------------------------ 工作区
    # ------------------------------------------------------------ Work area

    def work_area(self):
        return self._work

    def set_work_area(self, start_ms, end_ms):
        """设工作区（AE 的 work area / Vegas 的循环区）；区间无效时清掉。

        English: Set the work area (AE's work area / Vegas' loop region); clears it when the range is invalid.
        """
        start_ms = max(0.0, float(start_ms))
        end_ms = min(float(self._model.duration_ms), float(end_ms))
        self._work = (start_ms, end_ms) if end_ms > start_ms else None
        self._invalidate()

    def clear_work_area(self):
        if self._work is not None:
            self._work = None
            self._invalidate()

    def _work_hit(self, x, y):
        """标尺顶端的 6 像素工作区条：命中两端手柄、条身，或没命中。

        English: The 6 pixel work area bar at the top of the ruler: hits one of the two end handles, the bar body, or nothing.
        """
        if self._work is None or y > self.WORK_BAR_HEIGHT:
            return None
        start_x = self._x_for_ms(self._work[0])
        end_x = self._x_for_ms(self._work[1])
        if abs(x - start_x) <= self.WORK_HANDLE_PX:
            return "start"
        if abs(x - end_x) <= self.WORK_HANDLE_PX:
            return "end"
        if start_x < x < end_x:
            return "move"
        return None

    def _drag_work_area(self, x):
        info = self._work_drag
        if info is None:
            return
        start_ms, end_ms = self._work if self._work else (0.0, self._model.duration_ms)
        ms = self._snap_time(self._ms_at_x(x), None, None)
        frame_ms = self._frame_ms()
        if info["mode"] == "start":
            self.set_work_area(min(ms, end_ms - frame_ms), end_ms)
        elif info["mode"] == "end":
            self.set_work_area(start_ms, max(ms, start_ms + frame_ms))
        else:
            delta = ms - info["grab_ms"]
            length = end_ms - start_ms
            new_start = max(0.0, min(start_ms + delta, self._model.duration_ms - length))
            self._work = (new_start, new_start + length)
            info["grab_ms"] = ms
            self._invalidate()

    # ------------------------------------------------------------ 片段操作
    # ------------------------------------------------------------ Clip operations

    def _is_selected(self, track_index, clip):
        for item_track, item_clip in self._selection:
            if item_track == track_index and item_clip is clip:
                return True
        return False

    def _select(self, track_index, clip, toggle=False):
        """选中片段；`toggle=True` 为 Ctrl 点选的增减模式（与 Vegas/AE 一致）。

        English: Select a clip; `toggle=True` is the Ctrl-click add/remove mode (the same as Vegas/AE).
        """
        if toggle and self._is_selected(track_index, clip):
            self._selection = [(t, c) for t, c in self._selection
                               if not (t == track_index and c is clip)]
        elif toggle:
            self._selection.append((track_index, clip))
        else:
            self._selection = [(track_index, clip)]
        self._invalidate()

    def delete_selection(self):
        """删掉选中的片段，返回删除的个数（Edit > Delete 与 Delete 键共用）。

        English: Delete the selected clips; returns how many were removed (shared by Edit > Delete and the Delete key).
        """
        self.history.begin("Delete clip")
        removed = 0
        for track_index, clip in list(self._selection):
            if track_index >= self._model.track_count:
                continue
            if self._model.track(track_index).locked:
                continue
            self._model.remove_clip(track_index, clip)
            removed += 1
        self._selection = []
        self.history.commit("Delete clip")
        if removed:
            self._invalidate()
        return removed

    def remove_selected_clip(self):
        """删掉选中的片段（旧方法名保留）。

        English: Delete the selected clips (the old method name is kept).
        """
        return self.delete_selection()

    def copy_selection(self):
        """把选中的片段复制进内部剪贴板（Ctrl+C），返回复制的个数。

        English: Copy the selected clips into the internal clipboard (Ctrl+C); returns how many were copied.
        """
        self._clipboard = [
            (track_index, TimelineClip(clip.start_ms, clip.duration_ms, clip.label,
                                       clip.source, clip.source_in_ms,
                                       clip.source_duration_ms))
            for track_index, clip in self._selection]
        return len(self._clipboard)

    def paste_at_playhead(self):
        """把剪贴板里的片段粘贴到播放头处，保留彼此的相对位置与轨道（Ctrl+V）。

        English: Paste the clips from the clipboard at the playhead, keeping their relative positions and tracks (Ctrl+V).
        """
        if not self._clipboard:
            return 0
        self.history.begin("Paste clip")
        first_ms = min(clip.start_ms for _, clip in self._clipboard)
        pasted = []
        for track_index, clip in self._clipboard:
            if track_index >= self._model.track_count:
                continue
            start_ms = self._snap_to_frame(
                max(0.0, self._playhead_ms + (clip.start_ms - first_ms)))
            end_ms = start_ms + clip.duration_ms
            if end_ms > self._model.duration_ms:
                self._model.set_duration(end_ms)
            new_clip = self._model.add_clip(
                track_index, start_ms, clip.duration_ms, clip.label, clip.source,
                clip.source_in_ms, clip.source_duration_ms)
            if new_clip is not None:
                pasted.append((track_index, new_clip))
        if pasted:
            self._selection = pasted
            self._invalidate()
        self.history.commit("Paste clip")
        return len(pasted)

    def cut_selection(self):
        """剪切（Ctrl+X 或右键菜单的剪切）：写入剪贴板并删掉原片段，整件事只算一步撤销。

        English: Cut (Ctrl+X or Cut in the context menu): puts the clips in the clipboard and deletes the originals; the whole operation counts as one undo step.
        """
        if not self._selection:
            return 0
        self.copy_selection()
        self.history.begin("Cut clip")
        removed = 0
        for track_index, clip in list(self._selection):
            if track_index >= self._model.track_count:
                continue
            if self._model.track(track_index).locked:
                continue
            self._model.remove_clip(track_index, clip)
            removed += 1
        self._selection = []
        self.history.commit("Cut clip")
        if removed:
            self._invalidate()
        return removed

    def split_at_playhead(self):
        """在播放头处切一刀，返回切出的段数（与 Vegas/AE 的 Ctrl+K 一致）。

        先切选中的、且播放头落在其中的片段。没有选中时，退回到当前轨道上播放头所在的片段。

        English: Cut once at the playhead; returns how many pieces were cut out (the same as Ctrl+K in Vegas/AE).

        Clips that are selected and that the playhead falls inside are cut first. When nothing is selected,
        it falls back to the clip on the current track that the playhead is in.
        """
        self.history.begin("Split at playhead")
        targets = [(t, c) for t, c in self._selection
                   if c.start_ms < self._playhead_ms < c.end_ms]
        if not targets:
            track_index = self.selected_track()
            clip = self._model.clip_at(track_index, self._playhead_ms)
            targets = [(track_index, clip)] if clip is not None else []
        cut = 0
        new_selection = []
        for track_index, clip in targets:
            if track_index >= self._model.track_count:
                continue
            result = self._model.split_clip(track_index, clip, self._playhead_ms)
            if result is None:
                continue
            cut += 1
            new_selection.append((track_index, result[0]))
            new_selection.append((track_index, result[1]))
        if cut:
            self._selection = new_selection
            self._invalidate()
        self.history.commit("Split at playhead")
        return cut

    # ------------------------------------------------------------ 标记点 / 撤销重做
    # ------------------------------------------------------------ Markers / undo and redo

    def _marker_at(self, x, y):
        """标尺上命中哪个标记点（容差 6 像素，只在标尺行内判定）。

        English: Which marker is hit on the ruler (6 pixel tolerance, only inside that ruler row).
        """
        if y < self.WORK_BAR_HEIGHT or y > self.RULER_HEIGHT + 2.0:
            return None
        for marker in self._model.markers():
            if abs(self._x_for_ms(marker.at_ms) - x) <= 6.0:
                return marker
        return None

    def add_marker_here(self):
        """在播放头处加一个标记点（M 键）并返回它；轨道锁定时也能加。

        English: Add a marker at the playhead (M key) and return it; it can be added even when the track is locked.
        """
        at_ms = self._snap_to_frame(self._playhead_ms)
        self.history.begin("Add marker")
        marker = self._model.add_marker(at_ms)
        self.history.commit("Add marker")
        self._invalidate()
        log.info("Add marker: %.0f ms", at_ms)
        return marker

    def remove_marker(self, marker):
        """删掉指定标记点（右键菜单 / 双击标记点共用），算一步撤销。

        English: Remove the given marker (shared by the context menu and double-clicking a marker), counts as one undo step.
        """
        if marker is None:
            return False
        log.info("Remove marker: %.0f ms", marker.at_ms)
        self.history.begin("Remove marker")
        removed = self._model.remove_marker(marker)
        self.history.commit("Remove marker")
        if removed:
            self._invalidate()
        return removed

    def remove_nearest_marker(self):
        """删掉离播放头最近的标记点（右键菜单用）；一个都没有返回 False。

        English: Remove the marker nearest to the playhead (used by the context menu); returns False when there is none.
        """
        nearest = self.nearest_marker()
        return self.remove_marker(nearest) if nearest is not None else False

    def nearest_marker(self):
        """离播放头最近的标记点；没有标记点时返回 None（右键菜单据此决定禁用状态）。

        English: The marker nearest to the playhead; returns None when there are no markers (the context menu uses this to decide what to disable).
        """
        best = None
        for marker in self._model.markers():
            if best is None or abs(marker.at_ms - self._playhead_ms) < abs(
                    best.at_ms - self._playhead_ms):
                best = marker
        return best

    def rename_marker(self, marker, label):
        """给标记点改名（进历史，可撤销）；`label` 为空表示清除名字。

        English: Rename a marker (goes into the history, undoable); an empty `label` clears the name.
        """
        if marker is None:
            return False
        self.history.begin("Rename marker")
        changed = self._model.set_marker_label(marker, label)
        self.history.commit("Rename marker")
        if changed:
            self._invalidate()
        return changed

    def _prompt_marker_label(self, marker):
        """右键/F2 里真正弹输入框的那一步（测试直接调 `rename_marker`，不走这里）。

        English: The step that actually pops up the input box for right-click/F2 (tests call `rename_marker` directly and never go through here).
        """
        label, accepted = QInputDialog.getText(
            self, text("dialog", "marker_rename_title"),
            text("dialog", "marker_rename_prompt"), text=marker.label)
        if accepted:
            return self.rename_marker(marker, label)
        return False

    def set_work_edge(self, edge):
        """把工作区的指定一端移动到播放头（右键菜单）；`edge` 为 "start" 或 "end"。

        English: Move one end of the work area to the playhead (used by the context menu); `edge` is "start" or "end".
        """
        frame_ms = max(1.0, self._frame_ms())
        ms = self._snap_to_frame(self._playhead_ms)
        start_ms, end_ms = self._work if self._work else (0.0, self._model.duration_ms)
        if edge == "start":
            start_ms = max(0.0, min(ms, end_ms - frame_ms))
        else:
            end_ms = min(self._model.duration_ms, max(ms, start_ms + frame_ms))
        self.set_work_area(start_ms, end_ms)
        return self._work

    def undo(self):
        """撤回一步（Ctrl+Z）；返回这一步的名字。

        English: Undo one step (Ctrl+Z); returns the name of that step.
        """
        name = self.history.undo()
        log.info("Undo: %s", name or "nothing to undo")
        if name is not None:
            self._drop_stale_selection()
            self._invalidate()
        return name

    def redo(self):
        """重做一步（Ctrl+Y / Ctrl+Shift+Z）；返回这一步的名字。

        English: Redo one step (Ctrl+Y / Ctrl+Shift+Z); returns the name of that step.
        """
        name = self.history.redo()
        log.info("Redo: %s", name or "nothing to redo")
        if name is not None:
            self._drop_stale_selection()
            self._invalidate()
        return name

    # ------------------------------------------------------------ 滚动与命中
    # ------------------------------------------------------------ Scrolling and hit testing

    def _content_height(self):
        if self._external_scrollbar:
            return float(max(0, self.height()))
        sb = self._scrollbar.height() if self._scrollbar.isVisible() else 0
        return float(max(0, self.height() - sb))

    def _total_width(self):
        return (self.HEADER_WIDTH + self.LEFT_PADDING
                + self._model.duration_ms / 1000.0 * self._pixels_per_second
                + self.TRAIL_PADDING)

    def _view_width(self):
        return max(0.0, float(self.width()) - self.HEADER_WIDTH)

    def _update_scrollbar(self):
        total = self._total_width()
        view = self._view_width()
        self._scrollbar.blockSignals(True)
        self._scrollbar.setRange(0, max(0, int(total - view)))
        self._scrollbar.setPageStep(max(1, int(view)))
        self._scrollbar.blockSignals(False)

    def _check_scroll(self):
        maximum = self._scrollbar.maximum()
        if self._scroll > maximum:
            self._scroll = float(maximum)
            return True
        return False

    def _on_scroll_changed(self, value):
        self._scroll = float(value)
        self._invalidate()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_scrollbar()
        self._check_scroll()
        self._invalidate()

    def _playhead_x(self):
        return self._x_for_ms(self._playhead_ms)

    def _set_playhead_x(self, x):
        self.set_playhead(self._ms_at_x(x))

    @staticmethod
    def _event_pos(event):
        if hasattr(event, "position"):
            return event.position()
        return event.pos()

    def _clip_at(self, x, y):
        """时间点与高度命中哪个片段；只有锁定的轨道不参与命中。

        隐藏（H）只是不输出画面：在时间线上照样能选、能拖、能剪（与 Vegas 一致）。
        锁定（L）才是防误改：点不中，也拖不动。

        English: Which clip is hit by this time point and height; only locked tracks are skipped by hit testing.

        Hidden (H) only means that no picture is output: the clips can still be selected, dragged and cut on the timeline (the same as Vegas).
        Locked (L) is what protects against accidental edits: it cannot be clicked or dragged.
        """
        track_index = self._track_at(y)
        if track_index is None:
            return None
        track = self._model.track(track_index)
        if track.locked:
            return None
        for clip in track.clips:
            cx = self._x_for_ms(clip.start_ms)
            cw = clip.duration_ms / 1000.0 * self._pixels_per_second
            if cx <= x <= cx + cw:
                return track_index, clip
        return None

    def _clip_edge_zone(self, x, clip):
        cx = self._x_for_ms(clip.start_ms)
        cw = clip.duration_ms / 1000.0 * self._pixels_per_second
        if cw < self.EDGE_GRAB_PX * 3.0:
            return None
        if abs(x - cx) <= self.EDGE_GRAB_PX:
            return "left"
        if abs(x - (cx + cw)) <= self.EDGE_GRAB_PX:
            return "right"
        return None

    def _snap_time(self, ms, track_index, exclude_clip):
        """吸附：帧边界、时间刻度、播放头、工作区两端、本轨其它片段的边缘、0 与总时长。

        设置里关闭吸附开关时，只保留按帧对齐（由调用方的 `_snap_to_frame` 负责），
        不再吸附播放头、片段边缘、标记点与刻度。

        English: Snapping: frame boundaries, time ticks, the playhead, both ends of the work area, the edges of other clips on this track, 0 and the duration.

        When the snap switch in settings is off, only frame alignment is kept (the caller's `_snap_to_frame` handles that),
        and it no longer snaps to the playhead, clip edges, markers or ticks.
        """
        if not self._snap_enabled:
            return max(0.0, float(ms))
        threshold_ms = self.SNAP_PX / self._pixels_per_second * 1000.0
        candidates = [0.0, self._playhead_ms, self._model.duration_ms]
        if self._work is not None:
            candidates.extend(self._work)
        for marker in self._model.markers():        # 标记点也要能吸附 / Markers have to be snappable too
            candidates.append(marker.at_ms)
        minor, major = self._tick_steps(self._pixels_per_second)
        grid = minor * 1000.0
        candidates.append(round(ms / grid) * grid)
        frame_ms = self._frame_ms()
        if frame_ms > 0:
            candidates.append(round(ms / frame_ms) * frame_ms)
        if track_index is not None and 0 <= track_index < self._model.track_count:
            for clip in self._model.track(track_index).clips:
                if clip is exclude_clip:
                    continue
                candidates.append(clip.start_ms)
                candidates.append(clip.end_ms)
        best = ms
        best_dist = threshold_ms
        for candidate in candidates:
            dist = abs(candidate - ms)
            if dist < best_dist:
                best = candidate
                best_dist = dist
        return max(0.0, best)

    # ------------------------------------------------------------ 鼠标
    # ------------------------------------------------------------ Mouse

    def _press_header(self, x, y):
        """轨道头：拖动行高、三个按钮、选择轨道。

        English: Track header: dragging the row height, the three buttons, selecting the track.
        """
        grip = self._row_grip_at(y)
        if grip is not None:
            self._row_resize = {"index": grip, "y0": y, "h0": self.row_height(grip)}
            return
        track = self._track_at(y)
        if track is None:
            return
        mute_rect, hide_rect, lock_rect = self._track_buttons(track)
        data = self._model.track(track)
        point = QPointF(x, y)
        if lock_rect.contains(point):
            self.history.begin("Toggle track lock")
            self._model.set_track_locked(track, not data.locked)
            self.history.commit("Toggle track lock")
            return
        if hide_rect.contains(point):
            self.history.begin("Toggle track visibility")
            self._model.set_track_hidden(track, not data.hidden)
            self.history.commit("Toggle track visibility")
            return
        if mute_rect.contains(point):
            self.history.begin("Toggle track mute")
            self._model.set_track_muted(track, not data.muted)
            self.history.commit("Toggle track mute")
            return
        if track != self._selected:
            self._selected = track
            self.trackSelected.emit(track)
            self._invalidate()
        # 按住轨道名拖动即换轨道顺序（与 Vegas 拖轨道头一致）；真正换序在松开时执行
        # Holding and dragging the track name reorders the tracks (the same as dragging the track header in Vegas); the real reorder happens on release
        self._track_drag = {"index": track, "y0": y, "target": track, "moved": False}

    def _track_drag_target(self, y):
        """按住轨道头拖到 y 时落在第几条轨道的位置上（越界时为最后一条之后）。

        English: Which track position the header drag lands on at height y (past the end means after the last track).
        """
        if y < self.RULER_HEIGHT:
            return 0
        cursor = self.RULER_HEIGHT
        for index in range(self._model.track_count):
            height = self.row_height(index)
            if y < cursor + height / 2.0:
                return index
            cursor += height
        return self._model.track_count - 1

    def mousePressEvent(self, event):
        if event.button() != Qt.LeftButton:
            super().mousePressEvent(event)
            return
        pos = self._event_pos(event)
        x, y = pos.x(), pos.y()
        mods = event.modifiers()

        if x < self.HEADER_WIDTH:
            self._press_header(x, y)
            return

        work_hit = self._work_hit(x, y)
        if work_hit is not None:
            self._work_drag = {"mode": work_hit, "grab_ms": self._ms_at_x(x)}
            return

        marker = self._marker_at(x, y)
        if marker is not None:
            self.history.begin("Move marker")
            self._marker_drag = marker
            return

        if (mods & Qt.ShiftModifier) and y >= self.RULER_HEIGHT:
            self._band = {"x0": x, "y0": y, "x1": x, "y1": y}
            self._band_base = list(self._selection)
            self._invalidate()
            return

        hit = self._clip_at(x, y)
        if hit is not None:
            track_index, clip = hit
            self.setFocus()
            if mods & Qt.ControlModifier:
                self._select(track_index, clip, toggle=True)
            elif not self._is_selected(track_index, clip):
                self._select(track_index, clip)
            edge = self._clip_edge_zone(x, clip)
            self.history.begin("改片段长度" if edge else "移动片段")
            if edge is not None:
                self._clip_drag = {"mode": "resize-" + edge, "track": track_index,
                                   "clip": clip, "start0": clip.start_ms,
                                   "dur0": clip.duration_ms,
                                   "source_in0": clip.source_in_ms}
            else:
                self._clip_drag = {
                    "mode": "move", "track": track_index, "clip": clip,
                    "start0": clip.start_ms,
                    "grab_ms": self._ms_at_x(x) - clip.start_ms,
                    "origins": [(t, c, c.start_ms) for t, c in self._selection]}
            self._invalidate()
            return

        track = self._track_at(y)
        if track is not None and track != self._selected:
            self._selected = track
            self.trackSelected.emit(track)
        if not (mods & Qt.ControlModifier):
            self.clear_selection()
        if y < self._content_height():
            self._set_playhead_x(x)
            self.playheadMoved.emit(self.playhead_frame())
            self._drag_playhead = True
            self._drag_grab = x - self._playhead_x()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        pos = self._event_pos(event)
        x, y = pos.x(), pos.y()
        buttons = event.buttons()
        if self._track_drag is not None and (buttons & Qt.LeftButton):
            drag = self._track_drag
            if not drag["moved"] and abs(y - drag["y0"]) < 6.0:
                return                      # 还没挪够 6 像素：先不当作拖轨道，免得误触 / Not yet 6 pixels: do not treat it as a track drag yet, to avoid accidental drags
            drag["moved"] = True
            drag["target"] = self._track_drag_target(y)
            self._invalidate()              # 画出插入位置指示线 / Draw the insertion indicator line
            return
        if self._row_resize is not None and (buttons & Qt.LeftButton):
            info = self._row_resize
            self.set_row_height(info["index"], info["h0"] + (y - info["y0"]))
            return
        if self._work_drag is not None and (buttons & Qt.LeftButton):
            self._drag_work_area(x)
            return
        if self._marker_drag is not None and (buttons & Qt.LeftButton):
            ms = self._snap_time(max(0.0, self._ms_at_x(x)), None, None)
            self._model.move_marker(self._marker_drag, self._snap_to_frame(ms))
            return
        if self._band is not None and (buttons & Qt.LeftButton):
            self._band["x1"] = x
            self._band["y1"] = y
            self._update_band_selection()
            self._invalidate()
            return
        if self._drag_playhead and (buttons & Qt.LeftButton):
            self._set_playhead_x(x - self._drag_grab)
            self.playheadMoved.emit(self.playhead_frame())
            return
        if self._clip_drag is not None and (buttons & Qt.LeftButton):
            self._drag_clip(x)
            return
        if buttons == Qt.NoButton:
            self._update_hover_cursor(event)
        super().mouseMoveEvent(event)

    @staticmethod
    def _dropped_paths(mime):
        """从拖入的 mime 数据中取出素材路径：素材列表的自定义格式，或资源管理器的文件 URL。

        English: Pull the asset paths out of the dropped mime data: the asset list's custom format, or file URLs from the file manager.
        """
        if mime is None:
            return []
        if mime.hasFormat(AssetList.MIME):
            raw = bytes(mime.data(AssetList.MIME)).decode("utf-8", errors="replace")
            return [line for line in raw.split("\n") if line]
        if mime.hasUrls():
            return [url.toLocalFile() for url in mime.urls() if url.isLocalFile()]
        return []

    def dragEnterEvent(self, event):
        if self._dropped_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if self._dropped_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event):
        """素材拖进来的落点：发出信号，由主窗口探测时长并创建片段。

        English: Where dropped assets land: emits the signal, and the main window probes the duration and creates the clips.
        """
        paths = self._dropped_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        pos = self._event_pos(event)
        track = self._track_at(pos.y())
        if track is None:
            track = self.selected_track()
        at_ms = self._snap_to_frame(
            max(0.0, self._snap_time(max(0.0, self._ms_at_x(pos.x())), track, None)))
        self.assetsDropped.emit(paths, track, at_ms)
        event.acceptProposedAction()

    def _update_band_selection(self):
        """框选：把落在框内的片段并入选择（锁定与隐藏的轨道不参与）。

        English: Box select: merge the clips inside the box into the selection (locked and hidden tracks are skipped).
        """
        band = self._band
        if band is None:
            return
        x0, x1 = sorted((band["x0"], band["x1"]))
        y0, y1 = sorted((band["y0"], band["y1"]))
        selection = list(self._band_base)
        for track_index in range(self._model.track_count):
            track = self._model.track(track_index)
            if track.hidden or track.locked:
                continue
            top = self._row_top(track_index)
            bottom = top + self.row_height(track_index)
            if bottom < y0 or top > y1:
                continue
            for clip in track.clips:
                cx = self._x_for_ms(clip.start_ms)
                cw = clip.duration_ms / 1000.0 * self._pixels_per_second
                if cx > x1 or cx + cw < x0:
                    continue
                if not self._is_selected(track_index, clip) and not any(
                        t == track_index and c is clip for t, c in selection):
                    selection.append((track_index, clip))
        self._selection = selection

    def _drag_clip(self, x):
        """拖片段：移动（多选一起动）或改左、右边缘；结果都吸附到帧上。

        English: Drag a clip: move it (all selected clips move together) or change the left/right edge; the result always snaps to frames.
        """
        drag = self._clip_drag
        clip = drag["clip"]
        track_index = drag["track"]
        ms = self._ms_at_x(x)
        frame_ms = self._frame_ms()
        if drag["mode"] == "move":
            grabbed_start = self._snap_time(ms - drag["grab_ms"], track_index, clip)
            delta = grabbed_start - drag["start0"]
            for item_track, item_clip, origin in drag["origins"]:
                if item_track >= self._model.track_count:
                    continue
                if self._model.track(item_track).locked:
                    continue
                target = origin + delta
                target = max(0.0, min(target, self._model.duration_ms - item_clip.duration_ms))
                self._model.move_clip(item_track, item_clip, self._snap_to_frame(target))
        elif drag["mode"] == "resize-left":
            # 裁入点（多数剪辑软件的做法）：尾部不动，画面内容也不动。
            # 起点移动多少，素材入点就跟着改多少，最多裁到素材开头（source_in 不能小于 0）。
            # Trim the in point (what most editing software does): the tail does not move, and neither does the picture content.
            # However far the start moves, the asset in point changes by the same amount; it can be trimmed at most to the start of the asset (source_in cannot be < 0).
            limit = drag["start0"] + drag["dur0"] - frame_ms
            new_start = self._snap_time(min(ms, limit), track_index, clip)
            new_start = max(0.0, min(new_start, limit))
            delta = drag["start0"] - new_start          # 正数 = 往左拖（加长头部） / Positive = dragging to the left (lengthening the head)
            if clip.source and clip.source_duration_ms > 0:
                delta = min(delta, drag["source_in0"])  # 不能裁到素材开头之前 / Cannot trim past the start of the asset
            new_start = drag["start0"] - delta
            self._model.resize_clip(track_index, clip, new_start,
                                    drag["dur0"] + delta,
                                    drag["source_in0"] - delta)
        elif drag["mode"] == "resize-right":
            # 裁出点：入点不动；最多到素材末尾
            # Trim the out point: the in point does not move; at most to the end of the asset
            end = self._snap_time(max(ms, drag["start0"] + frame_ms), track_index, clip)
            end = min(end, self._model.duration_ms)
            if clip.source and clip.source_duration_ms > 0:
                end = min(end, drag["start0"] + (clip.source_duration_ms - drag["source_in0"]))
            self._model.resize_clip(track_index, clip, drag["start0"],
                                    end - drag["start0"], drag["source_in0"])

    def _update_hover_cursor(self, event):
        pos = self._event_pos(event)
        x, y = pos.x(), pos.y()
        if x < self.HEADER_WIDTH:
            if self._row_grip_at(y) is not None:
                self.setCursor(Qt.SizeVerCursor)
            else:
                self.unsetCursor()
            return
        if self._work_hit(x, y) is not None:
            self.setCursor(Qt.SizeHorCursor)
            return
        hit = self._clip_at(x, y)
        if hit is not None:
            track_index, clip = hit
            if self._clip_edge_zone(x, clip) is not None:
                self.setCursor(Qt.SizeHorCursor)
            else:
                self.setCursor(Qt.OpenHandCursor)
        else:
            self.unsetCursor()

    def mouseReleaseEvent(self, event):
        # 拖轨道头换序：松开时才真正换序，拖动途中只画那条插入位置指示线
        # Reorder by dragging the track header: the real reorder happens on release; while dragging, only the insertion indicator line is drawn
        if self._track_drag is not None:
            drag = self._track_drag
            self._track_drag = None
            if drag["moved"] and drag["target"] != drag["index"]:
                self.move_track(drag["index"], drag["target"] - drag["index"])
            else:
                self._invalidate()
        if self._clip_drag is not None:
            self.history.commit()
        if self._marker_drag is not None:
            self._marker_drag = None
            self.history.commit()
        self._drag_playhead = False
        self._clip_drag = None
        self._row_resize = None
        self._work_drag = None
        if self._band is not None:
            self._band = None
            self._band_base = []
            self._invalidate()
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() != Qt.LeftButton:
            super().mouseDoubleClickEvent(event)
            return
        pos = self._event_pos(event)
        x, y = pos.x(), pos.y()
        if x < self.HEADER_WIDTH:
            track = self._track_at(y)
            if track is not None:
                self._edit_track_title(track)
            return
        marker = self._marker_at(x, y)
        if marker is not None:
            self.history.begin("Remove marker")
            self._model.remove_marker(marker)
            self.history.commit("Remove marker")
            self._invalidate()
            return
        track = self._track_at(y)
        if track is not None and self._clip_at(x, y) is None:
            ms = self._snap_time(max(0.0, self._ms_at_x(x)), track, None)
            self.history.begin("Add clip")
            self._model.add_clip(track, self._snap_to_frame(ms), self.ONE_CLICK_CLIP_MS, "")
            self.history.commit("Add clip")
            self._invalidate()
            return
        super().mouseDoubleClickEvent(event)

    # ------------------------------------------------------------ 右键菜单
    # ------------------------------------------------------------ Context menu

    def build_context_menu(self, x, y):
        """按坐标建右键菜单，不调用 exec：片段、轨道头、标记点、空白各有自己的一套。

        这一步单独拆出来是为了可测。`contextMenuEvent` 只负责把菜单弹出来，
        菜单内容与每一项点击后的行为都在这里，测试可以直接拿到 QMenu 检查。

        English: Build the context menu for a coordinate without calling exec: clips, track header, markers and blank space each get their own set.

        This step was split out so it can be tested. `contextMenuEvent` only pops the menu up,
        while the menu contents and the behaviour of each click live here, so tests can grab the QMenu and inspect it.
        """
        menu = QMenu(self)
        if x < self.HEADER_WIDTH:
            self._fill_header_menu(menu, y)
        else:
            hit = self._clip_at(x, y)
            marker = self._marker_at(x, y)
            if hit is not None:
                self._fill_clip_menu(menu, hit)
            elif marker is not None:
                self._fill_marker_menu(menu, marker)
            else:
                self._fill_blank_menu(menu, x, y)
        return menu

    def contextMenuEvent(self, event):
        """右键菜单：按点击位置给出不同的项（Vegas/AE 的习惯）。

        片段给出剪切、复制、粘贴、拆分、删除。轨道头给出改名、静音、隐藏、锁定。
        标记点给出删除该标记点。空白与标尺给出加标记点、工作区两端、占位片段、粘贴。
        每一项都直接调用既有方法，菜单里不另写一套逻辑。

        English: Context menu: different items depending on what was clicked (the Vegas/AE habit).

        A clip gives cut, copy, paste, split and delete. The track header gives rename, mute, hide and lock.
        A marker gives removing that marker. Blank space and the ruler give adding a marker, the two work area ends, a placeholder clip and paste.
        Every item calls an existing method directly; no separate logic is written inside the menu.
        """
        pos = self._event_pos(event)
        menu = self.build_context_menu(float(pos.x()), float(pos.y()))
        if menu.actions():
            menu.exec(event.globalPos())
        event.accept()

    @staticmethod
    def _add_menu_action(menu, label, slot, enabled=True):
        """加一条菜单项并返回它；禁用的项也显示，让人看得见这里本来有什么。

        English: Add one menu item and return it; disabled items are shown too, so it stays visible what would normally be here.
        """
        action = menu.addAction(label)
        action.setEnabled(bool(enabled))
        action.triggered.connect(slot)
        return action

    def _fill_clip_menu(self, menu, hit):
        """片段上的右键菜单。

        English: The context menu on a clip.
        """
        if hit not in self._selection:
            self._select(hit[0], hit[1])
        self._add_menu_action(menu, text("ui", "cut"),
                              lambda: self.cut_selection(), self._selection)
        self._add_menu_action(menu, text("ui", "copy"),
                              lambda: self.copy_selection(), self._selection)
        self._add_menu_action(menu, text("ui", "paste"),
                              lambda: self.paste_at_playhead(), self._clipboard)
        menu.addSeparator()
        spans = any(clip.start_ms < self._playhead_ms < clip.end_ms
                    for _, clip in self._selection)
        self._add_menu_action(menu, text("ui", "split"),
                              lambda: self.split_at_playhead(), spans)
        self._add_menu_action(menu, text("ui", "delete"),
                              lambda: self.delete_selection(), self._selection)
        menu.addSeparator()
        self._add_menu_action(menu, text("menu", "select_none"),
                              self.clear_selection, self._selection)
        self._add_menu_action(menu, text("menu", "undo"),
                              lambda: self.undo(), self.history.can_undo())
        self._add_menu_action(menu, text("menu", "redo"),
                              lambda: self.redo(), self.history.can_redo())

    def _fill_header_menu(self, menu, y):
        """轨道头上的右键菜单：先选中那条轨，再给轨道级操作。

        English: The context menu on the track header: select that track first, then offer track-level operations.
        """
        track_index = self._track_at(y)
        if track_index is None:
            self._fill_blank_menu(menu, 0.0, y)
            return
        if track_index != self._selected:
            self._selected = track_index
            self.trackSelected.emit(track_index)
            self._invalidate()
        track = self._model.track(track_index)
        self._add_menu_action(menu, text("menu", "rename_track"),
                              lambda: self._edit_track_title(track_index))
        menu.addSeparator()
        # 轨道本身的增删与换序
        # Adding, removing and reordering the tracks themselves
        count = self._model.track_count
        self._add_menu_action(menu, text("menu", "track_move_up"),
                              lambda: self.move_track(track_index, -1),
                              track_index > 0)
        self._add_menu_action(menu, text("menu", "track_move_down"),
                              lambda: self.move_track(track_index, 1),
                              track_index < count - 1)
        self._add_menu_action(menu, text("menu", "track_insert_above"),
                              lambda: self.insert_track(track_index))
        self._add_menu_action(menu, text("menu", "track_insert_below"),
                              lambda: self.insert_track(track_index + 1))
        self._add_menu_action(menu, text("menu", "track_remove"),
                              lambda: self.remove_track(track_index),
                              count > 1)
        menu.addSeparator()
        self._add_menu_action(
            menu, text("menu", "unmute_track" if track.muted else "mute_track"),
            lambda: self.set_track_muted(track_index, not track.muted))
        self._add_menu_action(
            menu, text("menu", "show_track" if track.hidden else "hide_track"),
            lambda: self.set_track_hidden(track_index, not track.hidden))
        self._add_menu_action(
            menu, text("menu", "unlock_track" if track.locked else "lock_track"),
            lambda: self.set_track_locked(track_index, not track.locked))

    def _fill_marker_menu(self, menu, marker):
        """标记点上的右键菜单。

        English: The context menu on a marker.
        """
        self._add_menu_action(menu, text("menu", "marker_rename"),
                              lambda: self._prompt_marker_label(marker))
        self._add_menu_action(menu, text("menu", "marker_remove"),
                              lambda: self.remove_marker(marker))

    def _fill_blank_menu(self, menu, x, y):
        """标尺 / 空白轨道上的右键菜单。

        English: The context menu on the ruler / blank track space.
        """
        self._add_menu_action(menu, text("menu", "marker_add"),
                              lambda: self.add_marker_here())
        self._add_menu_action(menu, text("menu", "marker_remove_nearest"),
                              lambda: self.remove_nearest_marker(),
                              self._model.markers())
        menu.addSeparator()
        self._add_menu_action(menu, text("menu", "work_start"),
                              lambda: self.set_work_edge("start"))
        self._add_menu_action(menu, text("menu", "work_end"),
                              lambda: self.set_work_edge("end"))
        self._add_menu_action(menu, text("menu", "work_clear"),
                              self.clear_work_area, self._work is not None)
        menu.addSeparator()
        track_index = self._track_at(y) if y >= self.RULER_HEIGHT else None
        self._add_menu_action(menu, text("menu", "clip_placeholder"),
                              lambda: self._add_placeholder_clip(track_index, x),
                              track_index is not None)
        self._add_menu_action(menu, text("ui", "paste"),
                              lambda: self.paste_at_playhead(), self._clipboard)

    def _add_placeholder_clip(self, track_index, x):
        """在右键点到的位置加一个占位片段（与双击空白轨道等价）。

        English: Add a placeholder clip at the position that was right-clicked (equivalent to double-clicking a blank track).
        """
        if track_index is None or track_index >= self._model.track_count:
            return None
        ms = self._snap_time(max(0.0, self._ms_at_x(x)), track_index, None)
        self.history.begin("Add clip")
        clip = self._model.add_clip(track_index, self._snap_to_frame(ms),
                                    self.ONE_CLICK_CLIP_MS, "")
        self.history.commit("Add clip")
        self._invalidate()
        return clip

    def _edit_track_title(self, track_index):
        """双击轨道名就地编辑（Vegas 式改名）。

        English: Edit the track name in place on double-click (Vegas-style renaming).
        """
        if track_index >= self._model.track_count:
            return
        if self._title_edit is None:
            self._title_edit = QLineEdit(self)
            self._title_edit.setObjectName(u"trackTitleEdit")
            self._title_edit.editingFinished.connect(self._commit_track_title)
            self._title_edit.returnPressed.connect(self._commit_track_title)
        self._title_edit_index = track_index
        self._title_edit.setText(self._model.track(track_index).title)
        rect = self._title_rect(track_index)
        self._title_edit.setGeometry(int(rect.x()), int(rect.y()) + 3,
                                     int(rect.width()), max(16, int(rect.height()) - 6))
        self._title_edit.show()
        self._title_edit.setFocus()
        self._title_edit.selectAll()

    def _commit_track_title(self):
        if self._title_edit is None or self._title_edit_index is None:
            return
        index = self._title_edit_index
        self._title_edit_index = None
        title = self._title_edit.text().strip()
        self._title_edit.hide()
        if title and 0 <= index < self._model.track_count:
            self.history.begin("Rename track")
            self._model.set_track_title(index, title)
            self.history.commit("Rename track")

    def keyPressEvent(self, event):
        key = event.key()
        mods = event.modifiers()
        ctrl = bool(mods & Qt.ControlModifier)
        shift = bool(mods & Qt.ShiftModifier)
        if key in (Qt.Key_Delete, Qt.Key_Backspace) and self._selection:
            self.delete_selection()
            event.accept()
            return
        if ctrl and key == Qt.Key_K:
            self.split_at_playhead()
            event.accept()
            return
        if ctrl and key == Qt.Key_C:
            self.copy_selection()
            event.accept()
            return
        if ctrl and key == Qt.Key_X:
            self.cut_selection()
            event.accept()
            return
        if ctrl and key == Qt.Key_V:
            self.paste_at_playhead()
            event.accept()
            return
        if key == Qt.Key_Home:
            self._jump_playhead(0.0)
            event.accept()
            return
        if key == Qt.Key_End:
            self._jump_playhead(self._model.duration_ms)
            event.accept()
            return
        if key in (Qt.Key_Left, Qt.Key_Right):
            frames = 10 if shift else 1
            step = self._frame_ms() * frames
            self._jump_playhead(self._playhead_ms + (-step if key == Qt.Key_Left else step))
            event.accept()
            return
        if key == Qt.Key_T and not ctrl:
            self.toggle_time_display()
            event.accept()
            return
        if key == Qt.Key_M and not ctrl:
            if shift:
                self.remove_nearest_marker()     # Shift+M：删掉最近的标记点（与 README 一致） / Shift+M: remove the nearest marker (as documented in the README)
            else:
                self.add_marker_here()
            event.accept()
            return
        # VEGAS 家族键位：剪辑师换软件时最省事的一条路
        # VEGAS family key bindings: the easiest path for an editor switching software
        if key == Qt.Key_S and not ctrl:
            self.split_at_playhead()             # S = 在播放头处切一刀（Ctrl+K 同样可用） / S = cut once at the playhead (Ctrl+K still works)
            event.accept()
            return
        if key == Qt.Key_I and not ctrl:
            self.set_work_edge("start")          # I 与 O = 循环区（工作区）两端 / I and O = the two ends of the loop region (work area)
            event.accept()
            return
        if key == Qt.Key_O and not ctrl:
            self.set_work_edge("end")
            event.accept()
            return
        if key == Qt.Key_F2 and not ctrl:
            marker = self.nearest_marker()       # F2 = 给最近的标记点改名 / F2 = rename the nearest marker
            if marker is not None:
                self._prompt_marker_label(marker)
            event.accept()
            return
        if key in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            self.playPauseRequested.emit()       # Space 或 Enter = 播放与暂停 / Space or Enter = play and pause
            event.accept()
            return
        if key in (Qt.Key_J, Qt.Key_K, Qt.Key_L) and not ctrl:
            self.shuttleRequested.emit({Qt.Key_J: -1, Qt.Key_K: 0,
                                        Qt.Key_L: 1}[key])   # J、K、L = 倒放、停止、正放 / J, K, L = play backward, stop, play forward
            event.accept()
            return
        if ctrl and key == Qt.Key_Z and not shift:
            self.undo()
            event.accept()
            return
        if ctrl and (key == Qt.Key_Y or (key == Qt.Key_Z and shift)):
            self.redo()
            event.accept()
            return
        if key in (Qt.Key_Plus, Qt.Key_Equal):
            self.zoom_in()
            event.accept()
            return
        if key == Qt.Key_Minus:
            self.zoom_out()
            event.accept()
            return
        if key == Qt.Key_Escape:
            self.clear_selection()
            self._band = None
            self._invalidate()
            event.accept()
            return
        super().keyPressEvent(event)

    def _jump_playhead(self, ms):
        """键盘微调播放头：跳转后通知外部刷新读数。

        English: Nudge the playhead from the keyboard: jump there and signal the host to refresh the readout.
        """
        self.set_playhead(ms)
        self.playheadMoved.emit(self.playhead_frame())

    def wheelEvent(self, event):
        if event.modifiers() & Qt.ControlModifier:
            delta = event.angleDelta().y()
            if delta > 0:
                self.zoom_in()
            elif delta < 0:
                self.zoom_out()
            event.accept()
            return
        super().wheelEvent(event)

    # ------------------------------------------------------------ 绘制
    # ------------------------------------------------------------ Painting

    # ------------------------------------------------------------ 波形
    # ------------------------------------------------------------ Waveform

    def set_thumb_provider(self, provider):
        """给一个取缩略图的函数：`provider(source, at_ms, width, height)` → QPixmap 或 None。

        控件自己不解码，解码由 C++ 负责。取不到图就不画缩略图，退回色块。

        English: Hand it a function that fetches thumbnails: `provider(source, at_ms, width, height)` -> QPixmap or None.

        The widget does not decode anything itself; decoding is C++'s job. When no thumbnail is available, none is drawn and it falls back to a color block.
        """
        self._thumb_provider = provider
        self._thumb_cache.clear()
        self._invalidate()

    def set_clip_style(self, style):
        """片段显示方式：plain 只画色块，thumb 为单张缩略图加下方波形，strip 为全程缩略图加下方波形。

        English: Clip display style: plain draws only the solid block, thumb draws a single thumbnail plus a waveform underneath, strip draws thumbnails the whole way plus a waveform underneath.
        """
        if style not in ("plain", "thumb", "strip"):
            return
        if style == self._clip_style:
            return
        self._clip_style = style
        self._invalidate()

    def clip_style(self):
        return self._clip_style

    def set_show_waveform(self, show):
        """画不画音频波形（设置里的开关）。

        English: Whether to draw the audio waveform (the switch from settings).
        """
        show = bool(show)
        if show == self._show_waveform:
            return
        self._show_waveform = show
        self._invalidate()

    def show_waveform(self):
        return self._show_waveform

    def set_peaks_provider(self, provider):
        """给一个取峰值的函数：`provider(source, start_ms, duration_ms, buckets)`。

        它返回 `buckets` 个 0..255 的整数，即波形的包络。控件自己不读文件，也不算采样，
        这两项由 C++ 负责。拿不到数据时传 None，画面上就保持空白。

        English: Hand it a function that fetches peaks: `provider(source, start_ms, duration_ms, buckets)`.

        It returns `buckets` integers in 0..255, the waveform envelope. The widget does not read files or compute samples itself;
        both are C++'s job. Pass None when nothing is available and the area stays blank.
        """
        self._peaks_provider = provider
        self._peaks_cache.clear()

    def _peaks_for(self, clip, buckets):
        """取某个片段的波形峰值（带缓存）；未提供数据源或无音轨时返回 None。

        English: Fetch the waveform peaks of a clip (with caching); returns None when there is no provider or no audio track.
        """
        provider = getattr(self, "_peaks_provider", None)
        if provider is None or not clip.source or buckets <= 0:
            return None
        key = (clip.source, round(clip.source_in_ms, 1),
               round(clip.duration_ms, 1), buckets)
        if key in self._peaks_cache:
            return self._peaks_cache[key]
        try:
            peaks = provider(clip.source, clip.source_in_ms, clip.duration_ms, buckets)
        except Exception as exc:              # 无音轨或文件不存在：记下失败，不逐帧重试 / No audio track or missing file: remember the failure, do not retry every frame
            log.warning("Waveform failed (%s): %s", clip.source, exc)
            peaks = None
        if len(self._peaks_cache) > 512:
            self._peaks_cache.clear()
        self._peaks_cache[key] = peaks
        return peaks

    THUMB_REQUEST_SIZE = (160, 90)      # 向数据源要图时的固定尺寸（缓存才不会因宽度变化失效） / Fixed size requested from the data source (so the cache does not go stale when the width changes)

    def _thumb_for(self, clip, at_ms):
        """取一张缩略图，按固定尺寸请求、按时间量化缓存；取不到返回 None。

        缩略图统一按 `THUMB_REQUEST_SIZE` 请求，这样在不同片段宽度下缓存仍然命中，
        放大缩小由绘制时的 QPainter 缩放负责（先算出全部，再统一摆放）。

        English: Fetch one thumbnail, requested at a fixed size and cached by quantised time; returns None when it cannot be fetched.

        Thumbnails are always requested at `THUMB_REQUEST_SIZE`, so the cache still hits at different clip widths,
        and scaling is left to QPainter while painting (work everything out first, then lay it all out).
        """
        provider = self._thumb_provider
        if provider is None or not clip.source:
            return None
        key = (clip.source, int(round(at_ms / 250.0)))
        if key in self._thumb_cache:
            return self._thumb_cache[key]
        try:
            pixmap = provider(clip.source, at_ms, self.THUMB_REQUEST_SIZE[0],
                              self.THUMB_REQUEST_SIZE[1])
        except Exception as exc:            # 解不出来就当没有缩略图 / If it cannot be decoded, treat it as having no thumbnail
            log.warning("Thumbnail failed (%s): %s", clip.source, exc)
            pixmap = None
        if len(self._thumb_cache) > 512:
            self._thumb_cache.clear()
        self._thumb_cache[key] = pixmap
        return pixmap

    def _tile_width(self, rect):
        """一格缩略图的自然宽度（按 16:9 计算，高度填满 rect）。

        English: The natural width of one thumbnail tile (16:9, with the height filling rect).
        """
        return max(16.0, rect.height() * 16.0 / 9.0)

    def _draw_clip_thumbnails(self, painter, clip, rect):
        """画缩略图。

        · thumb（单张）：取片段第一帧（`source_in_ms`），按 16:9 的自然宽度画在片段最左边，不铺满整段。
        · strip（全程）：先把这一段要用的缩略图全部取出并放进缓存，
          再从最左边按 16:9 一格格向右排。不拉伸铺满，右侧排不满就留空。

        English: Draw the thumbnails.

        - thumb (single): take the first frame of the clip (`source_in_ms`) and draw it at the far left of the clip
          at its natural 16:9 width; it does not fill the whole clip.
        - strip (all the way): fetch every thumbnail this stretch needs and put them all into the cache,
          then lay them out tile by tile to the right at 16:9 from the far left. No stretching to fill; whatever does not fit on the right stays empty.
        """
        if rect.width() < 8.0 or rect.height() < 8.0:
            return
        tile_w = self._tile_width(rect)
        if self._clip_style == "thumb":
            pixmap = self._thumb_for(clip, clip.source_in_ms)
            if pixmap is not None and not pixmap.isNull():
                width = min(tile_w, rect.width())
                painter.drawPixmap(
                    QRectF(rect.x(), rect.y(), width, rect.height()).toRect(), pixmap)
            return
        # strip：先算出全部（要显示几格就取几格），再从左向右排列
        # strip: work out everything first (fetch as many tiles as will be shown), then lay them out left to right
        count = max(1, int(rect.width() // tile_w))     # 向下取整：排不满就留空，不压缩挤入 / Round down: leave the rest empty rather than squeezing it in
        times = [clip.source_in_ms + clip.duration_ms * (index + 0.5) / count
                 for index in range(count)]
        pixmaps = [self._thumb_for(clip, at_ms) for at_ms in times]
        for index, pixmap in enumerate(pixmaps):
            if pixmap is None or pixmap.isNull():
                continue
            painter.drawPixmap(
                QRectF(rect.x() + index * tile_w, rect.y(), tile_w,
                       rect.height()).toRect(), pixmap)

    def _draw_clip_media(self, painter, clip, rect):
        """按"片段显示方式"画缩略图与波形。

        English: Draw the thumbnails and the waveform according to the "clip display style".
        """
        if self._clip_style == "plain":
            if self._show_waveform:
                self._draw_clip_waveform(painter, clip, rect)
            return
        # 缩略图在上、波形在下
        # Thumbnail on top, waveform underneath
        split = rect.height() * 0.62
        top = QRectF(rect.x(), rect.y(), rect.width(), split)
        bottom = QRectF(rect.x(), rect.y() + split, rect.width(), rect.height() - split)
        self._draw_clip_thumbnails(painter, clip, top)
        if self._show_waveform:
            painter.fillRect(bottom, QColor(210, 220, 214))
            self._draw_clip_waveform(painter, clip, bottom)

    def _draw_clip_waveform(self, painter, clip, rect):
        """在片段矩形里画一条对称波形，上下各占一半高度。

        English: Draw a symmetric waveform inside the clip rect; it extends up and down for half the height.
        """
        if rect.width() < 8.0 or rect.height() < 10.0:
            return
        buckets = int(min(600, max(8, rect.width() / 2.0)))
        peaks = self._peaks_for(clip, buckets)
        if not peaks:
            return
        mid = rect.center().y()
        half = max(2.0, rect.height() / 2.0 - 1.0)
        step = rect.width() / float(len(peaks))
        painter.setPen(QPen(QColor(70, 110, 95), 1.0))
        for index, value in enumerate(peaks):
            x = rect.x() + index * step
            amplitude = half * min(1.0, max(0.0, value / 255.0))
            painter.drawLine(QPointF(x, mid - amplitude), QPointF(x, mid + amplitude))

    def _draw_button(self, painter, rect, label, activated):
        if activated:
            painter.fillRect(rect, QColor(200, 200, 200))
        else:
            painter.fillRect(rect, QColor(245, 245, 245))
        painter.setPen(QColor(120, 120, 120))
        painter.drawRect(rect)
        painter.setPen(QColor(60, 60, 60))
        painter.drawText(rect, Qt.AlignCenter, label)

    @staticmethod
    def _nice_step(raw):
        if raw <= 0.0:
            return 1.0
        base = 10.0 ** math.floor(math.log10(raw))
        for mult in (1.0, 2.0, 5.0, 10.0):
            step = mult * base
            if step >= raw:
                return step
        return 10.0 * base

    @classmethod
    def _tick_steps(cls, pixels_per_second):
        minor = cls._nice_step(cls.TICK_MIN_PX / pixels_per_second)
        major = cls._nice_step(cls.LABEL_MIN_PX / pixels_per_second)
        if major < minor:
            major = minor
        return minor, major

    @staticmethod
    def _format_tick(seconds, major):
        if major < 1.0:
            decimals = 1 if major >= 0.1 else 2
            return ("%." + str(decimals) + "f") % seconds
        total = int(round(seconds))
        if total >= 60:
            hours, rest = divmod(total, 3600)
            minutes, secs = divmod(rest, 60)
            if hours:
                return "%d:%02d:%02d" % (hours, minutes, secs)
            return "%d:%02d" % (minutes, secs)
        return "%d" % total

    def _frame_label_step(self):
        """帧号标签的步长：放大到画得出帧格才显示，步长保证标签不重叠。

        English: The step of the frame number labels: shown only once zoomed in enough to draw the frame grid, and the step keeps the labels from overlapping.
        """
        px = self._px_per_frame()
        if px < self.FRAME_GRID_MIN_PX:
            return 0
        need = max(1, int(math.ceil(self.FRAME_LABEL_MIN_PX / px)))
        for nice in (1, 2, 5, 10, 15, 30, 60, 120, 300):
            if nice >= need:
                return nice
        return need

    def _paint_scene(self, painter):
        pps = self._pixels_per_second
        width = float(self.width())
        content_h = self._content_height()
        model = self._model
        fps = model.fps if model.fps > 0 else 30.0

        painter.fillRect(QRectF(0.0, 0.0, width, content_h), QColor(255, 255, 255))
        painter.fillRect(QRectF(0.0, 0.0, width, float(self.RULER_HEIGHT)), QColor(235, 235, 235))

        # ---- 标尺：上行时间码，下行帧号 ----
        # 刻度索引要除以（pps * minor）：滚动量的单位是像素，minor 的单位是秒每格。
        # 旧写法只除以 minor。滚动一点之后可视区就算错，网格与刻度会直接消失。
        # ---- Ruler: timecode on the upper row, frame numbers on the lower row ----
        # The tick index has to be divided by (pps * minor): the scroll amount is in pixels and minor is seconds per tick.
        # The old code divided by minor only. After scrolling a little the visible range came out wrong, and the grid and ticks disappeared.
        minor, major = self._tick_steps(pps)
        tick_px = max(1e-6, pps * minor)
        first = int(math.floor((self._scroll - self.LEFT_PADDING) / tick_px))
        last = int(math.ceil((self._scroll - self.LEFT_PADDING
                              + (width - self.HEADER_WIDTH)) / tick_px))
        tick_xs = []
        for i in range(first, last + 1):
            seconds = i * minor
            if seconds < 0.0:
                continue
            x = self._x_for_ms(seconds * 1000.0)
            if x < self.HEADER_WIDTH or x > width:
                continue
            tick_xs.append(x)
            if abs(seconds / major - round(seconds / major)) < 1e-6:
                painter.setPen(QColor(90, 90, 90))
                painter.drawLine(QPointF(x, float(self.WORK_BAR_HEIGHT)),
                                 QPointF(x, float(self.RULER_HEIGHT)))
                painter.setPen(QColor(40, 40, 40))
                painter.drawText(QRectF(x - 40.0, self.WORK_BAR_HEIGHT + 1.0, 80.0, 13.0),
                                 Qt.AlignCenter, self._format_tick(seconds, major))
            else:
                painter.setPen(QColor(90, 90, 90))
                painter.drawLine(QPointF(x, float(self.RULER_HEIGHT - 6)),
                                 QPointF(x, float(self.RULER_HEIGHT)))

        frame_step = self._frame_label_step()
        frame_xs = []
        if frame_step:
            first_frame = max(0, int(self._ms_at_x(self.HEADER_WIDTH) / 1000.0 * fps))
            last_frame = int(self._ms_at_x(width) / 1000.0 * fps) + 1
            for number in range(first_frame, last_frame + 1):
                x = self._x_for_ms(frame_to_ms(number, fps))
                if x < self.HEADER_WIDTH or x > width:
                    continue
                frame_xs.append(x)
                if number % frame_step:
                    continue
                painter.setPen(QColor(120, 120, 120))
                painter.drawLine(QPointF(x, float(self.RULER_HEIGHT - 8)),
                                 QPointF(x, float(self.RULER_HEIGHT)))
                painter.setPen(QColor(70, 70, 70))
                painter.drawText(QRectF(x - 24.0, self.RULER_HEIGHT - 9.0, 48.0, 9.0),
                                 Qt.AlignCenter, str(number))

        # ---- 工作区（标尺顶端的工作区条）----
        # ---- Work area (the bar at the top of the ruler) ----
        if self._work is not None:
            start_x = self._x_for_ms(self._work[0])
            end_x = self._x_for_ms(self._work[1])
            bar_left = max(float(self.HEADER_WIDTH), start_x)
            bar_right = max(bar_left, end_x)
            painter.fillRect(QRectF(bar_left, 0.0, bar_right - bar_left,
                                    float(self.WORK_BAR_HEIGHT)), QColor(120, 170, 220))
            painter.fillRect(QRectF(start_x - 2.0, 0.0, 4.0, float(self.WORK_BAR_HEIGHT)),
                             QColor(60, 120, 190))
            painter.fillRect(QRectF(end_x - 2.0, 0.0, 4.0, float(self.WORK_BAR_HEIGHT)),
                             QColor(60, 120, 190))

        # ---- 标记点：标尺上一根紫线加一面小旗；有标签就写在旁边 ----
        # ---- Markers: a purple line on the ruler plus a small flag; when there is a label it is written next to it ----
        marker_color = QColor(150, 90, 200)
        for marker in model.markers():
            mx = self._x_for_ms(marker.at_ms)
            if mx < self.HEADER_WIDTH or mx > width:
                continue
            painter.setPen(marker_color)
            painter.drawLine(QPointF(mx, float(self.WORK_BAR_HEIGHT)),
                             QPointF(mx, float(self.RULER_HEIGHT)))
            painter.fillRect(QRectF(mx - 4.0, float(self.WORK_BAR_HEIGHT), 8.0, 5.0),
                             marker_color)
            if marker.label:
                painter.setPen(QColor(90, 50, 130))
                painter.drawText(
                    QRectF(mx + 7.0, float(self.WORK_BAR_HEIGHT), 90.0, 10.0),
                    Qt.AlignLeft | Qt.AlignVCenter, marker.label)

        # ---- 轨道行（含轨道用完后补满可视区的空行）----
        # ---- Track rows (including the empty rows that fill the rest of the visible area once the tracks run out) ----
        row_total = model.track_count
        cursor = self.RULER_HEIGHT + self._rows_height()
        while cursor < content_h:
            row_total += 1
            cursor += self.TRACK_HEIGHT

        row_y = self.RULER_HEIGHT
        for index in range(row_total):
            if index < model.track_count:
                track = model.track(index)
                height = self.row_height(index)
            else:
                track = None
                height = self.TRACK_HEIGHT
            if track is not None and index == self._selected:
                row_color = QColor(215, 225, 245)
                header_color = QColor(200, 210, 235)
            else:
                row_color = QColor(252, 252, 252)
                header_color = QColor(242, 242, 242)

            painter.fillRect(QRectF(0.0, row_y, width, height), row_color)
            painter.fillRect(QRectF(0.0, row_y, self.HEADER_WIDTH, height), header_color)
            painter.setPen(QColor(160, 160, 160))
            painter.drawLine(QPointF(self.HEADER_WIDTH, row_y),
                             QPointF(self.HEADER_WIDTH, row_y + height))
            painter.drawLine(QPointF(0.0, row_y + height),
                             QPointF(width, row_y + height))

            if track is None or not track.hidden:
                if frame_xs:
                    painter.setPen(QColor(232, 232, 232))
                    for x in frame_xs:
                        painter.drawLine(QPointF(x, row_y + 1.0),
                                         QPointF(x, row_y + height))
                painter.setPen(QColor(200, 200, 200))
                for x in tick_xs:
                    painter.drawLine(QPointF(x, row_y + 1.0),
                                     QPointF(x, row_y + height))

            if track is None:
                row_y += height
                continue

            painter.setPen(QColor(40, 40, 40))
            title_rect = self._title_rect(index)
            painter.drawText(QRectF(title_rect.x(), row_y, title_rect.width(), height),
                             Qt.AlignLeft | Qt.AlignVCenter, track.title)
            mute_rect, hide_rect, lock_rect = self._track_buttons(index)
            self._draw_button(painter, mute_rect, text("ui", "track_mute"), track.muted)
            self._draw_button(painter, hide_rect, text("ui", "track_hide"), track.hidden)
            self._draw_button(painter, lock_rect, text("ui", "track_lock"), track.locked)

            top = row_y
            row_y += height
            # 隐藏与锁定的轨道照样画片段。以前这里直接 continue，锁定后片段看起来消失，
            # 三个按钮像是没生效。现在只把片段画灰：锁定的斜纹更重一点。
            # Hidden and locked tracks still draw their clips. This used to continue, so locking made the clips disappear
            # and the three buttons looked like they did not work. Now the clips are only drawn grey, with a heavier hatch when locked.
            dimmed = track.hidden or track.locked
            clip_color = QColor(206, 206, 200) if dimmed else QColor(170, 200, 180)
            for clip in track.clips:
                cx = self._x_for_ms(clip.start_ms)
                cw = clip.duration_ms / 1000.0 * pps
                if cx > width or cx + cw < self.HEADER_WIDTH:
                    continue
                clip_rect = QRectF(cx, top + 2.0, cw, height - 4)
                if self._is_selected(index, clip):
                    painter.fillRect(clip_rect, QColor(190, 205, 195) if dimmed
                                     else QColor(160, 195, 175))
                    painter.setPen(QPen(QColor(230, 120, 40), 2.0))
                    painter.drawRect(clip_rect)
                    handle_w = 4.0
                    painter.fillRect(QRectF(cx, top + 2.0, handle_w, height - 4),
                                     QColor(230, 120, 40))
                    painter.fillRect(QRectF(cx + cw - handle_w, top + 2.0,
                                            handle_w, height - 4),
                                     QColor(230, 120, 40))
                else:
                    painter.fillRect(clip_rect, clip_color)
                    painter.setPen(QColor(90, 90, 90))
                    painter.drawRect(clip_rect)
                if clip.label and cw > 48:
                    painter.setPen(QColor(40, 40, 40))
                    painter.drawText(QRectF(cx + 4.0, top + 2.0, cw - 8.0, height - 4),
                                     Qt.AlignLeft | Qt.AlignVCenter, clip.label)
                # ---- 缩略图与波形：按片段显示方式绘制 ----
                # ---- Thumbnails and waveform: drawn according to the clip display style ----
                self._draw_clip_media(painter, clip, clip_rect)

        # ---- 拖轨道头换序时的插入指示线 ----
        # ---- Insertion indicator line while the track header is dragged to reorder ----
        drag = self._track_drag
        if drag is not None and drag.get("moved") and drag["target"] != drag["index"]:
            row_top = self._row_top(drag["target"])
            if drag["target"] > drag["index"]:
                row_top += self.row_height(drag["target"])
            painter.setPen(QPen(QColor(60, 120, 220), 3.0))
            painter.drawLine(QPointF(0.0, row_top), QPointF(float(width), row_top))

        # ---- 框选矩形 ----
        # ---- Box selection rectangle ----
        if self._band is not None:
            x0, x1 = sorted((self._band["x0"], self._band["x1"]))
            y0, y1 = sorted((self._band["y0"], self._band["y1"]))
            band_rect = QRectF(x0, y0, max(1.0, x1 - x0), max(1.0, y1 - y0))
            painter.fillRect(band_rect, QColor(120, 160, 220, 60))
            painter.setPen(QPen(QColor(80, 120, 190), 1.0))
            painter.drawRect(band_rect)

    def _draw_playhead(self, painter):
        width = float(self.width())
        ph_x = self._playhead_x()
        if ph_x < self.HEADER_WIDTH or ph_x > width:
            return
        content_h = self._content_height()
        painter.setPen(QColor(214, 76, 76))
        painter.drawLine(QPointF(ph_x, 0.0), QPointF(ph_x, content_h))
        painter.fillRect(QRectF(ph_x - 5.0, 0.0, 10.0, float(self.WORK_BAR_HEIGHT) + 4.0),
                         QColor(214, 76, 76))
        painter.drawLine(QPointF(ph_x, float(self.WORK_BAR_HEIGHT) + 4.0),
                         QPointF(ph_x + 6.0, float(self.WORK_BAR_HEIGHT) + 4.0))

    def _playhead_dirty_rect(self, x):
        return QRectF(x - 8.0, 0.0, 16.0, self._content_height()).toAlignedRect()

    def _invalidate(self):
        self._cache_dirty = True
        self.update()

    def _ensure_cache(self):
        size = self.size()
        if size.isEmpty():
            return False
        dpr = self.devicePixelRatioF()
        cache_size = QSize(max(1, int(round(size.width() * dpr))),
                           max(1, int(round(size.height() * dpr))))
        if (self._cache is not None and not self._cache_dirty
                and self._cache.size() == cache_size
                and self._cache_dpr == dpr):
            return True
        if self._cache is None or self._cache.size() != cache_size:
            self._cache = QPixmap(cache_size)
        self._cache_dpr = dpr
        self._cache.setDevicePixelRatio(dpr)
        self._cache.fill(QColor(255, 255, 255))
        painter = QPainter(self._cache)
        painter.setRenderHint(QPainter.Antialiasing, False)
        self._paint_scene(painter)
        painter.end()
        self._cache_dirty = False
        return True

    def paintEvent(self, event):
        if not self._ensure_cache():
            return
        painter = QPainter(self)
        region = event.region()
        if region.isEmpty():
            region = QRegion(event.rect())
        painter.setClipRegion(region)
        dpr = self._cache_dpr
        for i in range(region.rectCount()):
            rect = region[i]
            source = QRectF(rect.x() * dpr, rect.y() * dpr,
                            rect.width() * dpr, rect.height() * dpr)
            painter.drawPixmap(QRectF(rect), self._cache, source)
        self._draw_playhead(painter)
        painter.end()
