# -*- coding: utf-8 -*-

import ctypes
import logging
import os

from PySide6.QtCore import QObject, QTimer, Signal

log = logging.getLogger(__name__)

_LIB_CACHE = {}
_DLL_DIR_HANDLES = {}


def _load_library(dll_dir=None):
    """加载 bmk_ffmpeg.dll。DLL 目录与 ctypes.CDLL 都只建一次，之后复用。

    以前每新建一个解码器或音频读取器，都要先调 `os.add_dll_directory()` 再调 `CDLL()`。
    前者的 handle 必须保留，丢掉就泄漏；反复调用还会报
    `[WinError 206] 文件名或扩展名太长`，生成缩略图时实测出现过。

    English: Load bmk_ffmpeg.dll. The DLL directory and the ctypes.CDLL are both created
    once and then reused.

    Previously every new decoder or audio reader called `os.add_dll_directory()` and then
    `CDLL()` again. The handle from the former has to be kept, or it leaks; repeated calls
    also raised `[WinError 206] filename or extension too long`, observed while building
    thumbnails.
    """
    base = dll_dir or os.path.dirname(os.path.abspath(__file__))
    key = os.path.normcase(os.path.abspath(base))
    lib = _LIB_CACHE.get(key)
    if lib is not None:
        return lib
    bin_dir = os.path.join(base, "bin")
    if (os.path.isdir(bin_dir) and hasattr(os, "add_dll_directory")
            and bin_dir not in _DLL_DIR_HANDLES):
        try:
            _DLL_DIR_HANDLES[bin_dir] = os.add_dll_directory(bin_dir)
        except OSError as exc:
            log.warning("Failed to add DLL directory (%s): %s", bin_dir, exc)
    lib = ctypes.CDLL(os.path.join(base, "bmk_ffmpeg.dll"))
    _LIB_CACHE[key] = lib
    log.debug("Bridge library loaded: %s", os.path.join(base, "bmk_ffmpeg.dll"))
    return lib


class DecoderError(Exception):
    pass


