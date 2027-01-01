# -*- coding: utf-8 -*-

from PySide6.QtCore import QEvent, QObject, QPoint, QTimer, Qt
from PySide6.QtWidgets import QWidget


class DockMaximizeHelper(QObject):
    """双击停靠面板标题栏，把它铺满整个窗口；再次双击还原原布局。
    浮动面板作为普通顶层窗口，同样可以最大化。

    English: Double-click a dock title bar to expand it to fill the window;
    double-click again to restore the previous layout. Floating docks
    can also be maximized as a normal top-level window."""

    def __init__(self, window, docks, parent=None):
        super().__init__(parent)
        self._window = window
        self._docks = list(docks)
        self._maximized = None
        self._saved_state = None
        self._natural_heights = {}
        for dock in self._docks:
            dock.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
            dock.installEventFilter(self)
            dock.visibilityChanged.connect(
                lambda visible, d=dock: self._on_dock_visibility(visible, d))
            dock.dockLocationChanged.connect(
                lambda area, d=dock: self._on_dock_moved(d))
        QTimer.singleShot(0, self._capture_natural_heights)

    def _find_dock(self, obj):
        while obj is not None and obj not in self._docks:
            obj = obj.parent()
        return obj

    @staticmethod
    def _event_pos(event):
        if hasattr(event, "position"):
            return event.position()
        return event.pos()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonDblClick and event.button() == Qt.LeftButton:
            dock = self._find_dock(obj)
            if dock is not None and isinstance(obj, QWidget):
                pos = dock.mapFromGlobal(obj.mapToGlobal(self._event_pos(event)))
                if self._is_title_bar(dock, pos):
                    self.toggle(dock)
                    return True
        return super().eventFilter(obj, event)

    @staticmethod
    def _is_title_bar(dock, pos):
        content = dock.widget()
        if content is None:
            return True
        top = content.mapTo(dock, QPoint(0, 0)).y()
        return pos.y() < top

    def _on_dock_visibility(self, visible, dock):
        if not visible and self._maximized is dock:
            self.toggle(dock)

    def _on_dock_moved(self, dock):
        QTimer.singleShot(0, lambda: self._fill_area(dock))

    def _middle_row_height(self, dock):
        taken = 0
        menu_bar = self._window.menuBar()
        status_bar = self._window.statusBar()
        taken += menu_bar.height() if menu_bar else 0
        taken += status_bar.height() if status_bar else 0
        for other in self._docks:
            if other is dock or other.isFloating() or not other.isVisible():
                continue
            area = self._window.dockWidgetArea(other)
            if area in (Qt.TopDockWidgetArea, Qt.BottomDockWidgetArea):
                taken += other.height()
        return max(dock.minimumHeight(), self._window.height() - taken)

    def _capture_natural_heights(self):
        for dock in self._docks:
            if dock.isVisible() and not dock.isFloating():
                self._natural_heights[dock] = dock.height()

    def _fill_area(self, dock):
        if dock.isFloating():
            return
        area = self._window.dockWidgetArea(dock)
        if area in (Qt.LeftDockWidgetArea, Qt.RightDockWidgetArea):
            self._window.resizeDocks([dock], [self._middle_row_height(dock)], Qt.Vertical)
        else:
            self._window.resizeDocks([dock], [self._window.width()], Qt.Horizontal)
            target = self._natural_heights.get(dock, dock.minimumHeight())
            self._window.resizeDocks([dock], [max(target, dock.minimumHeight())], Qt.Vertical)

    def toggle(self, dock):
        if self._maximized is not None:
            self._maximized = None
            if self._saved_state is not None:
                state = self._saved_state
                self._saved_state = None
                self._window.restoreState(state)
            return
        self._saved_state = self._window.saveState()
        self._maximized = dock
        for other in self._docks:
            if other is not dock:
                other.setVisible(False)
        if dock.isFloating():
            dock.showMaximized()
        else:
            dock.setVisible(True)
            self._window.resizeDocks([dock], [self._window.width()], Qt.Horizontal)
            self._window.resizeDocks([dock], [self._window.height()], Qt.Vertical)
