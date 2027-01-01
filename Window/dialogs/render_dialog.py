# -*- coding: utf-8 -*-

from PySide6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox,
                               QFileDialog)

from Language import text
from Window.ui.render_ui import Ui_RenderDialog as RenderUiForm


class RenderDialog(QDialog):
    """导出设置窗口：输出路径、宽高、帧率、质量、编码器、音频开关、预估帧数。

    界面要点：
      · 宽 / 高 / 帧率使用 QSpinBox / QDoubleSpinBox，每个字段配独立标签，不依赖占位文字；
      · 质量由滑杆与数字框联动，拖动滑杆时数字同步变化；
      · 音频开关（是否写入 AAC）也在这个面板，无需再到 File > 设置 修改；
      · 底部一行预估，按当前 fps 计算导出帧数与时长，帧率变化时实时更新。

    English: Export settings dialog: output path, width and height, frame rate, quality,
    codec, audio switch, estimated frame count.

    UI layout:
      · width / height / frame rate use QSpinBox / QDoubleSpinBox, each field with its own
        label instead of placeholder text;
      · quality is a slider linked with a number box, so the number follows the slider;
      · the audio switch (whether to write AAC) lives in this panel too, so it no longer has
        to be changed under File > Settings;
      · an estimate row at the bottom computes the frame count and duration at the current
        fps and updates live when the frame rate changes.
    """

    def __init__(self, defaults, parent=None, estimate=None):
        super().__init__(parent)
        self._ui = RenderUiForm()
        self._ui.setupUi(self)
        self._estimate = estimate
        self.setWindowTitle(text("dialog", "render_title"))
        # 可见文案全部来自 .lang
        # All visible strings come from .lang
        self._ui.outputLabel.setText(text("dialog", "render_output"))
        self._ui.browseButton.setText(text("dialog", "render_browse"))
        self._ui.widthLabel.setText(text("dialog", "render_width"))
        self._ui.heightLabel.setText(text("dialog", "render_height"))
        self._ui.fpsLabel.setText(text("dialog", "render_fps"))
        self._ui.qualityLabel.setText(text("dialog", "render_quality"))
        self._ui.codecLabel.setText(text("dialog", "render_format"))
        self._ui.audioLabel.setText(text("dialog", "render_audio"))
        self._ui.audioCheck.setText(text("settings", "write_audio"))
        ok_button = self._ui.buttonBox.button(QDialogButtonBox.Ok)
        if ok_button is not None:
            ok_button.setText(text("dialog", "ok"))
        cancel_button = self._ui.buttonBox.button(QDialogButtonBox.Cancel)
        if cancel_button is not None:
            cancel_button.setText(text("dialog", "cancel"))

        self._ui.pathEdit.setText(defaults.get("path", ""))
        self._ui.browseButton.clicked.connect(self._browse)
        self._ui.widthSpin.setRange(16, 8192)
        self._ui.heightSpin.setRange(16, 8192)
        self._ui.widthSpin.setValue(int(defaults.get("width", 1280)))
        self._ui.heightSpin.setValue(int(defaults.get("height", 720)))
        self._ui.fpsSpin.setRange(1.0, 240.0)
        self._ui.fpsSpin.setDecimals(2)
        self._ui.fpsSpin.setValue(float(defaults.get("fps", 30.0)))

        quality = max(0, min(100, int(defaults.get("quality", 50))))
        self._ui.qualitySlider.setRange(0, 100)
        self._ui.qualitySpin.setRange(0, 100)
        self._ui.qualitySlider.setValue(quality)
        self._ui.qualitySpin.setValue(quality)
        # 滑杆与数字框联动（两个方向各连接一次）
        # Slider and number box linked (connected once in each direction)
        self._ui.qualitySlider.valueChanged.connect(self._ui.qualitySpin.setValue)
        self._ui.qualitySpin.valueChanged.connect(self._ui.qualitySlider.setValue)

        for key, codec in (("codec_auto", "auto"), ("codec_openh264", "openh264"),
                           ("codec_mpeg4", "mpeg4")):
            self._ui.codecCombo.addItem(text("settings", key), codec)
        index = self._ui.codecCombo.findData(defaults.get("video_codec", "openh264"))
        self._ui.codecCombo.setCurrentIndex(index if index >= 0 else 0)

        self._ui.audioCheck.setChecked(bool(defaults.get("write_audio", True)))

        # 高级设置：仅占位，功能尚未实现 —— 置灰，不伪装为可用
        # Advanced settings: placeholder only, not implemented -- greyed out rather than
        # pretending to work
        self.advanced_check = QCheckBox(text("dialog", "advanced_todo"), self)
        self.advanced_check.setEnabled(False)
        self._ui.rootLayout.insertWidget(self._ui.rootLayout.count() - 1,
                                         self.advanced_check)

        # 帧率变化时预估同步更新
        # The estimate updates whenever the frame rate changes
        self._ui.fpsSpin.valueChanged.connect(lambda _value: self._refresh_estimate())
        self._refresh_estimate()

    def _refresh_estimate(self):
        """底部预估行：按当前 fps 计算导出帧数与时长，只在提供 estimate 回调时计算。

        English: The estimate row at the bottom: the frame count and duration at the current
        fps, computed only when an estimate callback is provided.
        """
        if self._estimate is None:
            self._ui.estimateLabel.setText("")
            return
        try:
            fps = float(self._ui.fpsSpin.value())
            _start_ms, _end_ms, frames = self._estimate(fps)
        except Exception:
            self._ui.estimateLabel.setText("")
            return
        seconds = frames / max(0.001, fps)
        self._ui.estimateLabel.setText(text("dialog", "render_estimate",
                                             frames=frames, seconds=seconds))

    def _browse(self):
        path, _ = QFileDialog.getSaveFileName(
            self, text("dialog", "render_title"), self._ui.pathEdit.text(),
            text("dialog", "filter_export"))
        if path:
            self._ui.pathEdit.setText(path)

    def values(self):
        """校验并返回导出参数；不合规时抛出 ValueError，消息即界面显示的那句。

        English: Validates and returns the export parameters; raises ValueError when
        something is off, and the message is the one shown in the UI.
        """
        path = self._ui.pathEdit.text().strip()
        width = int(self._ui.widthSpin.value())
        height = int(self._ui.heightSpin.value())
        fps = float(self._ui.fpsSpin.value())
        if width <= 0 or height <= 0 or fps <= 0:
            raise ValueError(text("dialog", "render_bad_size"))
        quality = int(self._ui.qualitySpin.value())
        if not 0 <= quality <= 100:
            raise ValueError(text("dialog", "render_bad_quality"))
        return {"path": path, "width": width, "height": height, "fps": fps,
                "quality": quality, "video_codec": self._ui.codecCombo.currentData(),
                "write_audio": bool(self._ui.audioCheck.isChecked())}
