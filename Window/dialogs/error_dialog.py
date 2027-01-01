# -*- coding: utf-8 -*-

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox

from Language import text
from Window.ui.error_ui import Ui_Oops as ErrorUiForm


class ErrorDialog(QDialog):
    """错误提示窗口：骨架取自 `Window/ui/error.ui`。

    `error.ui` 是「出错了」那一页：大字标题、只读详情框、两个按钮。这里做两件事：
      · 详情全部放进 `info`，长文本不再被状态栏截断；
      · `Ok` 显示「确定」，`Cancel` 这一角色改为「复制详情」——报错时最常需要把这段
        贴给别人看，因此它复制到剪贴板而不是关闭窗口（关闭用 `Ok`/`×`/Esc）。

    English: Error dialog: the skeleton comes from `Window/ui/error.ui`.

    `error.ui` is the "something went wrong" page: a big title, a read-only details box and
    two buttons. This class does two things:
      · put all details in `info`, so long text is no longer cut off by the status bar;
      · show "OK" on `Ok`, and repurpose the `Cancel` role as "copy details" -- what is
        usually needed on an error is to paste this to someone, so it copies to the
        clipboard instead of closing the window (close with `Ok`/`×`/Esc).
    """

    def __init__(self, details, parent=None):
        super().__init__(parent)
        self._ui = ErrorUiForm()
        self._ui.setupUi(self)
        self.setWindowTitle(text("dialog", "error_title"))
        self._ui.oops.setText(text("dialog", "error_oops"))
        self._ui.info.setPlainText(details or "")
        # error.ui 使用正常布局（QVBoxLayout：大字标题 + 详情框 + 按钮行），
        # 不再用绝对坐标摆放控件。
        # error.ui uses a normal layout (QVBoxLayout: big title + details box + button row)
        # instead of placing widgets at absolute coordinates.
        self.setMinimumWidth(560)
        self.resize(600, 360)
        self._ui.oops.setTextInteractionFlags(Qt.TextSelectableByMouse)
        ok_button = self._ui.Select.button(QDialogButtonBox.Ok)
        if ok_button is not None:
            ok_button.setText(text("dialog", "ok"))
        self.copy_button = self._ui.Select.button(QDialogButtonBox.Cancel)
        if self.copy_button is not None:
            self.copy_button.setText(text("dialog", "copy_details"))
            try:
                self._ui.Select.rejected.disconnect()     # 阻止它顺带关闭窗口 / Do not let it close the window as a side effect
            except (RuntimeError, TypeError):
                pass
            self.copy_button.clicked.connect(self._copy_details)

    def _copy_details(self):
        """把详情复制到剪贴板，并让按钮文字显示「已复制」状态，不弹出第二个窗口。

        English: Copy the details into the clipboard and let the button text show the
        "copied" state itself, without a second popup.
        """
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(self._ui.info.toPlainText())
        if self.copy_button is not None:
            self.copy_button.setText(text("dialog", "copied"))
