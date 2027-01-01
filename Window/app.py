# -*- coding: utf-8 -*-

import logging
import os
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent      # 程序根目录（本文件在 Window/ 下） / Program root (this file lives under Window/)
sys.path.insert(0, str(APP_ROOT))


def program_dir():
    """程序所在目录：打包版是 exe 旁边，源码运行是仓库根目录。

    English: The program directory: next to the exe in a packaged build, the repository
    root when running from source.
    """
    return Path(sys.argv[0]).resolve().parent


def resource_dir(name):
    """插件 / 脚本文件夹的位置：优先程序旁边，不写死绝对路径。

    打包版的程序根目录是解包出来的临时目录，把 Plugin / Script 摆在那里，用户放进去的
    文件每次启动都要重新找；改成 exe 旁边，用户可以直接把文件放到安装目录。

    English: Where the plugin / script folder lives: next to the program first, with no
    hard-coded absolute path.

    In a packaged build the program root is the temporary directory the archive unpacks
    into, so anything dropped into Plugin / Script there would have to be put back on every
    launch. Next to the exe, users can simply drop files into the install folder.
    """
    beside = program_dir() / name
    if beside.is_dir():
        return beside
    if os.path.basename(sys.argv[0]).lower().endswith(".exe"):
        return beside
    return APP_ROOT / name

from PySide6.QtCore import (QCoreApplication, QEvent, QLocale, QObject, QPoint,
                            QPointF, QRect, QRectF, QSize, QTimer, QUrl, Qt,
                            QStringListModel, Signal)
from PySide6.QtGui import (QAction, QColor, QDesktopServices, QIcon, QImage,
                           QPixmap)
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QLabel, QListView,
                               QListWidget, QListWidgetItem, QMenu, QMainWindow,
                               QMessageBox, QProgressDialog, QPushButton, QScrollArea,
                               QVBoxLayout)

from Language import (BASE_LANGUAGE, LANGUAGE_DIR, available_languages,
                      current_language, install_language, match_locale, read_lang,
                      text)
from Settings import settings as app_settings
from Window.formatting import format_timecode
from Window.ui.mainwindow_ui import Ui_BakerMovie
from Window.widgets.asset_list import AssetList
from Window.widgets.dock_maximizer import DockMaximizeHelper
from Window.widgets.preview_view import VideoPreviewWidget
from Window.widgets.timeline_widget import TimelineWidget
from render import TimelineAudio, TimelineRenderer
from timeline_model import (TimelineClip, TimelineHistory, TimelineModel,
                            frame_to_ms, ms_to_frame)

log = logging.getLogger(__name__)

