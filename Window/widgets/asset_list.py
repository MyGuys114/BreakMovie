# -*- coding: utf-8 -*-

from PySide6.QtCore import QMimeData, Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QListWidget


class AssetList(QListWidget):
    """素材列表：向外拖拽时把素材路径写入 mime 数据。

    常见剪辑流程是「导入 → 素材库 → 拖到时间线」，因此列表必须支持把素材拖出去；
    TimelineWidget 在落点接住，并在该位置生成片段。

    English: Asset list: writes the asset path into the mime data when dragging out.

    The common editing flow is "import -> asset library -> drag to the timeline", so the
    list has to support dragging assets out. TimelineWidget catches the drop and creates a
    clip at that position.
    """

    MIME = "application/x-bakermovie-asset"
    # 从素材库删除素材时发出（路径列表）；主窗口可据此做后续清理
    # Emitted when assets are removed from the asset library (list of paths); the main window can use it for follow-up cleanup
    assetsRemoved = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        # 支持多选（Delete 键一次删除全部选中项）
        # Multi-selection support (Delete removes several selected items at once)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)

    def keyPressEvent(self, event):
        """Delete / Backspace：把选中的素材从素材库删除。

        English: Delete / Backspace: removes the selected assets from the asset library.
        """
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            removed = self.remove_selected()
            if removed:
                event.accept()
                return
        super().keyPressEvent(event)

    def remove_selected(self):
        """删除选中的素材条目，返回被删除的路径列表。只改素材库，不改时间线上的片段。

        English: Removes the selected asset entries; returns the list of removed paths.
        Only touches the asset library, not the clips on the timeline.
        """
        selected = self.selectedItems()
        removed = []
        for item in selected:
            path = item.data(Qt.UserRole)
            row = self.row(item)
            if row >= 0:
                self.takeItem(row)
                if path:
                    removed.append(path)
        if removed:
            self.assetsRemoved.emit(removed)
        return removed

    def mimeTypes(self):
        return [self.MIME]

    def mimeData(self, items):
        paths = [item.data(Qt.UserRole) for item in items if item.data(Qt.UserRole)]
        data = QMimeData()
        data.setData(self.MIME, "\n".join(paths).encode("utf-8"))
        return data