class FFmpegDecoder(object):
    """ctypes bindings for bmk_ffmpeg.dll."""

    def __init__(self, dll_dir=None):
        self._lib = _load_library(dll_dir)

        self._lib.bmk_open.restype = ctypes.c_void_p
        self._lib.bmk_open.argtypes = [ctypes.c_char_p]
        self._lib.bmk_close.restype = None
        self._lib.bmk_close.argtypes = [ctypes.c_void_p]
        self._lib.bmk_width.restype = ctypes.c_int
        self._lib.bmk_width.argtypes = [ctypes.c_void_p]
        self._lib.bmk_height.restype = ctypes.c_int
        self._lib.bmk_height.argtypes = [ctypes.c_void_p]
        self._lib.bmk_fps.restype = ctypes.c_double
        self._lib.bmk_fps.argtypes = [ctypes.c_void_p]
        self._lib.bmk_duration_ms.restype = ctypes.c_longlong
        self._lib.bmk_duration_ms.argtypes = [ctypes.c_void_p]
        self._lib.bmk_last_error.restype = ctypes.c_char_p
        self._lib.bmk_last_error.argtypes = [ctypes.c_void_p]
        self._lib.bmk_seek_ms.restype = ctypes.c_int
        self._lib.bmk_seek_ms.argtypes = [ctypes.c_void_p, ctypes.c_longlong]
        self._lib.bmk_next_frame.restype = ctypes.c_longlong
        self._lib.bmk_next_frame.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ubyte)]
        self._lib.bmk_prev_frame.restype = ctypes.c_longlong
        self._lib.bmk_prev_frame.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ubyte)]

        self._handle = None
        self._buffer = None
        self._width = 0
        self._height = 0

    @property
    def is_open(self):
        return self._handle is not None

    @property
    def width(self):
        return self._width

    @property
    def height(self):
        return self._height

    @property
    def fps(self):
        return self._lib.bmk_fps(self._handle) if self._handle else 0.0

    @property
    def duration_ms(self):
        return self._lib.bmk_duration_ms(self._handle) if self._handle else 0

    def open(self, path):
        self.close()
        if not os.path.exists(path):
            raise DecoderError("file not found: " + path)
        handle = self._lib.bmk_open(os.fsencode(path))
        if not handle:
            raise DecoderError("cannot open video: " + self.last_error())
        self._handle = handle
        self._width = self._lib.bmk_width(handle)
        self._height = self._lib.bmk_height(handle)
        if self._width <= 0 or self._height <= 0:
            self.close()
            raise DecoderError("invalid video size")
        # 缓冲区按需分配，第一次 next_frame 时才建。导出走 next_frame_into() 时使用
        # 调用方的缓冲，这一次分配就省掉了，渲染内存占用因此下降。
        # The buffer is allocated on demand, on the first next_frame. Exporting through
        # next_frame_into() uses the caller's buffer, so this allocation is skipped and
        # render memory use goes down.
        self._buffer = None
        log.debug("Decoder opened: %s (%dx%d)", path, self._width, self._height)
        return True

    def _ensure_buffer(self):
        """第一次需要时才分配整帧缓冲，省掉用不到的分配。

        English: Allocate the whole-frame buffer only when it is first needed, which
        avoids an allocation that may never be used.
        """
        if self._buffer is None:
            self._buffer = (ctypes.c_ubyte * (self._width * self._height * 3))()
        return self._buffer

    def close(self):
        if self._handle is not None:
            self._lib.bmk_close(self._handle)
            self._handle = None
        self._buffer = None
        self._width = 0
        self._height = 0

    def seek(self, ms):
        if self._handle is None:
            return
        if self._lib.bmk_seek_ms(self._handle, int(ms)) < 0:
            raise DecoderError("seek failed: " + self.last_error())

    def next_frame(self):
        """Return (pts_ms, rgb_bytes) or (None, None) at end of file."""
        if self._handle is None:
            return None, None
        buffer = self._ensure_buffer()
        pts = self._lib.bmk_next_frame(self._handle, buffer)
        if pts < 0:
            return None, None
        return int(pts), bytes(buffer)

    def next_frame_into(self, buffer):
        """解一帧，直接写进调用方的 ctypes 缓冲区，零拷贝，导出时用。

        返回 pts（毫秒），到文件尾返回 None。buffer 至少 width*height*3 字节。

        English: Decode one frame straight into the caller's ctypes buffer. Zero copy,
        used when exporting.

        Returns pts in milliseconds; returns None at end of file. The buffer must be at
        least width*height*3 bytes.
        """
        if self._handle is None:
            return None
        pts = self._lib.bmk_next_frame(self._handle, buffer)
        if pts < 0:
            return None
        return int(pts)

    def prev_frame(self):
        """Return (pts_ms, rgb_bytes) or (None, None) on failure."""
        if self._handle is None:
            return None, None
        buffer = self._ensure_buffer()
        pts = self._lib.bmk_prev_frame(self._handle, buffer)
        if pts < 0:
            return None, None
        return int(pts), bytes(buffer)

    def last_error(self):
        if self._handle is None:
            return "decoder not open"
        msg = self._lib.bmk_last_error(self._handle)
        return msg.decode("utf-8", errors="replace") if msg else ""


