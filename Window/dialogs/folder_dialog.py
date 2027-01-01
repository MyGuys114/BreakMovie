# -*- coding: utf-8 -*-

import logging

from PySide6.QtCore import QStringListModel, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QAbstractItemView, QDialog, QDialogButtonBox

from Language import text

log = logging.getLogger(__name__)


class FolderDialog(QDialog):
    """插件 / 脚本窗口（`plugin.ui`、`script.ui` 同一个形状）：列出目录中的文件。

    本版**没有**插件与脚本的运行接口（DLL 入口与 Python + Lua 脚本都排在 v0.4.0），
    因此这里不做假开关：只列出目录内容，并写明「本版还不加载」。
    `plugin.ui` 的 Apply/Cancel/Reset 三个按钮分别对应：重新扫描 / 关闭 / 打开目录。

    English: Plugin / script dialog (`plugin.ui` and `script.ui` share the same shape):
    lists the files in the folder.

    This version has **no** run interface for plugins or scripts (both the DLL entry points
    and the Python + Lua scripts are scheduled for v0.4.0), so there are no fake switches
    here: it lists the folder contents and states "not loaded in this version". The
    Apply/Cancel/Reset buttons of `plugin.ui` map to: rescan / close / open the folder.
    """

    def __init__(self, form, folder, section, parent=None):
        super().__init__(parent)
        self._ui = form()
        self._ui.setupUi(self)
        self.folder = folder
        self.setWindowTitle(text(section, "title"))
        # .ui 里那条 261×16 的标签放不下两句话：改成整行并自动换行，写清「本版还不加载」
        # The 261x16 label in the .ui cannot fit two sentences: make it full width with
        # wrapping and state clearly that "not loaded in this version"
        self._ui.label.setGeometry(20, 12, 721, 34)
        self._ui.label.setWordWrap(True)
        self._ui.label.setText("%s %s" % (text(section, "hint"), text(section, "note")))
        self._model_ = QStringListModel([], self)
        self._ui.listView.setModel(self._model_)
        self._ui.listView.setEditTriggers(QAbstractItemView.NoEditTriggers)
        apply_button = self._ui.buttonBox.button(QDialogButtonBox.Apply)
        if apply_button is not None:
            apply_button.setText(text("dialog", "plugin_scan"))
            apply_button.clicked.connect(self.refresh)
        reset_button = self._ui.buttonBox.button(QDialogButtonBox.Reset)
        if reset_button is not None:
            reset_button.setText(text("dialog", "plugin_open"))
            reset_button.clicked.connect(self.open_folder)
        cancel_button = self._ui.buttonBox.button(QDialogButtonBox.Cancel)
        if cancel_button is not None:
            cancel_button.setText(text("dialog", "plugin_close"))
        self.refresh()

    def refresh(self):
        """重新扫描目录；空目录显示一行「没有文件」提示，避免空白列表被误认为故障。

        English: Rescan the folder; for an empty folder show a one-line "no files yet" hint,
        so a blank list is not mistaken for a failure.
        """
        entries = []
        try:
            entries = sorted(path.name for path in self.folder.iterdir()
                             if path.is_file() and not path.name.startswith("."))
        except OSError as exc:
            entries = []
            log.warning("Failed to read %s (%s)", self.folder, exc)
        if not entries:
            entries = [text("dialog", "plugin_empty")]
        self._model_.setStringList(entries)
        return entries

    def open_folder(self):
        """在文件管理器中打开该目录（不存在则创建），便于把文件放进去。

        English: Open this folder in the file manager (creating it if missing), so files are
        easy to drop in.
        """
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            log.warning("Failed to create folder %s (%s)", self.folder, exc)
            return False
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.folder)))
        return True
