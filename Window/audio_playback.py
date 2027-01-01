# -*- coding: utf-8 -*-

import logging

from PySide6.QtCore import QObject, QTimer
from PySide6.QtMultimedia import QAudioFormat, QAudioSink, QMediaDevices

log = logging.getLogger(__name__)


class AudioPlayback(QObject):
    """把 `source(start_ms, frames)` 产出的 PCM 推给 QAudioSink（推模式 + 定时补充数据）。

    使用推模式而非 QIODevice 拉模式：数据来自时间线求值，必须按当前播放头计算，
    主动推送更容易控制「从何处开始、到何处停止」；Qt 一侧只需检查 `bytesFree()` 是否充足。

    English: Pushes the PCM produced by `source(start_ms, frames)` into a QAudioSink
    (push mode + a timer that tops up the data).

    Push mode rather than the QIODevice pull mode: our data comes from evaluating the
    timeline (it has to be computed from the current playhead), so feeding it actively
    gives better control over "where to start, where to stop"; the Qt side only has to
    check whether `bytesFree()` is enough.
    """

    RATE = 48000
    CHANNELS = 2
    BYTES_PER_FRAME = 4          # 16 位 × 2 声道 / 16-bit x 2 channels
    CHUNK_MS = 200               # 每次推送 0.2 秒（约 19 KB）：碎片少，延迟也低 / Feed 0.2 seconds at a time (about 19 KB): fewer fragments, low latency
    BUFFER_SECONDS = 0.6         # 缓冲目标长度 / Target buffer length
    FEED_INTERVAL_MS = 40        # 每 40 ms 检查一次缓冲是否需要补充 / Check every 40 ms whether more data is needed

    def __init__(self, source, parent=None, rate=RATE, channels=CHANNELS,
                 device_provider=None):
        super().__init__(parent)
        self._source = source
        self._rate = int(rate)
        self._channels = int(channels)
        self._bytes_per_frame = 2 * self._channels
        self._device_provider = device_provider or QMediaDevices.defaultAudioOutput
        self._sink = None
        self._io = None                # Qt 6 推模式：`sink.start()` 返回的可写 QIODevice / Qt 6 push mode: the writable QIODevice returned by `sink.start()`
        self._available = None
        self._position_ms = 0.0        # 下一段待推送的音频位置，不是已播放位置 / Audio position for the next chunk (not the position already played)
        self._timer = QTimer(self)
        self._timer.setInterval(self.FEED_INTERVAL_MS)
        self._timer.timeout.connect(self._feed)

    # ------------------------------------------------------------ 设备
    # ------------------------------------------------------------ Device

    def _format(self):
        fmt = QAudioFormat()
        fmt.setSampleRate(self._rate)
        fmt.setChannelCount(self._channels)
        fmt.setSampleFormat(QAudioFormat.SampleFormat.Int16)
        return fmt

    def is_available(self):
        """是否存在可用的音频输出；没有时为无声预览，不报错。

        English: Whether there is a usable audio output (if not, the preview is silent and
        no error is raised).
        """
        if self._available is None:
            device = self._device_provider()
            ok = device is not None and not device.isNull() \
                and device.isFormatSupported(self._format())
            self._available = bool(ok)
            if not self._available:
                log.info("No audio output device available: preview playback stays silent")
        return self._available

    def _ensure_sink(self):
        if self._sink is None:
            device = self._device_provider()
            self._sink = QAudioSink(device, self._format(), self)
            self._sink.setBufferSize(
                int(self._rate * self._bytes_per_frame * self.BUFFER_SECONDS))
        return self._sink

    # ------------------------------------------------------------ 播放控制
    # ------------------------------------------------------------ Playback control

    def start(self, from_ms):
        """从 `from_ms` 开始播放，返回是否真正出声。

        Qt 6 的推模式需要注意：`QAudioSink.start()` 返回一个可写的 QIODevice，数据要写入它；
        Qt 6 中不存在 `sink.write(...)` 这种直接写法。

        English: Start playing from `from_ms` (returns whether sound really comes out).

        Watch out for the Qt 6 push mode: `QAudioSink.start()` returns a writable
        QIODevice and the data has to be written into it; calling `sink.write(...)`
        directly does not exist in Qt 6.
        """
        if not self.is_available():
            return False
        sink = self._ensure_sink()
        sink.stop()
        self._position_ms = max(0.0, float(from_ms))
        self._io = sink.start()
        if self._io is None:                   # 设备被占用或不可用 / Device was taken over or is unavailable
            log.info("Audio device could not be opened: preview stays silent")
            return False
        self._timer.start()
        self._feed()
        return True

    def stop(self):
        self._timer.stop()
        if self._sink is not None:
            self._sink.stop()
        self._io = None
        return True

    def is_playing(self):
        return self._timer.isActive()

    def set_position(self, ms):
        """播放头被移动时调用（工作区回绕 / 单步 / 变速）：未播放则记录位置，播放中则重开一段。

        English: The playhead was moved (work area wrap / single step / speed change): when
        not playing, remember the position; when playing, restart a segment.
        """
        if self.is_playing():
            return self.start(ms)
        self._position_ms = max(0.0, float(ms))
        return False

    def close(self):
        self.stop()
        if self._sink is not None:
            self._sink.deleteLater()
            self._sink = None
        self._io = None
        return True

    # ------------------------------------------------------------ 喂数据
    # ------------------------------------------------------------ Feeding data

    def _chunk_frames(self):
        return max(1, int(self._rate * self.CHUNK_MS / 1000.0))

    def _feed(self):
        """检查缓冲余量，有空间就补一块；取不到数据（时间线尽头）时停止补充。

        English: Check how much buffer is left and top it up when there is room; when no
        more data can be produced (end of the timeline), stop topping up.
        """
        if self._sink is None or self._io is None:
            return 0
        frames = self._chunk_frames()
        chunk_bytes = frames * self._bytes_per_frame
        written = 0
        try:
            free = self._sink.bytesFree()
            while free >= chunk_bytes:
                pcm = self._source(self._position_ms, frames)
                if not pcm:
                    break
                self._io.write(pcm)
                got_frames = len(pcm) // self._bytes_per_frame
                self._position_ms += got_frames * 1000.0 / self._rate
                written += got_frames
                free = self._sink.bytesFree()
        except Exception as exc:               # 声卡中途断开或驱动报错：停止推送，不让进程崩溃 / Sound card unplugged or driver error mid-way: stop, do not crash
            log.warning("Audio output failed, this preview falls back to silent: %s", exc)
            self.stop()
        return written
