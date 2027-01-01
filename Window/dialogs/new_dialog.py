# -*- coding: utf-8 -*-

from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDialog,
                               QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QRadioButton, QSlider, QSpinBox, QDoubleSpinBox,
                               QVBoxLayout)

from Language import text


class NewDialog(QDialog):
    """File > New 窗口：新建工程或新建工作区，以及画布与质量参数。

    English: The File > New dialog: new project or new workspace, plus the canvas and
    quality parameters.
    """

    DEFAULT_FOLDER_NAME = "BakerMovieProject"
    # 音频质量档（bps）：高 / 中 / 低
    # Audio quality levels (bps): high / medium / low
    AUDIO_QUALITIES = (("audio_high", 192000), ("audio_medium", 128000),
                       ("audio_low", 96000))

    def __init__(self, workspace_root="", parent=None, defaults=None):
        super().__init__(parent)
        defaults = defaults or {}
        self.workspace_root = workspace_root or ""
        self.setWindowTitle(text("dialog", "new_title"))
        layout = QVBoxLayout(self)

        self.project_radio = QRadioButton(text("dialog", "new_project"), self)
        self.workspace_radio = QRadioButton(text("dialog", "new_workspace"), self)
        self.project_radio.setChecked(True)
        group = QButtonGroup(self)
        group.addButton(self.project_radio)
        group.addButton(self.workspace_radio)
        layout.addWidget(self.project_radio)
        layout.addWidget(self.workspace_radio)

        form = QFormLayout()

        # --- 工作区（仅「新建工作区」时可用）---
        # --- Workspace (only usable with "new workspace") ---
        self.location_edit = QLineEdit(self)
        self.browse_button = QPushButton(text("dialog", "new_browse"), self)
        row = QHBoxLayout()
        row.addWidget(self.location_edit)
        row.addWidget(self.browse_button)
        form.addRow(QLabel(text("dialog", "new_location"), self), row)
        self.name_edit = QLineEdit(self.DEFAULT_FOLDER_NAME, self)
        form.addRow(QLabel(text("dialog", "new_folder_name"), self), self.name_edit)

        # --- 基本画布与质量 ---
        # --- Basic canvas and quality ---
        self.width_spin = QSpinBox(self)
        self.width_spin.setRange(16, 8192)
        self.width_spin.setValue(int(defaults.get("width", 1280)))
        self.height_spin = QSpinBox(self)
        self.height_spin.setRange(16, 8192)
        self.height_spin.setValue(int(defaults.get("height", 720)))
        size_row = QHBoxLayout()
        size_row.addWidget(self.width_spin)
        size_row.addWidget(QLabel(text("dialog", "render_height"), self))
        size_row.addWidget(self.height_spin)
        form.addRow(QLabel(text("dialog", "render_width"), self), size_row)

        self.fps_spin = QDoubleSpinBox(self)
        self.fps_spin.setRange(1.0, 240.0)
        self.fps_spin.setDecimals(2)
        self.fps_spin.setValue(float(defaults.get("fps", 30.0)))
        form.addRow(QLabel(text("dialog", "render_fps"), self), self.fps_spin)

        quality = max(0, min(100, int(defaults.get("video_quality", 50))))
        self.quality_slider = QSlider(self)
        self.quality_slider.setOrientation(
            __import__("PySide6.QtCore", fromlist=["Qt"]).Qt.Horizontal)
        self.quality_slider.setRange(0, 100)
        self.quality_spin = QSpinBox(self)
        self.quality_spin.setRange(0, 100)
        self.quality_slider.setValue(quality)
        self.quality_spin.setValue(quality)
        self.quality_slider.valueChanged.connect(self.quality_spin.setValue)
        self.quality_spin.valueChanged.connect(self.quality_slider.setValue)
        quality_row = QHBoxLayout()
        quality_row.addWidget(self.quality_slider)
        quality_row.addWidget(self.quality_spin)
        form.addRow(QLabel(text("dialog", "render_quality"), self), quality_row)

        self.audio_combo = QComboBox(self)
        for key, bitrate in self.AUDIO_QUALITIES:
            self.audio_combo.addItem(text("dialog", key), bitrate)
        index = self.audio_combo.findData(int(defaults.get("audio_bitrate", 128000)))
        self.audio_combo.setCurrentIndex(index if index >= 0 else 1)
        form.addRow(QLabel(text("dialog", "audio_quality"), self), self.audio_combo)

        layout.addLayout(form)

        # --- 高级设置：仅占位，功能尚未实现 ---
        # --- Advanced settings: placeholder only, not implemented yet ---
        self.advanced_check = QCheckBox(text("dialog", "advanced_todo"), self)
        self.advanced_check.setEnabled(False)      # 置灰：明确表示当前不可用 / Greyed out: makes it clear it cannot be used yet
        layout.addWidget(self.advanced_check)

        self.hint_label = QLabel(text("dialog", "new_hint",
                                      path=self.workspace_root or "—"), self)
        self.hint_label.setWordWrap(True)
        layout.addWidget(self.hint_label)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel, self)
        buttons.button(QDialogButtonBox.Ok).setText(text("dialog", "ok"))
        buttons.button(QDialogButtonBox.Cancel).setText(text("dialog", "cancel"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.browse_button.clicked.connect(self._browse)
        self.workspace_radio.toggled.connect(self._sync_enabled)
        self._sync_enabled()

    def _sync_enabled(self):
        """只有「新建工作区」需要填位置与文件夹名；选择「新建工程」时这两行置灰。

        English: Only "new workspace" needs a location and a folder name; choosing
        "new project" greys those two rows out.
        """
        workspace = self.workspace_radio.isChecked()
        self.location_edit.setEnabled(workspace)
        self.browse_button.setEnabled(workspace)
        self.name_edit.setEnabled(workspace)

    def _browse(self):
        folder = QFileDialog.getExistingDirectory(
            self, text("dialog", "new_location"), self.location_edit.text())
        if folder:
            self.location_edit.setText(folder)

    def values(self):
        """返回新建参数：模式、工作区位置与名字、画布、帧率、视频质量、音频码率。

        English: Returns the new-item parameters: mode, workspace location and name,
        canvas, frame rate, video quality, audio bitrate.
        """
        mode = "workspace" if self.workspace_radio.isChecked() else "project"
        return {"mode": mode,
                "location": self.location_edit.text().strip(),
                "name": self.name_edit.text().strip() or self.DEFAULT_FOLDER_NAME,
                "width": int(self.width_spin.value()),
                "height": int(self.height_spin.value()),
                "fps": float(self.fps_spin.value()),
                "video_quality": int(self.quality_spin.value()),
                "audio_bitrate": int(self.audio_combo.currentData())}