class VideoPlayer(QObject):
    """Timer-driven playback wrapper around FFmpegDecoder.

    Signals:
        frameReady(bytes, int, int)  rgb data + width + height
        positionChanged(int)         current position in ms
        playbackStarted()
        playbackStopped()
    """

    frameReady = Signal(bytes, int, int)
    positionChanged = Signal(int)
    playbackStarted = Signal()
    playbackStopped = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._decoder = FFmpegDecoder()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._playing = False

    @property
    def is_open(self):
        return self._decoder.is_open

    @property
    def is_playing(self):
        return self._playing

    @property
    def width(self):
        return self._decoder.width

    @property
    def height(self):
        return self._decoder.height

    @property
    def fps(self):
        return self._decoder.fps

    @property
    def duration_ms(self):
        return self._decoder.duration_ms

    def open(self, path):
        self.pause()
        self._decoder.open(path)
        self._decoder.seek(0)
        pts, rgb = self._decoder.next_frame()
        if pts is None:
            pts = 0
        if rgb is not None:
            self.frameReady.emit(rgb, self._decoder.width, self._decoder.height)
        self.positionChanged.emit(pts)
        return True

    def close(self):
        self.pause()
        self._decoder.close()

    def play(self):
        if not self._decoder.is_open or self._playing:
            return
        fps = max(1.0, self._decoder.fps)
        self._timer.start(int(1000.0 / fps))
        self._playing = True
        self.playbackStarted.emit()

    def pause(self):
        if not self._playing:
            return
        self._timer.stop()
        self._playing = False
        self.playbackStopped.emit()

    def toggle(self):
        if self._playing:
            self.pause()
        else:
            self.play()

    def step_next(self):
        if not self._decoder.is_open:
            return
        pts, rgb = self._decoder.next_frame()
        if pts is None:
            self._decoder.seek(0)
            pts, rgb = self._decoder.next_frame()
            pts = 0 if pts is None else pts
        if rgb is not None:
            self.frameReady.emit(rgb, self._decoder.width, self._decoder.height)
        self.positionChanged.emit(pts)

    def step_prev(self):
        if not self._decoder.is_open:
            return
        pts, rgb = self._decoder.prev_frame()
        if pts is None:
            pts = 0
        if rgb is not None:
            self.frameReady.emit(rgb, self._decoder.width, self._decoder.height)
        self.positionChanged.emit(pts)

    def seek(self, ms):
        if not self._decoder.is_open:
            return
        self._decoder.seek(ms)
        pts, rgb = self._decoder.next_frame()
        if pts is None:
            pts = int(ms)
        if rgb is not None:
            self.frameReady.emit(rgb, self._decoder.width, self._decoder.height)
        self.positionChanged.emit(pts)

    def _tick(self):
        pts, rgb = self._decoder.next_frame()
        if pts is None:
            self.pause()
            self.seek(0)
            self.pause()
            return
        self.frameReady.emit(rgb, self._decoder.width, self._decoder.height)
        self.positionChanged.emit(pts)


