# -*- coding: utf-8 -*-

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtOpenGLWidgets import QOpenGLWidget


class VideoPreviewWidget(QOpenGLWidget):
    """OpenGL 预览视口，专门绘制解码后的视频帧。

    原始 RGB888 帧缓冲（例如 FFmpeg libswscale 的输出）交给 set_frame()；控件保存一份拷贝，
    按比例缩放居中绘制，走 GPU 加速的 QPainter / OpenGL 管线。调用 clear_frame() 得到空画面。

    English: OpenGL-backed preview viewport designed for decoded video frames.

    Raw RGB888 frame buffers (e.g. produced by FFmpeg's libswscale) are
    handed to set_frame(); the widget owns a copy of the buffer, scales
    it aspect-fit and draws it through the GPU-accelerated QPainter/
    OpenGL pipeline. Call clear_frame() to show an empty view.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._frame = None
        self._scaled = None

    def set_frame(self, rgb, width, height, stride=None):
        if stride is None:
            stride = width * 3
        image = QImage(rgb, width, height, stride, QImage.Format_RGB888)
        if image.isNull():
            return
        self._frame = image.copy()
        self._scaled = None
        self.update()

    def clear_frame(self):
        self._frame = None
        self._scaled = None
        self.update()

    def has_frame(self):
        return self._frame is not None

    def _refresh_scaled(self):
        if self._frame is None:
            self._scaled = None
            return
        target = self.size()
        if target.isEmpty():
            self._scaled = None
            return
        self._scaled = self._frame.scaled(
            target, Qt.KeepAspectRatio, Qt.SmoothTransformation)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._scaled = None

    def paintGL(self):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0))
        if self._frame is not None:
            if self._scaled is None:
                self._refresh_scaled()
            if self._scaled is not None and not self._scaled.isNull():
                x = (self.width() - self._scaled.width()) // 2
                y = (self.height() - self._scaled.height()) // 2
                painter.drawImage(x, y, self._scaled)
        painter.end()