class MainApp(QObject):
    """主应用：建窗口，持有全部部件，把动作接到一起。

    早先这些是 `build_app()` 里的一组闭包加几个状态字典，现在收成一个类。
    部件是属性（`self.window` / `self.ui` / `self.timeline` / `self.player` …），
    动作是方法（`self.toggle_playback()` / `self.open_settings()` / `self.export_media()` …），
    状态也是属性（`self.play_state` / `self.export_state` / `self.project_state` …）。
    行为与界面不变，只有组织方式改了。

    English: The main app: builds the window, holds every part, and wires the actions up.

    This used to be a set of closures in `build_app()` plus a few state dicts; it is now one
    class. Parts are attributes (`self.window` / `self.ui` / `self.timeline` /
    `self.player` ...), actions are methods (`self.toggle_playback()` /
    `self.open_settings()` / `self.export_media()` ...), and state is attributes too
    (`self.play_state` / `self.export_state` / `self.project_state` ...).
    Behavior and UI are unchanged; only the organization changed.
    """

    def __init__(self, app):
        """建好主窗口并接上所有动作，**不进事件循环**。测试与 run() 都调用它。

        `app` 由调用方给出：`run()` 里新建一个，测试里复用同一个。一个进程只能有一个
        QApplication，所以这一步不能由类自己建。

        English: Build the main window and hook up every action, **without entering the
        event loop**. Both tests and run() call it.

        `app` comes from the caller: run() builds one, tests reuse the same one. A process
        can only have one QApplication, so this class cannot build it itself.
        """
        self.app = app
        # 界面文字的 QCoreApplication.translate 由 LangTranslator 接管，优先级是设置文件，
        # 其次按系统语言匹配；必须在建界面之前装好。
        # 匹配不到时用**基准语言 en**，基准语言不随系统语言变：中文 Windows 上若把基准
        # 语言定为系统语言，首次运行的界面就是中文，与 .lang 里的英文源文不一致，
        # 也容易被当成默认词根是中文。
        # The UI's QCoreApplication.translate is taken over by LangTranslator; priority is
        # the settings file, then a match on the system language, and it must be installed
        # before the UI is built.
        # When nothing matches, the **base language en** is used, and the base language never
        # follows the system: on Chinese Windows that would make the first-run UI Chinese
        # while the English source strings in .lang do not match, and it would easily be
        # mistaken for the default root strings being Chinese.
        from Language import (BASE_LANGUAGE, LANGUAGE_DIR, available_languages,
                              current_language, install_language, read_lang)
        from Settings import settings as app_settings

        # 设置里选过语言就按设置用；没选过则**按系统语言与地区**自动匹配 `.lang`。
        # 系统语言没有对应翻译时用英文，并在窗口出现后弹一次提示。
        # A language picked in the settings is used as is; when none was picked, `.lang` is
        # **matched automatically by system language and region**.
        # When the system language has no translation, English is used and one hint is shown
        # after the window appears.
        stored_ui = app_settings.read_settings().get("ui")
        stored_language = (stored_ui or {}).get("language") if isinstance(stored_ui, dict) else None
        if isinstance(stored_language, str) and stored_language.strip():
            requested_language = stored_language.strip()
            self.missing_locale = ""
        else:
            requested_language, self.missing_locale = self._system_language_choice()
        applied_language = install_language(self.app, requested_language)
        if not app_settings.SETTINGS_PATH.exists():
            # 首次运行把生效的语言写进 settings.toml，之后直接改文件即可换语言。
            # On first run, write the effective language into settings.toml; afterwards
            # editing the file directly is enough to switch languages.
            app_settings.write_language(applied_language)

        # 其余设置（时间线、导出）读一次；缺键时用默认值。它们都在 File > 设置里改。
        # The other settings (timeline, export) are read once; missing keys fall back to
        # defaults. All of them are changed in File > Settings.
        self.export_settings = {
            "video_codec": str(app_settings.get_value("export", "video_codec", "auto")),
            "write_audio": bool(app_settings.get_value("export", "write_audio", True)),
        }
        self.timeline_settings = {
            "position": str(app_settings.get_value("timeline", "position", "timecode")),
            "snap": bool(app_settings.get_value("timeline", "snap", True)),
            "clip_style": str(app_settings.get_value("timeline", "clip_style", "plain")),
            "show_waveform": bool(app_settings.get_value("timeline", "show_waveform", True)),
        }
        # 编码器名与 DLL 之间的约定：auto 交给桥接库自己挑（openh264，缺失时回退 mpeg4）。
        # The convention between encoder names and the DLL: auto lets the bridge library pick
        # (openh264, falling back to mpeg4 when missing).
        self.EXPORT_CODECS = {"auto": None, "openh264": "libopenh264", "mpeg4": "mpeg4"}


        _main_app = self




        class _DemoWindow(QMainWindow):
            """主窗口本体：按窗口大小摆放停靠面板，并接住从资源管理器拖进窗口的素材。

            English: The main window itself: lays out the dock panels by window size, and
            catches media dragged in from the file manager.
            """

            # 把文件直接拖进窗口即导入素材库。
            # Dropping files straight onto the window imports them into the asset library.
            filesDropped = Signal(list)

            def resizeEvent(self, event):
                super().resizeEvent(event)
                _main_app._apply_dock_sizes()

            def dragEnterEvent(self, event):
                if event.mimeData().hasUrls():
                    event.acceptProposedAction()
                else:
                    super().dragEnterEvent(event)

            def dragMoveEvent(self, event):
                if event.mimeData().hasUrls():
                    event.acceptProposedAction()
                else:
                    super().dragMoveEvent(event)

            def dropEvent(self, event):
                paths = [url.toLocalFile() for url in event.mimeData().urls()
                         if url.isLocalFile()]
                paths = [path for path in paths if path and os.path.isfile(path)]
                if not paths:
                    event.ignore()
                    return
                self.filesDropped.emit(paths)
                event.acceptProposedAction()

        self.window = _DemoWindow()
        self.ui = Ui_BakerMovie()
        self.ui.setupUi(self.window)

        self.ui.aboutAction.triggered.connect(
            lambda: self._open_dialog("about"))

        # 这些窗口（关于、错误、插件、脚本、设置、导出设置、进度）**用到了才 import**：
        # 它们的模块与对应的 `*_ui.py` 启动时都不需要，用户可能整场都不点导出。
        # 提前导入只会拖慢启动：实测全部提前导入比按需导入多花约 200 ms。
        # `.py` 模块一进 sys.modules 就被缓存，所以这些 import 只有第一次真的读文件。
        # These windows (about, error, plugin, script, settings, export settings, progress)
        # are **imported only when used**: their modules and the matching `*_ui.py` are not
        # needed at startup, since a session may never touch Export.
        # Importing them up front only slows startup: measured, importing everything up front
        # costs about 200 ms more than importing on demand.
        # A `.py` module is cached as soon as it lands in sys.modules, so these imports only
        # really read a file the first time.


        # Utility > Plugin / Script：接上 `plugin.ui`、`script.ui` 两个窗口。本版只列目录，
        # 说明写在窗口内。
        # Utility > Plugin / Script: hook up the two windows `plugin.ui` and `script.ui`. This
        # version only lists the folder; the note is inside the window.


        self.ui.pluginAction.triggered.connect(self.open_plugin_window)
        self.ui.scriptAction.triggered.connect(self.open_script_window)

        # 视频导入与播放，走 FFmpeg 桥接库。
        # Video import and playback, through the FFmpeg bridge library.
        from PySide6.QtWidgets import QFileDialog

        # 加载解码/编码桥接库：按**文件路径**加载，不用 `import ffmpeg_bridge`。
        # `ffmpeg_bridge` 既是目录名又是模块名。直接 import 会命中同名目录，那是一个只放
        # DLL 的命名空间包：从源码运行时结果取决于 sys.path 顺序，Nuitka 打包后更会把该
        # 目录冻结成命名空间包，报 `cannot import name 'DecoderError'`。
        # 按路径加载在源码与打包两种形态下行为一致。
        # Loading the decoder/encoder bridge library: by **file path**, not
        # `import ffmpeg_bridge`.
        # `ffmpeg_bridge` is both a directory name and a module name. A plain import hits the
        # same-named directory, a namespace package holding only the DLL: from source the
        # result depends on sys.path order, and a Nuitka build freezes that directory into a
        # namespace package, raising `cannot import name 'DecoderError'`.
        # Loading by path behaves the same in both forms.
        import importlib.util

        _glue_path = os.path.join(str(APP_ROOT),
                                  u"ffmpeg_bridge", u"ffmpeg_bridge.py")
        _glue_spec = importlib.util.spec_from_file_location("ffmpeg_bridge_glue", _glue_path)
        _glue = importlib.util.module_from_spec(_glue_spec)
        _glue_spec.loader.exec_module(_glue)
        self.DecoderError = _glue.DecoderError
        self.FFmpegDecoder = _glue.FFmpegDecoder
        self.FFmpegAudioReader = _glue.AudioReader
        VideoPlayer = _glue.VideoPlayer

        self.THUMB_W, self.THUMB_H = 160, 90

        # 换成可拖出的素材列表：导入先进素材库，再由用户拖到时间线。
        # Swap in the asset list that can be dragged out: import lands in the asset library
        # first, then the user drags it onto the timeline.
        _asset_view = AssetList(self.ui.assetsMediaTab)
        _asset_view.setObjectName(u"assetsMediaList")
        self.ui.assetsMediaTabLayout.replaceWidget(self.ui.assetsMediaList, _asset_view)
        self.ui.assetsMediaList.deleteLater()
        self.ui.assetsMediaList = _asset_view

        # 素材列表：上面是图，下面是名字
        # Media list: picture on top, title below.
        self.ui.assetsMediaList.setViewMode(QListView.IconMode)
        self.ui.assetsMediaList.setIconSize(QSize(self.THUMB_W, self.THUMB_H))
        self.ui.assetsMediaList.setGridSize(QSize(self.THUMB_W + 20, self.THUMB_H + 24))
        self.ui.assetsMediaList.setMovement(QListView.Static)
        self.ui.assetsMediaList.setResizeMode(QListView.Adjust)
        self.ui.assetsMediaList.setWordWrap(True)
        self.ui.assetsMediaList.setSpacing(8)
        self.ui.assetsMediaList.setDragEnabled(True)
        self.ui.assetsMediaList.setDragDropMode(QListView.DragOnly)

        self.AUDIO_SUFFIXES = (".wav", ".mp3", ".flac", ".ogg", ".oga", ".m4a", ".aac",
                          ".opus", ".wma")



        self.player = VideoPlayer(self.window)
        self.player.frameReady.connect(lambda rgb, w, h: self.ui.previewViewport.set_frame(rgb, w, h))

        # 时间线渲染器：预览与导出共用 render.py 一份实现，隐藏轨道不参与合成。
        # Timeline renderer: preview and export share one implementation in render.py; hidden
        # tracks take no part in compositing.
        self.renderer = TimelineRenderer()
        # 时间线音频（导出时混进去；静音轨道不出声）
        # Timeline audio (mixed in on export; muted tracks make no sound)
        self.audio_track = TimelineAudio()

        # 属性面板那行文字的来源状态：切换语言时要按状态重算，否则会停在旧语言。
        # The source state of that properties-panel line: it has to be recomputed from the
        # state when the language changes, or it stays in the old language.
        self.media_info_state = {"kind": "none"}

        # 预览的黑屏帧缓存（画布尺寸一变就重算，见 `_show_black_preview`）
        # Cache of the preview's black frame (rebuilt when the canvas size changes, see
        # `_show_black_preview`)
        self.preview_black_state = {}







        self.player.positionChanged.connect(lambda ms: self.ui.timeLabel.setText(self._video_time_text(ms)))




        self.window.filesDropped.connect(self._import_paths)
        self.ui.importAction.triggered.connect(self.import_media)
        self.ui.assetsMediaList.itemDoubleClicked.connect(self.open_media)
        self.ui.assetsMediaList.assetsRemoved.connect(self._on_assets_removed)

        # 素材列表右键菜单：加到时间线、预览、在文件夹中显示、从列表移除。
        # Asset list context menu: add to timeline, preview, reveal in folder, remove from the
        # list.


        self.ui.assetsMediaList.setContextMenuPolicy(Qt.CustomContextMenu)
        self.ui.assetsMediaList.customContextMenuRequested.connect(self._asset_context_menu)

        # 传输控制：播放与暂停、上一帧、下一帧，都作用于时间线播放头。
        # Transport control: play and pause, previous frame, next frame; all act on the
        # timeline playhead.
        self.play_timer = QTimer(self.window)
        self.play_timer.setTimerType(Qt.PreciseTimer)
        self.play_timer.timeout.connect(lambda: self._advance_playhead())


        self.player.playbackStarted.connect(self._refresh_play_button)
        self.player.playbackStopped.connect(self._refresh_play_button)


        # 播放状态：方向 +1 正放、-1 倒放，倍速 1、2、4、8，与 VEGAS 的 J/K/L 手感一致。
        # Play state: direction +1 forward, -1 backward; speed 1, 2, 4, 8, matching the VEGAS
        # J/K/L feel.
        self.play_state = {"direction": 1, "speed": 1}


        # 预览出声的播放器**首次播放时才建**，因为加载 QtMultimedia 也计入启动时间。
        # 没有声卡时它自己降级为无声，界面照常运行。
        # The preview player is **built on first playback only**, since loading QtMultimedia
        # counts as startup time too. With no sound card it degrades to silent by itself and
        # the UI keeps running.
        self.audio_state = {"playback": None}








        self.ui.playButton.clicked.connect(self._toggle_playback)
        self.ui.previousButton.clicked.connect(lambda: self._step_frame(-1))
        self.ui.nextButton.clicked.connect(lambda: self._step_frame(1))

        # 设置：选语言后立即生效，并写入 settings.toml。
        # Settings: pick a language, apply it at once, and write settings.toml.





        self.settings_action = QAction(self.window)
        self.settings_action.setObjectName(u"settingsAction")
        self.settings_action.setText(text("ui", "settings"))
        # 在 File 菜单里**放在 Close 上面**，菜单末尾的顺序是：
        #   保存、另存为、分隔线、设置、关闭、退出。
        # In the File menu this goes **above Close**; the end of the menu reads:
        #   Save, Save As, separator, Settings, Close, Exit.
        self.ui.fileMenu.insertAction(self.ui.closeAction, self.settings_action)
        self.settings_action.triggered.connect(lambda: self.open_settings())

        # 工程文件（TOML）：File > Save、Save As、Open。
        # Project file (TOML): File > Save, Save As, Open.
        self.project_state = {"path": None}
        self.workspace_state = {"root": str(APP_ROOT)}      # 工作区根目录，素材与工程都放这里 / Workspace root (media and projects go here)




        self.ui.saveAction.triggered.connect(lambda: self.save_project())
        self.ui.saveAsAction.triggered.connect(self.save_project_as)
        self.ui.openAction.triggered.connect(lambda: self.open_project())
        self._rebuild_recent_menu()      # File > 最近打开：菜单在这里重建，不用 ui 里写死的 "1" / File > Recent: the menu is built here, not from the hardcoded "1" in the ui

        # 导出：在后台线程运行，主线程只更新进度条、查看取消标记。
        # Export: runs on a background thread; the main thread only updates the progress bar
        # and watches the cancel flag.
        import threading
        import export as export_module
        self.export_module = export_module

        self.export_state = {"running": False, "cancel": False, "done": 0, "total": 0,
                        "result": None, "error": None}




        self.ui.newAction.triggered.connect(self.open_new)
        self.ui.exportAction.triggered.connect(self.export_media)

        dock_maximizer = DockMaximizeHelper(self.window,
            [self.ui.assetsDock, self.ui.previewDock, self.ui.propertiesDock, self.ui.timelineDock], self.window)

        # 画布时长按内容自适应：空工程给 30 秒，内容更长时跟着变长，不再固定 2 分钟。
        # The canvas duration adapts to the content: an empty project gets 30 seconds and the
        # duration grows with longer content; no more fixed 2 minutes.
        self.MIN_DURATION_MS = 30000.0

        self.timeline = TimelineWidget(self.ui.timelineHorizontalScrollBar)
        self.ui.timelineContentsLayout.addWidget(self.timeline)
        self.timeline.set_duration(self.MIN_DURATION_MS)
        self.timeline.set_pixels_per_second(100.0)


        self.timeline.model.changed.connect(self._fit_duration)
        # 时间线设置在启动时应用，来源是 File > 设置里的时间线一页；按 T 键也会写回设置。
        # The timeline settings are applied at startup from File > Settings > Timeline;
        # pressing T also writes them back to the settings.
        self.timeline.set_snap_enabled(self.timeline_settings["snap"])
        self.timeline.set_time_display(self.timeline_settings["position"])
        self.timeline.timeDisplayChanged.connect(
            lambda mode: app_settings.set_values("timeline", {"position": mode}))
        # 波形：时间线控件来问，TimelineAudio 去取；采样运算在 C++ 里完成。
        # Waveform: the timeline widget asks, TimelineAudio fetches; the sample math is done
        # in C++.
        self.timeline.set_thumb_provider(self._thumbnail_for)
        self.timeline.set_clip_style(self.timeline_settings.get("clip_style", "plain"))
        self.timeline.set_show_waveform(self.timeline_settings.get("show_waveform", True))
        self.timeline.set_peaks_provider(
            lambda path, start_ms, duration_ms, buckets: self.audio_track.peaks(
                path, start_ms, duration_ms, buckets))
        # 时间线把播放与穿梭请求转发给主窗口；Space、Enter 与 J/K/L 键由 TimelineWidget 接。
        # The timeline forwards play and shuttle requests to the main window; Space, Enter and
        # the J/K/L keys are caught inside TimelineWidget.
        self.timeline.playPauseRequested.connect(self._toggle_playback)
        self.timeline.shuttleRequested.connect(self._shuttle)

        self.timeline.set_track_count(10)

        self.ui.timelineScrollArea.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.ui.timelineScrollArea.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        _tvbar = self.ui.timelineScrollArea.verticalScrollBar()
        _tvbar.rangeChanged.connect(
            lambda mi, ma: (self.ui.timelineVerticalScrollBar.setRange(mi, ma),
                            self.ui.timelineVerticalScrollBar.setPageStep(_tvbar.pageStep())))
        self.ui.timelineVerticalScrollBar.valueChanged.connect(_tvbar.setValue)
        _tvbar.valueChanged.connect(self.ui.timelineVerticalScrollBar.setValue)
        if _tvbar.maximum() > _tvbar.minimum():
            self.ui.timelineVerticalScrollBar.setRange(_tvbar.minimum(), _tvbar.maximum())
            self.ui.timelineVerticalScrollBar.setPageStep(_tvbar.pageStep())

        self.ui.propertiesLayout.removeWidget(self.ui.propertiesTabWidget)
        self.ui.propertiesTabScrollArea = QScrollArea(self.ui.propertiesPanel)
        self.ui.propertiesTabScrollArea.setObjectName(u"propertiesTabScrollArea")
        self.ui.propertiesTabScrollArea.setWidgetResizable(True)
        self.ui.propertiesTabScrollArea.setWidget(self.ui.propertiesTabWidget)
        self.ui.propertiesTabScrollArea.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.ui.propertiesLayout.insertWidget(0, self.ui.propertiesTabScrollArea)
        _rvbar = self.ui.propertiesTabScrollArea.verticalScrollBar()
        _rvbar.rangeChanged.connect(
            lambda mi, ma: (self.ui.propertiesScrollBar.setRange(mi, ma),
                            self.ui.propertiesScrollBar.setPageStep(_rvbar.pageStep())))
        self.ui.propertiesScrollBar.valueChanged.connect(_rvbar.setValue)
        _rvbar.valueChanged.connect(self.ui.propertiesScrollBar.setValue)
        if _rvbar.maximum() > _rvbar.minimum():
            self.ui.propertiesScrollBar.setRange(_rvbar.minimum(), _rvbar.maximum())
            self.ui.propertiesScrollBar.setPageStep(_rvbar.pageStep())


        self.timeline.playheadMoved.connect(
            lambda frame: self.ui.timeLabel.setText(
                self._fmt_time(frame_to_ms(frame, self.timeline.fps))))
        # 播放头移动时按时间线刷新预览；模型变化（增删改片段）时也刷新。
        # Refresh the preview from the timeline whenever the playhead moves, and whenever the
        # model changes (clips added, removed or edited).
        self.timeline.playheadMoved.connect(
            lambda frame: self._refresh_preview(frame_to_ms(frame, self.timeline.fps)))
        self.timeline.model.changed.connect(lambda: self._refresh_preview())
        # 素材从素材列表或资源管理器拖到时间线上，在落点生成片段。
        # Media dragged from the asset list or the file manager onto the timeline creates a
        # clip at the drop point.
        self.timeline.assetsDropped.connect(self._drop_assets)

        self.timeline.trackSelected.connect(self._show_track_selected)

        # 视图菜单：开关停靠面板、还原默认布局
        # View menu: toggle docks and restore the default layout.
        self.view_docks = [
            (self.ui.assetsViewAction, self.ui.assetsDock),
            (self.ui.previewViewAction, self.ui.previewDock),
            (self.ui.propertiesViewAction, self.ui.propertiesDock),
            (self.ui.timelineViewAction, self.ui.timelineDock),
        ]


        for action, dock in self.view_docks:
            action.setChecked(True)
            action.toggled.connect(lambda checked, d=dock: self._set_dock_visible(d, checked))
            dock.visibilityChanged.connect(lambda visible, a=action: self._sync_view_action(a, visible))

        self.default_dock_state = None


        self.ui.resetLayoutAction.triggered.connect(self.reset_layout)

        self.window.splitDockWidget(self.ui.assetsDock, self.ui.previewDock, Qt.Horizontal)
        self.ui.statusBar.showMessage(QCoreApplication.translate("BakerMovie", u"Ready"))

        # 显示窗口，按窗口大小摆好停靠布局，并保存一份 saveState 给重置布局用。
        # 这四行原来在 __main__ 块末尾，拆出 app.py 时漏掉过一次：进程起来、事件循环也在
        # 跑，但窗口一直不出现。tests/smoke_test.py 有一条断言看着这点：建完就应可见。
        # Show the window, lay the docks out to fit the window size, and keep a saveState for
        # Reset layout.
        # These four lines used to end the __main__ block and were once dropped while
        # splitting out app.py: the process started and the event loop ran, but the window
        # never showed up. tests/smoke_test.py has an assertion watching it: visible right
        # after the build.
        self.window.resize(1100, 700)
        app.aboutToQuit.connect(
            lambda: self.audio_state["playback"] and self.audio_state["playback"].close())
        self.window.show()
        self._apply_dock_sizes()
        if getattr(self, "missing_locale", ""):
            QTimer.singleShot(0, self.warn_missing_language)
        self.default_dock_state = self.window.saveState()


    def _system_language_choice(self):
        """按系统语言与地区找 `.lang`：有对应的就用，没有则回落到英文，并记下 locale 供弹窗。

        English: Look up `.lang` by system language and region: use the matching one when it
        exists, otherwise fall back to English and remember the locale for the popup.
        """
        locale_name = QLocale.system().name()            # 例如 zh_CN、en_US、ja_JP / e.g. zh_CN, en_US, ja_JP
        tag = match_locale(locale_name)                  # 精确匹配、地区别名、同语种 / exact match, region alias, same language
        if tag:
            return tag, ""
        return BASE_LANGUAGE, locale_name

    def warn_missing_language(self):
        """系统语言没有对应翻译时弹一次提示框，不打断启动：窗口出现后用 singleShot 弹出。

        English: Show one dialog when the system language has no translation. It does not
        interrupt startup: it is fired with singleShot after the window appears.
        """
        locale_name = getattr(self, "missing_locale", "")
        if not locale_name:
            return False
        QMessageBox.information(
            self.window, text("dialog", "language_popup_title"),
            text("dialog", "language_popup_text", locale=locale_name))
        self.missing_locale = ""
        return True

    def _apply_dock_sizes(self):
        """按窗口大小分配三栏宽度与下方面板高度，全屏时也保持合理比例。

        旧写法把左右面板卡在 260 与 270 像素的上限，窗口一全屏就成了两条窄栏夹着中间
        一大片，所以改成按比例分配，上限跟着窗口一起放大。

        English: Share out the three column widths and the bottom panel height by window
        size; the proportions stay sensible in full screen too.

        The old version capped the left and right panels at 260 and 270 pixels, so in full
        screen it became two narrow strips with one huge area in the middle; the split is now
        proportional and the caps grow with the window.
        """
        width = self.window.width()
        height = self.window.height()
        if width <= 0 or not hasattr(self.ui, "assetsDock"):
            return
        assets = max(200, min(420, int(width * 0.17)))
        properties = max(240, min(440, int(width * 0.17)))
        preview = max(320, width - assets - properties - 8)
        self.window.resizeDocks([self.ui.assetsDock, self.ui.previewDock, self.ui.propertiesDock],
                           [assets, preview, properties], Qt.Horizontal)
        if height > 0:
            menu_h = self.window.menuBar().height() if self.window.menuBar() else 0
            status_h = self.window.statusBar().height() if self.window.statusBar() else 0
            usable = max(200, height - menu_h - status_h)
            timeline = max(150, min(int(usable * 0.34), usable - 200))
            self.window.resizeDocks([self.ui.assetsDock, self.ui.previewDock, self.ui.propertiesDock,
                                self.ui.timelineDock], [usable - timeline, usable - timeline,
                                                   usable - timeline, timeline], Qt.Vertical)

    def _open_dialog(self, name):
        if name == "about":
            from Window.ui.about_ui import AboutDialog
            return AboutDialog(self.window).exec()
        return None

    def show_error(self, message):
        """出错提示：状态栏一行，加 `error.ui` 的完整详情窗口。

        状态栏那一行只留作痕迹，说明刚刚出过事。完整文案（发生了什么、怎么办）放进详情
        窗口，长文不会被状态栏截断。

        English: Error report: one line in the status bar plus the full detail window from
        `error.ui`.

        The status bar line is only a trace that something just happened. The full text (what
        happened and what to do) goes into the detail window, so long text is not cut off by
        the status bar.
        """
        from Window.dialogs.error_dialog import ErrorDialog
        self.ui.statusBar.showMessage((message or "").splitlines()[0] if message else "")
        ErrorDialog(message, self.window).exec()

    def open_plugin_window(self):
        from Window.dialogs.folder_dialog import FolderDialog
        from Window.ui.plugin_ui import Ui_Dialog as PluginUiForm
        return FolderDialog(PluginUiForm, resource_dir("Plugin"),
                            "plugin", self.window).exec()

    def open_script_window(self):
        from Window.dialogs.folder_dialog import FolderDialog
        from Window.ui.script_ui import Ui_Dialog as ScriptUiForm
        return FolderDialog(ScriptUiForm, resource_dir("Script"),
                            "script", self.window).exec()

    def _probe_audio(self, path):
        """音频素材：时长用 C++ 的 AudioReader 读，没有缩略图（返回 None）。

        English: Audio assets: the duration is read by the C++ AudioReader, and there is no
        thumbnail (returns None).
        """
        reader = None
        try:
            reader = self.FFmpegAudioReader()
            reader.open(path, TimelineAudio.RATE, TimelineAudio.CHANNELS)
            duration_ms = int(reader.duration_ms)
        except (OSError, self.DecoderError) as exc:
            return None, 0, str(exc)
        finally:
            if reader is not None:
                reader.close()
        return None, max(0, duration_ms), None

    def _probe_media(self, path):
        """读素材信息并取一帧缩略图，返回三个值：pixmap、duration_ms、失败原因。

        解码器一定在 finally 里关掉。只捕获能预料的两类异常，不使用裸 except。
        `duration_ms` 用来在时间线上生成片段，读不到时是 0。
        纯音频文件（mp3、wav 等）没有画面：退回 `self._probe_audio` 取时长，缩略图为 None。

        English: Read the asset info and grab one thumbnail frame; returns (pixmap,
        duration_ms, failure reason).

        The decoder is always closed in finally. Only the two expected exception types are
        caught; there is no bare except. `duration_ms` is used to create the clip on the
        timeline and is 0 when it cannot be read.
        Pure audio files (mp3, wav, ...) have no picture: fall back to `self._probe_audio` for
        the duration and return None as the thumbnail.
        """
        decoder = None
        duration_ms = 0
        try:
            decoder = self.FFmpegDecoder()
            decoder.open(path)
            w, h = decoder.width, decoder.height
            duration_ms = int(decoder.duration_ms)
            decoder.seek(min(500, max(0, duration_ms // 10)))
            pts, rgb = decoder.next_frame()
        except (OSError, self.DecoderError) as exc:
            if str(path).lower().endswith(self.AUDIO_SUFFIXES):
                return self._probe_audio(path)
            return None, 0, str(exc)
        finally:
            if decoder is not None:
                decoder.close()
        if rgb is None:
            if str(path).lower().endswith(self.AUDIO_SUFFIXES):
                return self._probe_audio(path)
            return None, duration_ms, text("error", "no_frame")
        image = QImage(rgb, w, h, w * 3, QImage.Format_RGB888)
        if image.isNull():
            return None, duration_ms, text("error", "bad_frame")
        pixmap = QPixmap.fromImage(image)
        return pixmap.scaled(self.THUMB_W, self.THUMB_H, Qt.KeepAspectRatio,
                             Qt.SmoothTransformation), duration_ms, None

    def _refresh_media_info(self):
        """按当前状态重算属性面板文案：空态、素材信息、选中轨道三种。

        English: Recompute the properties panel text from the current state: empty state,
        asset info, or selected track.
        """
        state = self.media_info_state
        if state["kind"] == "media":
            self.ui.mediaInfoLabel.setText(text("ui", "media_info", **state["kwargs"]))
        elif state["kind"] == "track":
            self.ui.mediaInfoLabel.setText(QCoreApplication.translate(
                "BakerMovie", u"Track {0} selected").format(state["index"] + 1))
        else:
            self.ui.mediaInfoLabel.setText(QCoreApplication.translate(
                "BakerMovie", u"No media selected."))

    def _refresh_preview(self, ms=None):
        """按时间线在该时刻的画面刷新预览；该时刻没有素材时显示黑屏。

        素材放完之后的时段、以及多段素材之间的空隙，预览都是黑屏，与导出写入的黑帧一致，
        不把上一帧留在画面里。否则从预览上看不出那里到底有没有内容。

        English: Refresh the preview with the timeline frame at that moment; when there is no
        media at that moment, show a black screen.

        Stretches after the last asset and gaps between assets are black in the preview too,
        matching the black frames the export writes, instead of leaving the previous frame on
        screen. Otherwise the preview does not tell whether there is content there.
        """
        if ms is None:
            ms = self.timeline.playhead_ms()
        frame = self.renderer.frame_at(self.timeline.model, ms)
        if frame is None:
            if self.player.is_open:
                return          # 单素材预览占着视口，不去抢 / single-asset preview owns the viewport
            self._show_black_preview()
            return
        rgb, width, height = frame
        self.ui.previewViewport.set_frame(rgb, width, height)

    def _show_black_preview(self):
        """没有素材的时段给预览一张全黑帧，尺寸与工程画布一致，黑边位置不会跳动。

        English: Feed the preview an all-black frame for stretches without media, sized to
        the project canvas so the letterbox does not jump around.
        """
        model = self.timeline.model
        width = max(1, int(getattr(model, "width", 1280)))
        height = max(1, int(getattr(model, "height", 720)))
        key = (width, height)
        if self.preview_black_state.get("key") != key:
            self.preview_black_state["key"] = key
            self.preview_black_state["rgb"] = bytes(width * height * 3)
        self.ui.previewViewport.set_frame(self.preview_black_state["rgb"], width, height)

    def _append_clip(self, label, path, duration_ms, track_index=None, start_ms=None):
        """把素材放到时间线上：拖入时用落点，否则接到当前轨道末尾。

        English: Put media on the timeline: a drop supplies the drop point, otherwise the
        clip is appended to the end of the current track.
        """
        if track_index is None:
            track_index = self.timeline.selected_track()
        if start_ms is None:
            start_ms = self.timeline.model.track_end_ms(track_index)
        length = max(self.timeline._frame_ms(), float(duration_ms))
        clip = self.timeline.add_clip(track_index, start_ms, length, label, path, 0.0,
                                 float(duration_ms))
        if clip is not None and clip.end_ms > self.timeline.model.duration_ms:
            self.timeline.set_duration(clip.end_ms)
        self._refresh_preview()
        return clip

    def _ensure_asset_item(self, name, path, thumb=None):
        """素材列表里没有就补一条（从资源管理器直接拖进时间线时用）。

        English: Add an entry when the asset list does not have one yet (used when media is
        dragged straight from the file manager onto the timeline).
        """
        for row in range(self.ui.assetsMediaList.count()):
            if self.ui.assetsMediaList.item(row).data(Qt.UserRole) == path:
                return self.ui.assetsMediaList.item(row)
        item = QListWidgetItem(name)
        item.setData(Qt.UserRole, path)
        if thumb is not None and not thumb.isNull():
            item.setIcon(QIcon(thumb))
        self.ui.assetsMediaList.addItem(item)
        return item

    def _drop_assets(self, paths, track_index, at_ms):
        """素材被拖到时间线上：先探时长，再在落点生成片段，多个依次往后排。

        English: Media was dropped onto the timeline: probe the duration first, then create
        clips at the drop point, one after another when there are several.
        """
        cursor = float(at_ms)
        placed = 0
        for path in paths:
            name = os.path.basename(path)
            thumb, duration_ms, reason = self._probe_media(path)
            self._ensure_asset_item(name, path, thumb)
            if duration_ms <= 0:
                self.show_error(text("error", "import_media_failed",
                                name=name, reason=reason or "?"))
                continue
            clip = self._append_clip(name, path, duration_ms, track_index, cursor)
            if clip is not None:
                placed += 1
                cursor = clip.end_ms
        if placed:
            self.ui.statusBar.showMessage(text("ui", "status_loaded",
                                          name=os.path.basename(paths[-1])))
        return placed

    def _video_time_text(self, ms):
        return self.timeline.format_position(ms, self.player.duration_ms)

    def import_media(self):
        """File > Import：只把素材放进素材库。要放到时间线上，从素材库拖过去。

        English: File > Import: only puts the media into the asset library. To get it onto
        the timeline, drag it there from the asset library.
        """
        files, _ = QFileDialog.getOpenFileNames(
            self.window, text("dialog", "import_media"), "",
            "%s;;%s" % (text("dialog", "filter_video"),
                        text("dialog", "filter_all")))
        log.info("Importing media: %d files", len(files))
        for path in files:
            name = os.path.basename(path)
            thumb, duration_ms, reason = self._probe_media(path)
            log.debug("Import %s: duration %.0f ms, thumbnail=%s", name, duration_ms,
                      bool(thumb is not None and not thumb.isNull()))
            if thumb is None or thumb.isNull():
                # 拿不到缩略图也要把条目加进去，同时说明没有图的原因。
                # Keep the item even when the thumbnail fails, and say why there is no
                # picture.
                self.show_error(text("error", "import_media_failed", name=name,
                                reason=reason))
            self._ensure_asset_item(name, path, thumb)
        if files:
            self.ui.assetsMediaList.setCurrentRow(self.ui.assetsMediaList.count() - 1)

    def open_media(self, item):
        if item is None:
            return
        path = item.data(Qt.UserRole)
        if not path:
            return
        name = os.path.basename(path)
        try:
            self.player.open(path)
        except (OSError, self.DecoderError) as exc:
            self.show_error(text("error", "open_media_failed", name=name,
                            reason=str(exc)))
            return
        self.media_info_state.clear()
        self.media_info_state.update({
            "kind": "media",
            "kwargs": {"name": name, "width": self.player.width,
                       "height": self.player.height, "fps": self.player.fps}})
        self._refresh_media_info()
        self.ui.timeLabel.setText(self._video_time_text(0))
        self.ui.statusBar.showMessage(text("ui", "status_loaded", name=name))
        self._refresh_play_button()

    def _import_paths(self, paths):
        """把一组文件放进素材库，File > Import 与拖进窗口共用。返回放入的文件数。

        English: Put a group of files into the asset library, shared by File > Import and the
        drop onto the window. Returns how many went in.
        """
        added = 0
        for path in paths:
            name = os.path.basename(path)
            thumb, duration_ms, reason = self._probe_media(path)
            if duration_ms <= 0 and (thumb is None or thumb.isNull()):
                self.show_error(text("error", "import_media_failed", name=name,
                                reason=reason or "?"))
                continue
            self._ensure_asset_item(name, path, thumb)
            added += 1
        if added:
            self.ui.assetsMediaList.setCurrentRow(self.ui.assetsMediaList.count() - 1)
        return added

    def _asset_menu_for(self, item):
        """给一条素材建右键菜单，不调用 exec，测试可以直接拿菜单检查菜单项与触发。

        English: Build the context menu for one asset without calling exec, so tests can grab
        the menu directly and check its items and triggers.
        """
        path = item.data(Qt.UserRole)
        if not path:
            return None
        menu = QMenu(self.window)

        def add_to_timeline():
            _ignore_thumb, duration_ms, reason = self._probe_media(path)
            if duration_ms <= 0:
                self.show_error(text("error", "import_media_failed",
                                name=os.path.basename(path), reason=reason or "?"))
                return
            self._append_clip(os.path.basename(path), path, duration_ms)

        def reveal():
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))

        def remove_from_list():
            row = self.ui.assetsMediaList.row(item)
            if row >= 0:
                self.ui.assetsMediaList.takeItem(row)

        menu.addAction(text("menu", "asset_to_timeline"), add_to_timeline)
        menu.addAction(text("menu", "asset_remove_selected"),
                       self.ui.assetsMediaList.remove_selected)
        menu.addAction(text("menu", "asset_preview"), lambda: self.open_media(item))
        menu.addAction(text("menu", "asset_reveal"), reveal)
        menu.addSeparator()
        menu.addAction(text("menu", "asset_remove"), remove_from_list)
        return menu

    def _on_assets_removed(self, paths):
        """素材库里删掉了几条。Delete 键与右键菜单里的从素材库移走都走这里。

        English: A few entries were removed from the asset library. The Delete key and the
        remove-from-asset-library context action both come through here.
        """
        self.ui.statusBar.showMessage(text("ui", "status_assets_removed",
                                           count=len(paths)))

    def _asset_menu_at(self, position):
        """按点击位置建素材菜单，不调用 exec，测试可以直接拿到 QMenu 检查。

        点在素材上给出该条的菜单，点在空白处给出导入媒体一项。

        English: Build the asset menu at the clicked position without calling exec, so tests
        can grab the QMenu directly and check it.

        Clicking an asset gives that asset's menu; clicking empty space gives the Import
        media entry.
        """
        item = self.ui.assetsMediaList.itemAt(position)
        menu = self._asset_menu_for(item) if item is not None else None
        if menu is None:
            menu = QMenu(self.window)
            menu.addAction(text("menu", "asset_import"), self.import_media)
        return menu

    def _asset_context_menu(self, position):
        menu = self._asset_menu_at(position)
        if menu is not None:
            menu.exec(self.ui.assetsMediaList.viewport().mapToGlobal(position))

    def _refresh_play_button(self):
        playing = self.play_timer.isActive() or self.player.is_playing
        self.ui.playButton.setText(u"||" if playing else u"\u25b6")

    def _show_playhead(self):
        ms = self.timeline.playhead_ms()
        self.ui.timeLabel.setText(self._fmt_time(ms))
        self._refresh_preview(ms)

    def _sync_play_interval(self):
        fps = self.timeline.fps if self.timeline.fps > 0 else 30.0
        speed = max(1, int(self.play_state["speed"]))
        self.play_timer.setInterval(max(1, int(round(1000.0 / fps / speed))))

    def _thumbnail_for(self, source, at_ms, width, height):
        """时间线要缩略图时调用：解出素材在 `at_ms` 的那一帧，缩成 width × height 后返回。

        English: Called when the timeline wants a thumbnail: decode the frame of the asset
        at `at_ms` and return it scaled to width x height.
        """
        if not source or width <= 0 or height <= 0:
            return None
        if not hasattr(self, "_thumbnail_memo"):
            self._thumbnail_memo = {}
        key = (source, int(round(at_ms / 500.0)), int(width), int(height))
        if key in self._thumbnail_memo:
            return self._thumbnail_memo[key]
        decoder = None
        source_width = 0
        source_height = 0
        rgb = None
        try:
            decoder = self.FFmpegDecoder()
            decoder.open(source)
            source_width, source_height = decoder.width, decoder.height
            total = int(decoder.duration_ms)
            decoder.seek(max(0, min(int(at_ms), max(0, total - 1))))
            _pts, rgb = decoder.next_frame()
        except (OSError, self.DecoderError) as exc:
            log.warning("Thumbnail failed (%s): %s", source, exc)
            rgb = None
        finally:
            if decoder is not None:
                decoder.close()
        pixmap = None
        if rgb is not None and source_width > 0 and source_height > 0:
            image = QImage(rgb, source_width, source_height, source_width * 3,
                           QImage.Format_RGB888)
            if not image.isNull():
                pixmap = QPixmap.fromImage(image).scaled(
                    int(width), int(height), Qt.KeepAspectRatioByExpanding,
                    Qt.SmoothTransformation)
        if len(self._thumbnail_memo) > 512:
            self._thumbnail_memo.clear()
        self._thumbnail_memo[key] = pixmap
        return pixmap

    def _audio_playback(self):
        if self.audio_state["playback"] is None:
            from Window.audio_playback import AudioPlayback
            self.audio_state["playback"] = AudioPlayback(
                lambda start_ms, frames: self.audio_track.samples(
                    self.timeline.model, start_ms, frames),
                parent=self.window)
        return self.audio_state["playback"]

    def _stop_playback(self):
        if self.play_timer.isActive():
            self.play_timer.stop()
        if self.audio_state["playback"] is not None:
            self.audio_state["playback"].stop()
        self.play_state["direction"] = 1
        self.play_state["speed"] = 1
        log.debug("Playback stopped")
        self._refresh_play_button()

    def _advance_playhead(self):
        """每帧推进一格播放头：到工作区边界绕回（循环预览），到片尾或片头则停止。

        有了 J/K/L 之后这一步要认方向与倍速：正放加一步，倒放减一步，倍速同时放大步长与
        定时器间隔。倒放也在工作区内循环，与 AE、Vegas 的循环预览一致。
        回绕时要把音频移到新位置，否则声音会从旧位置继续播。

        English: Advance the playhead one step per frame: wrap around at the work area edges
        (loop preview), and stop at the end or the start of the timeline.

        With J/K/L this step also respects direction and speed: add one step when playing
        forward, subtract one when playing backward, and the speed multiplies both the step
        and the timer interval. Backward playback loops inside the work area too, as in the
        AE and Vegas loop previews. On wrap the audio has to move to the new position,
        otherwise the sound keeps playing from the old spot.
        """
        frame_ms = self.timeline._frame_ms() * max(1, int(self.play_state["speed"]))
        direction = self.play_state["direction"]
        current = self.timeline.playhead_ms()
        nxt = current + frame_ms * direction
        wrapped = False
        work = self.timeline.work_area()
        if work is not None:
            if direction > 0 and nxt >= work[1] - 1e-6:
                nxt = work[0]                  # 正放：到工作区尾绕回头 / forward: at the work area end, wrap to the start
                wrapped = True
            elif direction < 0 and nxt <= work[0] + 1e-6:
                nxt = work[1]                  # 倒放：到工作区头绕回尾 / backward: at the work area start, wrap to the end
                wrapped = True
        if nxt > self.timeline.model.duration_ms + 1e-6:
            self.timeline._jump_playhead(self.timeline.model.duration_ms)
            self._stop_playback()
            return
        if nxt < -1e-6:
            self.timeline._jump_playhead(0.0)
            self._stop_playback()
            return
        if wrapped and self.audio_state["playback"] is not None:
            self.audio_state["playback"].set_position(max(0.0, nxt))
        self.timeline.set_playhead(max(0.0, nxt))
        self._show_playhead()

    def _start_playback(self, direction=1, speed=1):
        if self.player.is_playing:
            self.player.pause()                     # 时间线播放与单素材预览不同时运行 / timeline playback and single-asset preview do not run at the same time
        self.play_state["direction"] = 1 if direction >= 0 else -1
        self.play_state["speed"] = max(1, int(speed))
        self._sync_play_interval()
        self.play_timer.start()
        # 只有正放且为 1 倍速时才出声。倒放与倍速时音频跟不上，也不应硬凑，改为静音播放。
        # Sound plays only for forward playback at 1x speed. On backward or fast playback the
        # audio cannot keep up and should not be forced to, so playback is muted.
        if self.play_state["direction"] > 0 and self.play_state["speed"] == 1:
            self._audio_playback().start(self.timeline.playhead_ms())
        elif self.audio_state["playback"] is not None:
            self.audio_state["playback"].stop()
        log.info("Playback: %s, %dx speed, from %.0f ms", "forward" if self.play_state["direction"] > 0
                 else "reverse", self.play_state["speed"], self.timeline.playhead_ms())
        self._refresh_play_button()

    def _shuttle(self, direction):
        """J/K/L：0 停止；同方向连按加速，1、2、4、8 倍；换方向则从 1 倍重新开始。

        English: J/K/L: 0 stops; pressing again in the same direction speeds up through
        1, 2, 4, 8; switching direction starts over at 1x.
        """
        if direction == 0:
            self._stop_playback()
            return
        if self.play_timer.isActive() and self.play_state["direction"] == direction:
            self._start_playback(direction, min(8, int(self.play_state["speed"]) * 2))
        else:
            self._start_playback(direction, 1)

    def _toggle_playback(self):
        if self.play_timer.isActive():
            self._stop_playback()
        else:
            self._start_playback()

    def _step_frame(self, delta):
        """上一帧与下一帧：按整帧移动播放头并刷新预览，用于逐帧对照。

        English: Previous frame and next frame: move the playhead by whole frames and refresh
        the preview, for frame-by-frame comparison.
        """
        self._stop_playback()
        self.timeline._jump_playhead(self.timeline.playhead_ms() + delta * self.timeline._frame_ms())
        self._show_playhead()

    def _auto_titled_tracks(self):
        """还挂着默认名的轨道下标。用户改过名的轨道不在其中：切换语言不能覆盖手改的名字。

        English: Indices of tracks that still carry their default name. Tracks the user
        renamed are not in the list: a language switch must not overwrite a hand-typed name.
        """
        model = self.timeline.model
        return [index for index in range(model.track_count)
                if model.track(index).title == TimelineModel.default_track_title(index + 1)]

    def apply_language(self, tag):
        """切换语言并立刻重画界面文字，切换后不留旧语言的残字。

        `retranslateUi` 只覆盖生成文件里用 `QCoreApplication.translate(...)` 的那批控件。
        代码自己设过的文案它管不到：设置菜单项、默认轨道名、属性面板那行、播放按钮字形，
        所以这里按当前状态逐个重算。

        English: Switch the language and repaint the UI text at once, leaving no leftovers of
        the old language.

        `retranslateUi` only covers the widgets that use `QCoreApplication.translate(...)` in
        the generated file. Strings the code set itself are outside its reach: the settings
        menu item, default track names, that properties-panel line, the play button glyph. So
        each of them is recomputed here from the current state.
        """
        previous = current_language()
        auto_tracks = self._auto_titled_tracks()   # 必须在切换前按旧语言算出来 / must be computed from the old language before switching
        applied = install_language(self.app, tag)
        self.ui.retranslateUi(self.window)
        for index in auto_tracks:
            self.timeline.set_track_title(index, TimelineModel.default_track_title(index + 1))
        self.timeline._invalidate()                            # 标尺上的帧号与时间码也取自 .lang / the frame numbers and timecodes on the ruler come from .lang too
        self.settings_action.setText(text("ui", "settings"))   # File 菜单里的设置动作 / the Settings action in the File menu
        self._refresh_play_button()
        self._refresh_media_info()
        self.ui.timeLabel.setText(self._fmt_time(self.timeline.playhead_ms()))
        self._rebuild_recent_menu()                            # 空列表那一条也要跟着换语言 / the empty-list entry has to follow the language too
        if previous != applied:
            log.info("Language changed: %s -> %s", previous, applied)
        self.ui.statusBar.showMessage(text("ui", "status_language_changed",
                                      name=read_lang(LANGUAGE_DIR / (applied + ".lang")).name))
        return applied

    def settings_values(self):
        """当前设置快照（对话框打开时用它填初值，与 settings.toml 的分段同形）。

        English: A snapshot of the current settings (used to fill the dialog's initial values
        when it opens, shaped like the sections of settings.toml).
        """
        return {
            "ui": {"language": current_language()},
            "timeline": {"position": self.timeline.time_display(),
                         "snap": self.timeline.snap_enabled(),
                         "clip_style": self.timeline.clip_style(),
                         "show_waveform": self.timeline.show_waveform()},
            "export": dict(self.export_settings),
        }

    def apply_settings(self, values):
        """把对话框选的值应用到界面并写盘，返回实际生效的语言标签。

        English: Apply the values picked in the dialog to the UI and write them to disk;
        returns the language tag that is actually in effect.
        """
        app_settings.set_values("timeline", values["timeline"])
        app_settings.set_values("export", values["export"])
        self.export_settings.update(values["export"])
        self.timeline.set_snap_enabled(bool(values["timeline"]["snap"]))
        self.timeline.set_time_display(values["timeline"]["position"])
        self.timeline.set_clip_style(values["timeline"].get("clip_style", "plain"))
        self.timeline.set_show_waveform(bool(values["timeline"].get("show_waveform", True)))
        chosen = values["ui"]["language"]
        app_settings.write_language(chosen)
        log.info("Settings saved: timeline=%s, export=%s", values["timeline"], values["export"])
        return self.apply_language(chosen)

    def open_settings(self):
        """File > Settings：一个对话框同时管理语言、时间线与导出。

        English: File > Settings: one dialog covers language, timeline and export.
        """
        from Window.dialogs.settings_dialog import SettingsDialog   # 用到了才 import（省启动时间） / imported only when used (saves startup time)
        dialog = SettingsDialog(self.settings_values(), self.window)
        if dialog.exec() != QDialog.Accepted:
            return False
        values = dialog.values()
        before = current_language()
        self.apply_settings(values)
        if values["ui"]["language"] == before:
            self.ui.statusBar.showMessage(text("settings", "applied"))
        return True

    # File > New：新建工程与新建工作区。
    # File > New: new project and new workspace.
    TRACKS_PER_NEW_PROJECT = 10
    NEW_PROJECT_FPS = 30.0
    # 工程后缀是 .bkmpj。内部仍是 TOML 文本，只换了扩展名。
    # The project suffix is .bkmpj. The content is still TOML text; only the extension
    # changed.
    NEW_PROJECT_SUFFIX = ".bkmpj"
    NEW_PROJECT_FILENAME = "project.bkmpj"
    MEDIA_FOLDER_NAME = "media"

    def new_project(self, options=None):
        """清空时间线，回到空白工程。`options` 可以带画布宽高、帧率与质量。

        撤销栈一并清掉：新工程不应能撤销回上一个工程。

        English: Clear the timeline and go back to a blank project. `options` may carry the
        canvas width and height, the frame rate and the quality.

        The undo stack is cleared along with it: a new project should not be able to undo
        back into the previous project.
        """
        options = options or {}
        model = self.timeline.model
        for track_index in range(model.track_count):
            for clip in list(model.track(track_index).clips):
                model.remove_clip(track_index, clip)
        model.set_markers([])
        model.set_fps(float(options.get("fps", self.NEW_PROJECT_FPS)))
        model.set_canvas(int(options.get("width", 1280)),
                         int(options.get("height", 720)))
        model.set_quality(options.get("video_quality", 50),
                          options.get("audio_bitrate", 128000))
        model.ensure_track_count(self.TRACKS_PER_NEW_PROJECT)
        self.timeline.clear_work_area()
        self.timeline.clear_selection()
        self.timeline.set_playhead(0.0)
        self.timeline.history.clear()
        self._fit_duration()
        self.project_state["path"] = None
        log.info("New project: %sx%s @ %s fps, %d tracks", model.width, model.height,
                 model.fps, model.track_count)
        self.ui.statusBar.showMessage(text("ui", "status_new_project"))
        return True

    def new_workspace(self, location, name, options=None):
        """在 `location` 下建 `name` 文件夹（含 `media/`），作为新的工作区。

        工程与素材都放在这个文件夹里。工程里存的素材路径相对工程目录，见
        `project_file.store_path`。建好后写入一份空白工程，文件夹不会是空的。

        English: Create the `name` folder (with `media/`) under `location` and treat it as a
        new workspace.

        Projects and media both live in this folder. The media paths stored in a project are
        relative to the project directory, see `project_file.store_path`. After creating it, a
        blank project is written in as well, so the folder is not empty.
        """
        import project_file
        root = Path(location) / name
        try:
            (root / self.MEDIA_FOLDER_NAME).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.show_error(text("error", "new_workspace_failed", reason=str(exc)))
            return None
        self.workspace_state["root"] = str(root)
        self.new_project(options)
        path = str(root / self.NEW_PROJECT_FILENAME)
        try:
            project_file.write_project(path, self.timeline.model)
        except OSError as exc:
            self.show_error(text("error", "new_workspace_failed", reason=str(exc)))
            return None
        self.project_state["path"] = path
        log.info("New workspace: %s (project %s)", root, os.path.basename(path))
        self.ui.statusBar.showMessage(text("ui", "status_new_workspace", name=name))
        return root

    def open_new(self):
        """File > New：弹出对话框，选择新建工程或新建工作区。

        English: File > New: open a dialog to choose between new project and new workspace.
        """
        from Window.dialogs.new_dialog import NewDialog   # 用到了才 import / imported only when used
        model = self.timeline.model
        dialog = NewDialog(self.workspace_state["root"], self.window, defaults={
            "width": model.width, "height": model.height, "fps": model.fps,
            "video_quality": model.video_quality,
            "audio_bitrate": model.audio_bitrate})
        if dialog.exec() != QDialog.Accepted:
            return False
        values = dialog.values()
        if values["mode"] == "workspace":
            if not values["location"] or not os.path.isdir(values["location"]):
                self.show_error(text("error", "new_no_location"))
                return False
            if self.new_workspace(values["location"], values["name"], values) is None:
                return False
        else:
            self.new_project(values)
        return True

    def _rebuild_recent_menu(self):
        """重建 File > 最近打开：没有记录时给一条空项；有记录时最多 10 条，最近的排最前。

        列表里没有默认的 "1" 一条；满 10 条时替换最旧的一条；点开过的工程下次排到最前。
        菜单每次重建，条目跟着 settings.toml 里的 `[recent] projects` 走。

        English: Rebuild File > Recent: a single empty entry when there is nothing, otherwise
        at most 10 entries with the most recent first.

        There is no default "1" entry; when 10 entries are full the oldest one is replaced;
        a project that was opened goes to the top next time.
        The menu is rebuilt on every call, and the entries follow `[recent] projects` in
        settings.toml.
        """
        menu = self.ui.recentProjectsMenu
        menu.clear()
        paths = app_settings.read_recent_projects()
        if not paths:
            empty = menu.addAction(text("ui", "recent_empty"))
            empty.setEnabled(False)
            return
        for path in paths:
            action = menu.addAction(os.path.basename(path) or path)
            action.setToolTip(path)
            action.setStatusTip(path)
            action.triggered.connect(
                lambda checked=False, target=path: self.open_project(target))

    def _remember_recent_project(self, path):
        """把 `path` 记进最近列表（置顶、去重、封顶 10 条）并重建菜单。

        English: Remember `path` in the recent list (move to top, dedupe, cap at 10) and
        rebuild the menu.
        """
        if not path:
            return
        app_settings.remember_recent_project(path)
        self._rebuild_recent_menu()

    def save_project(self, save_as=False):
        """把时间线写成 TOML 工程。写盘是原子的；失败时给出可读的提示。

        English: Write the timeline as a TOML project. The write to disk is atomic, and
        failures get a readable message.
        """
        path = self.project_state["path"]
        if save_as or not path:
            path, _ = QFileDialog.getSaveFileName(
                self.window, text("dialog", "save_project"), "",
                text("dialog", "filter_project"))
            if not path:
                return False
            if not path.lower().endswith(self.NEW_PROJECT_SUFFIX):
                path += self.NEW_PROJECT_SUFFIX   # 没写后缀就补 .bkmpj / no suffix typed, so append .bkmpj
        import project_file          # 用到了才 import（省启动时间） / imported only when used (saves startup time)
        try:
            project_file.write_project(path, self.timeline.model)
        except OSError as exc:
            self.show_error(text("error", "save_project_failed", reason=str(exc)))
            return False
        self.project_state["path"] = path
        self._remember_recent_project(path)
        log.info("Project saved: %s", path)
        self.ui.statusBar.showMessage(
            text("ui", "status_saved", name=os.path.basename(path)))
        return True

    def save_project_as(self):
        return self.save_project(True)

    def open_project(self, path=None):
        """读工程并装进时间线。读入容错在 project_file 里实现。

        `path` 给定时直接读那个文件，File > 最近打开走这条路；否则弹出选择框。
        工程文件仍是 TOML 文本，只是后缀为 .bkmpj。

        English: Read a project and load it into the timeline. Read tolerance is implemented
        in project_file.

        When `path` is given, that file is read directly, which is the route File > Recent
        takes; otherwise a file chooser is shown.
        The project file is still TOML text; only the suffix is .bkmpj.
        """
        if not isinstance(path, str) or not path:
            path, _ = QFileDialog.getOpenFileName(
                self.window, text("dialog", "open_project"), "",
                text("dialog", "filter_project"))
        if not path:
            return False
        import project_file          # 同上 / same as above
        try:
            data = project_file.read_project(path)
        except project_file.ProjectReadError as exc:
            self.show_error(text("error", "open_project_failed", reason=str(exc)))
            return False
        project_file.apply_project(self.timeline.model, data)
        self.project_state["path"] = path
        self._remember_recent_project(path)
        log.info("Project opened: %s (%d clips)", path,
                 sum(len(self.timeline.model.track(i).clips)
                     for i in range(self.timeline.model.track_count)))
        self._refresh_preview()
        self.ui.statusBar.showMessage(
            text("ui", "status_opened", name=os.path.basename(path)))
        return True

    def request_cancel(self):
        """点了取消就立刻置标记，后台线程在下一帧停止。

        English: Pressing cancel sets the flag at once, and the background thread stops on
        its next frame.
        """
        self.export_state["cancel"] = True
        log.info("User cancelled: waiting for the worker to stop")
        self.ui.statusBar.showMessage(text("dialog", "export_cancelling"))

    def _export_progress(self, progress):
        """主线程定时查看后台进度。跨线程只传普通数据，不碰界面对象。

        取消相关的三个坑，症状是无法取消、取消之后窗口又弹出来：
          · QProgressDialog 的 autoClose 与 autoReset 默认为真：进度到最大值时它自己调
            reset()，而 reset() 会发 canceled()，导出完成因此被当成取消；
          · 点了取消后对话框被隐藏，可轮询继续调 setValue() 又把它**弹回来**；
          · 不能只靠 canceled 信号：`QProgressDialog.cancel()` 并不发它，
            所以每轮都查 `wasCanceled()`，那是 Qt 的权威状态。
        进度窗口是标准 QProgressDialog：一行文字、进度条、取消按钮。
        三条规矩照旧：每轮先查 wasCanceled()；取消后只换提示文字，不再改进度值；
        线程收尾后统一关窗。

        English: The main thread polls the background progress on a timer. Only plain data
        crosses threads; no UI objects are touched.

        Three cancel traps, whose symptom is that cancel does not work and the window pops
        back up after cancelling:
          - QProgressDialog has autoClose and autoReset on by default: when the progress
            reaches the maximum it calls reset() on its own, and reset() emits canceled(), so
            export finished is taken for cancelling;
          - after cancel is pressed the dialog is hidden, but the polling keeps calling
            setValue() and **pops it back up**;
          - the canceled signal alone cannot be relied on: calling
            `QProgressDialog.cancel()` does not emit it, so `wasCanceled()` -- Qt's
            authoritative state -- is checked every round.
        The progress window is a standard QProgressDialog: one line of text, a progress bar, a
        cancel button.
        The same three rules apply: check wasCanceled() first every round; after cancelling
        only the hint text changes and the progress value is left alone; the window is closed
        once when the thread finishes.
        """
        if self.export_state["running"]:
            if progress.wasCanceled() and not self.export_state["cancel"]:
                self.request_cancel()
            if self.export_state["cancel"]:
                progress.setLabelText(text("dialog", "export_cancelling"))
            else:
                total = max(1, self.export_state["total"])
                progress.setMaximum(total)
                progress.setValue(min(self.export_state["done"], total))
                progress.setLabelText(text("dialog", "export_progress",
                                           done=self.export_state["done"], total=total))
            QTimer.singleShot(100, lambda: self._export_progress(progress))
            return
        progress.close()
        error = self.export_state["error"]
        if error is None:
            result = self.export_state["result"] or {}
            log.info("Export finished: %s (%s frames)", result.get("output", "?"),
                     result.get("frames", 0))
            self.ui.statusBar.showMessage(text(
                "ui", "status_exported", name=os.path.basename(result.get("output", "")),
                frames=result.get("frames", 0)))
        elif error[0] == "cancel":
            log.info("Export cancelled")
            self.ui.statusBar.showMessage(text("ui", "status_export_cancelled"))
        else:
            log.error("Export failed: %s", error[1])
            self.show_error(text("error", "export_failed", reason=error[1]))

    def export_media(self):
        """File > Export：先打开导出设置窗口 `render.ui`，再按它给出的参数导出。

        English: File > Export: first show the export settings window `render.ui`, then
        export with the parameters it gives.
        """
        if self.export_state["running"]:
            log.info("Export already running: ignoring this request")
            return
        model = self.timeline.model
        default_width, default_height = model.width, model.height
        from Window.dialogs.render_dialog import RenderDialog   # 用到了才 import / imported only when used
        dialog = RenderDialog({
            "path": "", "width": default_width, "height": default_height,
            "fps": model.fps, "quality": model.video_quality,
            "video_codec": self.export_settings["video_codec"],
            "write_audio": self.export_settings["write_audio"],
        }, self.window,
            estimate=lambda fps: self.export_module.content_range(
                self.timeline.model, fps))
        if dialog.exec() != QDialog.Accepted:
            return
        try:
            options = dialog.values()
        except ValueError as exc:
            self.show_error(str(exc))
            return
        if not options["path"]:
            return
        path = options["path"]
        log.info("Export started: %s (%sx%s @ %s fps, quality %s, codec %s)", path,
                 options["width"], options["height"], options["fps"],
                 options.get("quality"), options.get("video_codec"))
        self.export_state.update({"running": True, "cancel": False, "done": 0,
                             "total": 0, "result": None, "error": None})
        # 进度窗口用 QProgressDialog，不用 process.ui 那一版。
        # The progress window is a QProgressDialog, not the process.ui version.
        progress = QProgressDialog(text("dialog", "export_progress", done=0, total=0),
                                   text("dialog", "cancel"), 0, 0, self.window)
        progress.setWindowTitle(text("dialog", "export_media"))
        progress.setWindowModality(Qt.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)      # 别自己关：关完 reset() 还会发 canceled() / do not close itself: closing calls reset(), which emits canceled()
        progress.setAutoReset(False)      # 别自己重置：否则"跑完"被当成"取消" / do not reset itself: otherwise "finished" is taken for "cancelled"
        progress.show()

        def on_progress(stage, done, total):
            self.export_state["done"] = done
            self.export_state["total"] = total

        def worker():
            try:
                self.export_state["result"] = self.export_module.export_project(
                    self.timeline.model, path, self.renderer,
                    width=options["width"], height=options["height"],
                    fps=options["fps"], quality=options["quality"],
                    audio_bitrate=model.audio_bitrate,
                    should_cancel=lambda: self.export_state["cancel"],
                    on_progress=on_progress,
                    audio=(self.audio_track
                           if options.get("write_audio",
                                          self.export_settings["write_audio"]) else None),
                    codec=self.EXPORT_CODECS.get(options["video_codec"]))
            except self.export_module.ExportCancelled as exc:
                self.export_state["error"] = ("cancel", str(exc))
            except (self.export_module.ExportError, OSError) as exc:
                self.export_state["error"] = ("fail", str(exc))
            finally:
                self.export_state["running"] = False

        import threading                # 用到了才 import（导出时才需要线程） / imported only when used (threads are only needed for export)
        threading.Thread(target=worker, name="bakermovie-export", daemon=True).start()
        self._export_progress(progress)

    def _fit_duration(self):
        """把画布对齐到内容：取 30 秒与最晚片段结束时间中的较大值，内容变短时也收回。

        English: Fit the canvas to the content: the larger of 30 seconds and the end of the
        latest clip; it also shrinks back when the content gets shorter.
        """
        needed = max(self.MIN_DURATION_MS, self.timeline.model.content_end_ms())
        if abs(self.timeline.model.duration_ms - needed) > 1e-6:
            self.timeline.set_duration(needed)

    def _fmt_time(self, ms):
        """时间线播放头读数：按时间线的显示模式格式化，时间码或帧号。

        English: The timeline playhead readout, formatted by the timeline's display mode:
        timecode or frame number.
        """
        return self.timeline.format_position(ms)

    def _show_track_selected(self, index):
        """选中轨道时属性面板显示选中的轨道，文案取自 .lang，切换语言后重算。

        English: When a track is selected, the properties panel shows the selected track; the
        text comes from .lang and is recomputed after a language switch.
        """
        self.media_info_state.clear()
        self.media_info_state.update({"kind": "track", "index": index})
        self._refresh_media_info()

    def _set_dock_visible(self, dock, checked):
        if dock.isVisible() == checked:
            return
        if checked and dock.isFloating():
            dock.setFloating(False)
        dock.setVisible(checked)

    def _sync_view_action(self, action, visible):
        if action.isChecked() != visible:
            action.blockSignals(True)
            action.setChecked(visible)
            action.blockSignals(False)

    def reset_layout(self):
        if self.default_dock_state is not None:
            self.window.restoreState(self.default_dock_state)
        for action, dock in self.view_docks:
            self._sync_view_action(action, dock.isVisible())
        self._apply_dock_sizes()


def build_app(app):
    """建好主窗口并接上所有动作，返回 MainApp，**不进事件循环**，测试也用它。

    `app` 由调用方给出：`run()` 里新建一个，测试里复用同一个。一个进程只能有一个
    QApplication，所以这一步不能由本函数自己建。

    English: Build the main window and hook up every action; returns MainApp, **without
    entering the event loop**, which tests can use too.

    `app` comes from the caller: run() builds one, tests reuse the same one. A process can
    only have one QApplication, so this function cannot build it itself.
    """
    return MainApp(app)


class _NullStream:
    """没有控制台时代替 sys.stdout 的空流：日志照常写完，只是没有人看到。

    编译版默认不带控制台，build_release.bat 里传 `--windows-console-mode=disable`。
    此时 sys.stdout 为 None，直接把 None 交给 StreamHandler 会报 OSError。

    English: An empty stream that stands in for sys.stdout when there is no console: logging
    runs to completion, it is only that nobody sees it.

    A compiled build has no console by default; build_release.bat passes
    `--windows-console-mode=disable`. Then sys.stdout is None, and handing None straight to a
    StreamHandler raises OSError.
    """

    def write(self, message):
        return len(message)

    def flush(self):
        pass


def _attach_console():
    """给编译版打开控制台并接管 stdout/stderr，供 `-debug` 使用。

    打包出来的 windowed exe 没有控制台。AllocConsole 现开一个黑窗口，AttachConsole(-1)
    复用启动它的终端。之后把 stdout/stderr 指到 CONOUT$，并把控制台代码页切到 UTF-8，
    中文日志才不会写成乱码。

    English: Open a console for the compiled build and take over stdout/stderr, for `-debug`
    use.

    The packaged windowed exe has no console. AllocConsole opens a black window on the spot,
    and AttachConsole(-1) reuses the terminal that launched it. After that stdout/stderr
    point at CONOUT$ and the console code page is switched to UTF-8, so Chinese log lines do
    not come out garbled.
    """
    if os.name != "nt":
        return False
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        if not kernel32.AllocConsole():
            kernel32.AttachConsole(-1)
        kernel32.SetConsoleOutputCP(65001)
        stream = open("CONOUT$", "w", encoding="utf-8", errors="replace",
                      buffering=1)
    except (OSError, AttributeError):
        return False
    sys.stdout = stream
    sys.stderr = stream
    return True


def _setup_logging(debug=False):
    """日志挂到控制台：平时 INFO，`-debug` 时 DEBUG（含每一帧这类细节）。

    English: Attach logging to the console: INFO normally, DEBUG with `-debug` (including
    per-frame level detail).
    """
    level = logging.DEBUG if debug else logging.INFO
    stream = sys.stdout if sys.stdout is not None else _NullStream()
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter(
        "%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%H:%M:%S"))
    root.addHandler(handler)
    root.setLevel(level)


def run(argv=None):
    """入口：装日志，建 QApplication，调 build_app，进事件循环；Ctrl+C 正常退出。

    传 `-debug` 或 `--debug` 时，编译版现开一个控制台窗口，日志级别降到 DEBUG。
    源码版本就有控制台，所以只调级别。该参数不传给 Qt，以免被当成 Qt 自己的选项。

    English: Entry point: set up logging, build the QApplication, call build_app, enter the
    event loop; Ctrl+C exits cleanly.

    With `-debug` or `--debug`, a compiled build opens a console window and the log level
    drops to DEBUG. A source run already has a console, so only the level changes. The flag
    is not passed to Qt, so it is not taken for one of Qt's own options.
    """
    arguments = list(argv if argv is not None else sys.argv)
    debug = any(item in ("-debug", "--debug") for item in arguments[1:])
    arguments = [item for item in arguments if item not in ("-debug", "--debug")]
    if debug and sys.stdout is None:
        _attach_console()
    _setup_logging(debug)
    log.info("BakerMovie starting; app root %s, debug=%s, Python %s", APP_ROOT, debug,
             sys.version.split()[0])
    app = QApplication(arguments)
    build_app(app)
    try:
        return app.exec()
    except KeyboardInterrupt:
        return 0