class FFmpegExporter(object):
    """bmk_ffmpeg.dll 编码侧的 ctypes 绑定。

    用法：
        exporter = FFmpegExporter()
        exporter.open("out.mp4", 1280, 720, 30.0)   # 码率与编码器由 DLL 决定
        exporter.write_frame(rgb_bytes)             # RGB24，width*height*3 字节
        exporter.close()

    编码器默认先用 libopenh264（BSD-2），没有就退回 FFmpeg 自带的 mpeg4，
    因此不依赖任何 GPL 模块。

    English: ctypes bindings for the encoder side of bmk_ffmpeg.dll.

    Usage:
        exporter = FFmpegExporter()
        exporter.open("out.mp4", 1280, 720, 30.0)   # bitrate/codec chosen by the DLL
        exporter.write_frame(rgb_bytes)             # RGB24, width*height*3 bytes
        exporter.close()

    The encoder tries libopenh264 (BSD-2) first and falls back to FFmpeg's own mpeg4, so it
    does not depend on any GPL module.
    """

    def __init__(self, dll_dir=None):
        self._lib = _load_library(dll_dir)

        self._lib.bmk_export_open.restype = ctypes.c_void_p
        self._lib.bmk_export_open.argtypes = [ctypes.c_char_p, ctypes.c_int,
                                              ctypes.c_int, ctypes.c_double,
                                              ctypes.c_char_p, ctypes.c_int,
                                              ctypes.c_int, ctypes.c_int,
                                              ctypes.c_int]
        self._lib.bmk_export_frame.restype = ctypes.c_int
        self._lib.bmk_export_frame.argtypes = [ctypes.c_void_p,
                                               ctypes.POINTER(ctypes.c_ubyte)]
        self._lib.bmk_export_close.restype = ctypes.c_int
        self._lib.bmk_export_close.argtypes = [ctypes.c_void_p]
        self._lib.bmk_export_error.restype = ctypes.c_char_p
        self._lib.bmk_export_error.argtypes = [ctypes.c_void_p]
        self._lib.bmk_export_frames.restype = ctypes.c_int
        self._lib.bmk_export_frames.argtypes = [ctypes.c_void_p]
        self._lib.bmk_export_audio.restype = ctypes.c_int
        self._lib.bmk_export_audio.argtypes = [ctypes.c_void_p,
                                               ctypes.POINTER(ctypes.c_short),
                                               ctypes.c_int]
        self._lib.bmk_scale_rgb24.restype = ctypes.c_int
        self._lib.bmk_scale_rgb24.argtypes = [ctypes.c_char_p, ctypes.c_int,
                                              ctypes.c_int, ctypes.c_char_p,
                                              ctypes.c_int, ctypes.c_int]

        self._handle = None
        self._width = 0
        self._height = 0
        self._audio_channels = 0
        self._buffer = None

    @property
    def is_open(self):
        return self._handle is not None

    @property
    def frame_size(self):
        """一帧 RGB24 占多少字节。

        English: How many bytes one RGB24 frame takes.
        """
        return self._width * self._height * 3


    def open(self, path, width, height, fps, codec=None, audio_rate=0,
             audio_channels=0, quality=0, audio_bitrate=0):
        """开始写一个输出文件。失败时抛 DecoderError，消息里带 DLL 给出的原因。

        `audio_rate > 0` 时同时写一条 AAC 音频流（TODO 音频编码）。
        `quality`：0..100 的码率档位，50 等于原来的默认码率（w*h*fps/20），
        0 表示不指定，与旧调用完全相同。
        `audio_bitrate`：AAC 音频码率（bps），0 表示旧行为 128 kbps。

        English: Start writing an output file. Raises DecoderError on failure, with the
        reason the DLL gave.

        When `audio_rate > 0` an AAC audio stream is written as well (TODO audio encoding).
        `quality`: a 0..100 bitrate level, 50 = the old default bitrate (w*h*fps/20), and 0
        means "not specified", exactly like the old calls.
        `audio_bitrate`: AAC audio bitrate (bps), 0 = the old behaviour of 128 kbps.
        """
        self.close()
        handle = self._lib.bmk_export_open(
            os.fsencode(path), int(width), int(height), float(fps),
            codec.encode("utf-8") if codec else None,
            int(audio_rate), int(audio_channels), int(quality or 0),
            int(audio_bitrate or 0))
        if not handle:
            message = self.last_error()
            raise DecoderError("cannot open exporter: " + (message or "unknown"))
        self._handle = handle
        self._width = int(width)
        self._height = int(height)
        self._audio_channels = int(audio_channels)
        self._buffer = None
        return True

    def write_audio(self, pcm):
        """写一小段音频：16 位有符号、交织的 PCM 字节。长度必须是声道数×2 的整数倍。

        English: Write a chunk of audio: 16-bit signed, interleaved PCM bytes. The length
        must be a multiple of channels*2.
        """
        if self._handle is None:
            raise DecoderError("exporter not open")
        if not pcm:
            return True
        frame_bytes = 2 * max(1, self._audio_channels)
        if len(pcm) % frame_bytes:
            raise DecoderError("audio chunk is not sample aligned")
        count = len(pcm) // frame_bytes
        buffer = (ctypes.c_short * (count * max(1, self._audio_channels)))()
        ctypes.memmove(buffer, pcm, len(pcm))
        if self._lib.bmk_export_audio(self._handle, buffer, count) < 0:
            raise DecoderError("audio encode failed: " + self.last_error())
        return True

    def write_frame(self, rgb):
        """写一帧 RGB24。长度不对或编码失败时抛 DecoderError。

        缓冲区是复用的，`self._buffer` 只在第一次分配。大分辨率下每帧因此不再多分配、
        多拷贝一整帧，渲染内存占用下降。

        English: Write one RGB24 frame. Raises DecoderError on a wrong length or when
        encoding fails.

        The buffer is reused: `self._buffer` is allocated only once. At high resolutions
        each frame therefore no longer allocates and copies a whole frame, which keeps
        render memory use down.
        """
        if self._handle is None:
            raise DecoderError("exporter not open")
        if len(rgb) != self.frame_size:
            raise DecoderError("frame size mismatch: %d != %d"
                               % (len(rgb), self.frame_size))
        if self._buffer is None:
            self._buffer = (ctypes.c_ubyte * self.frame_size)()
        view = (ctypes.c_ubyte * self.frame_size).from_buffer(rgb) \
            if isinstance(rgb, bytearray) else None
        if view is not None:
            ctypes.memmove(self._buffer, view, self.frame_size)
        else:
            ctypes.memmove(self._buffer, bytes(rgb), self.frame_size)
        if self._lib.bmk_export_frame(self._handle, self._buffer) <= 0:
            raise DecoderError("encode failed: " + self.last_error())
        return True

    def write_frame_raw(self, buffer):
        """写一帧已经在 ctypes 缓冲区里的 RGB24，导出循环里省一次拷贝。

        English: Write one RGB24 frame that is already in a ctypes buffer. Saves one copy
        in the export loop.
        """
        if self._handle is None:
            raise DecoderError("exporter not open")
        if self._lib.bmk_export_frame(self._handle, buffer) <= 0:
            raise DecoderError("encode failed: " + self.last_error())
        return True

    def frame_buffer(self):
        """分配一块能装一帧 RGB24 的 ctypes 缓冲区。

        English: Allocate a ctypes buffer big enough to hold one RGB24 frame.
        """
        return (ctypes.c_ubyte * self.frame_size)()

    def scale(self, rgb, width, height):
        """把一帧缩放到导出尺寸。素材分辨率与导出分辨率不一致时使用。

        English: Scale one frame to the export size. Used when the asset resolution
        differs from the export resolution.
        """
        return bytes(self._scale_into(rgb, width, height))

    def _scale_into(self, rgb, width, height):
        dst = self.frame_buffer()
        if self._lib.bmk_scale_rgb24(rgb, int(width), int(height), dst,
                                     self._width, self._height) < 0:
            raise DecoderError("scale failed")
        return dst

    def close(self):
        """收尾写入并释放 handle，返回是否正常收尾。必须调用。

        English: Finish writing and release the handle, and return whether the finish was
        clean. Always call it.
        """
        if self._handle is None:
            return True
        ok = self._lib.bmk_export_close(self._handle) == 1
        self._handle = None
        return ok

    def last_error(self):
        message = self._lib.bmk_export_error(self._handle)
        return message.decode("utf-8", errors="replace") if message else ""


_SCALE_LIB = None


def _scale_library(dll_dir=None):
    """只为使用 bmk_scale_rgb24 而加载 DLL，缩放到导出尺寸时用。

    English: Load the DLL only to use bmk_scale_rgb24. Used when scaling to the export
    size.
    """
    global _SCALE_LIB
    if _SCALE_LIB is None:
        base = dll_dir or os.path.dirname(os.path.abspath(__file__))
        bin_dir = os.path.join(base, "bin")
        if os.path.isdir(bin_dir) and hasattr(os, "add_dll_directory"):
            os.add_dll_directory(bin_dir)
        lib = ctypes.CDLL(os.path.join(base, "bmk_ffmpeg.dll"))
        lib.bmk_scale_rgb24.restype = ctypes.c_int
        lib.bmk_scale_rgb24.argtypes = [ctypes.c_char_p, ctypes.c_int,
                                        ctypes.c_int,
                                        ctypes.POINTER(ctypes.c_ubyte),
                                        ctypes.c_int, ctypes.c_int]
        _SCALE_LIB = lib
    return _SCALE_LIB


def scale_rgb(rgb, width, height, new_width, new_height, dll_dir=None):
    """把一帧 RGB24 缩放到别的尺寸。失败时抛 DecoderError。

    English: Scale one RGB24 frame to a different size. Raises DecoderError on failure.
    """
    new_width = int(new_width)
    new_height = int(new_height)
    if new_width <= 0 or new_height <= 0:
        raise DecoderError("bad target size: %dx%d" % (new_width, new_height))
    lib = _scale_library(dll_dir)
    target = (ctypes.c_ubyte * (new_width * new_height * 3))()
    if lib.bmk_scale_rgb24(rgb, int(width), int(height), target,
                           new_width, new_height) < 0:
        raise DecoderError("scale failed")
    return bytes(target)


class AudioReader(object):
    """从媒体文件里读音频，输出 16 位交织 PCM（TODO 音频编码）。

    用法：
        reader = AudioReader()
        reader.open("clip.mp4", 48000, 2)
        pcm = reader.read(1600)      # 返回 1600 帧 × 声道 × 2 字节
        reader.close()

    English: Read audio from a media file and produce 16-bit interleaved PCM (TODO audio
    encoding).

    Usage:
        reader = AudioReader()
        reader.open("clip.mp4", 48000, 2)
        pcm = reader.read(1600)      # returns 1600 frames x channels x 2 bytes
        reader.close()
    """

    def __init__(self, dll_dir=None):
        self._lib = _load_library(dll_dir)
        self._lib.bmk_audio_open.restype = ctypes.c_void_p
        self._lib.bmk_audio_open.argtypes = [ctypes.c_char_p]
        self._lib.bmk_audio_close.restype = ctypes.c_int
        self._lib.bmk_audio_close.argtypes = [ctypes.c_void_p]
        self._lib.bmk_audio_error.restype = ctypes.c_char_p
        self._lib.bmk_audio_error.argtypes = [ctypes.c_void_p]
        self._lib.bmk_audio_duration_ms.restype = ctypes.c_int
        self._lib.bmk_audio_duration_ms.argtypes = [ctypes.c_void_p]
        self._lib.bmk_audio_seek_ms.restype = ctypes.c_int
        self._lib.bmk_audio_seek_ms.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self._lib.bmk_audio_read.restype = ctypes.c_int
        self._lib.bmk_audio_read.argtypes = [ctypes.c_void_p,
                                             ctypes.POINTER(ctypes.c_short),
                                             ctypes.c_int, ctypes.c_int, ctypes.c_int]
        # 逐采样运算（音量、淡入淡出、波形峰值）放在 C++，Python 只组装参数。
        # Per-sample maths (gain, fade in-out, waveform peaks) lives in C++; Python only assembles the arguments.
        self._lib.bmk_audio_apply.restype = ctypes.c_int
        self._lib.bmk_audio_apply.argtypes = [ctypes.POINTER(ctypes.c_short),
                                              ctypes.c_int, ctypes.c_int,
                                              ctypes.c_double, ctypes.c_int,
                                              ctypes.c_int]
        self._lib.bmk_audio_peaks.restype = ctypes.c_int
        self._lib.bmk_audio_peaks.argtypes = [ctypes.POINTER(ctypes.c_short),
                                              ctypes.c_int, ctypes.c_int,
                                              ctypes.c_int,
                                              ctypes.POINTER(ctypes.c_ubyte)]
        self._handle = None
        self._rate = 0
        self._channels = 0

    @property
    def is_open(self):
        return self._handle is not None

    def open(self, path, rate=48000, channels=2):
        """打开文件的音频轨。文件没有音频时抛 DecoderError。

        English: Open the file's audio track. Raises DecoderError when the file has no
        audio.
        """
        self.close()
        handle = self._lib.bmk_audio_open(os.fsencode(path))
        if not handle:
            message = self.last_error()
            raise DecoderError("cannot open audio: " + (message or "unknown"))
        self._handle = handle
        self._rate = int(rate)
        self._channels = int(channels)
        return True

    def duration_ms(self):
        if self._handle is None:
            return 0
        return int(self._lib.bmk_audio_duration_ms(self._handle))

    def seek(self, ms):
        if self._handle is None:
            return False
        if self._lib.bmk_audio_seek_ms(self._handle, int(ms)) < 0:
            raise DecoderError("audio seek failed: " + self.last_error())
        return True

    def read(self, frames):
        """读 `frames` 个采样帧，返回 PCM 字节。读到头时少于请求值，也可能为空。

        English: Read `frames` sample frames and return PCM bytes. At end of stream it
        returns fewer than requested, possibly nothing.
        """
        if self._handle is None:
            raise DecoderError("audio reader not open")
        frames = int(frames)
        if frames <= 0:
            return b""
        buffer = (ctypes.c_short * (frames * self._channels))()
        got = self._lib.bmk_audio_read(self._handle, buffer, frames, self._rate,
                                       self._channels)
        if got < 0:
            raise DecoderError("audio decode failed: " + self.last_error())
        return ctypes.string_at(buffer, got * self._channels * 2)

    def close(self):
        if self._handle is not None:
            self._lib.bmk_audio_close(self._handle)
            self._handle = None
        return True

    def apply_gain_fade(self, pcm, channels, gain=1.0, fade_in_frames=0,
                        fade_out_frames=0):
        """对一段 S16 PCM 就地施加音量、淡入与淡出，返回新的 bytes。

        逐采样运算放在 C++（`bmk_audio_apply`），Python 只搬指针与参数。

        English: Apply gain, fade in and fade out in place to a chunk of S16 PCM and
        return new bytes.

        The per-sample maths lives in C++ (`bmk_audio_apply`); Python only passes pointers
        and arguments.
        """
        if not pcm:
            return b""
        channels = int(channels) or 1
        frames = len(pcm) // (2 * channels)
        if frames <= 0:
            return b""
        buffer = (ctypes.c_short * (frames * channels)).from_buffer_copy(
            pcm[:frames * channels * 2])
        self._lib.bmk_audio_apply(buffer, frames, channels, float(gain),
                                  int(fade_in_frames), int(fade_out_frames))
        return bytes(buffer)

    def last_error(self):
        message = self._lib.bmk_audio_error(self._handle)
        return message.decode("utf-8", errors="replace") if message else ""

    def peaks(self, pcm, channels, buckets):
        """把一段 S16 PCM 压成 `buckets` 个 0..255 的峰值，波形数据由此而来。

        同样在 C++ 里计算（`bmk_audio_peaks`），Python 只负责提供缓冲与取结果。

        English: Squeeze a chunk of S16 PCM into `buckets` peaks in 0..255, the data
        source for the waveform.

        Also computed in C++ (`bmk_audio_peaks`); Python only supplies the buffer and reads
        the result.
        """
        channels = int(channels) or 1
        buckets = int(buckets)
        frames = len(pcm) // (2 * channels)
        if frames <= 0 or buckets <= 0:
            return []
        buffer = (ctypes.c_short * (frames * channels)).from_buffer_copy(
            pcm[:frames * channels * 2])
        out = (ctypes.c_ubyte * buckets)()
        filled = self._lib.bmk_audio_peaks(buffer, frames, channels, buckets, out)
        return list(out[:max(0, filled)])
