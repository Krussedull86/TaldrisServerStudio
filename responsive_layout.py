"""Wrap action buttons onto additional rows without shrinking their height."""

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLayout,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QVBoxLayout,
    QWidget,
    QWidgetItem,
)


class ActionLayout(QLayout):
    def __init__(self):
        super().__init__()
        self.items = []
        self.setContentsMargins(0, 0, 0, 0)
        self.setSpacing(10)

    def addItem(self, item):
        self.items.append(item)

    def insertWidget(self, index, widget):
        self.addChildWidget(widget)
        self.items.insert(index, QWidgetItem(widget))
        self.invalidate()

    def count(self):
        return len(self.items)

    def itemAt(self, index):
        return self.items[index] if 0 <= index < len(self.items) else None

    def takeAt(self, index):
        return self.items.pop(index) if 0 <= index < len(self.items) else None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Horizontal)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self.arrange(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self.arrange(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def visible_items(self):
        return [item for item in self.items if not item.isEmpty()]

    def minimumSize(self):
        size = QSize()
        for item in self.visible_items():
            size = size.expandedTo(item.minimumSize())
        return size

    def arrange(self, rect, measure):
        x = rect.x()
        y = rect.y()
        height = 0
        gap = self.spacing()
        for item in self.visible_items():
            size = item.sizeHint().expandedTo(item.minimumSize())
            width = min(size.width(), max(1, rect.width()))
            if x > rect.x() and x + width > rect.right() + 1:
                x = rect.x()
                y += height + gap
                height = 0
            if not measure:
                item.setGeometry(QRect(x, y, width, size.height()))
            x += width + gap
            height = max(height, size.height())
        return y + height - rect.y()


def align_page(page):
    """Shared page layout: equal margins, buttons at natural width, left-aligned table headers."""
    if page.layout():
        page.layout().setContentsMargins(0, 0, 0, 0)
        areas = [page.layout().itemAt(i).widget() for i in range(page.layout().count())]
    else:
        areas = []
    for area in [page, *areas]:
        if isinstance(area, QScrollArea) and area.widget() and area.widget().layout():
            area.widget().layout().setContentsMargins(0, 0, 6, 0)
            area.widget().layout().setSpacing(14)
        elif area is not None and type(area) is not QFrame and area.objectName() != 'card' and area.layout():
            if not isinstance(area, QScrollArea):
                area.layout().setContentsMargins(0, 0, 0, 0)
    for table in page.findChildren(QTableWidget):
        table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
    for spin in page.findChildren(QSpinBox):
        spin.findChild(QLineEdit).setTextMargins(8, 0, 0, 0)
    for widget in [page, *page.findChildren(QWidget)]:
        if widget.layout() is not None and not isinstance(widget, (QTableWidget, QPushButton)):
            _natural_buttons(widget.layout())


def _natural_buttons(layout):
    items = [layout.itemAt(i) for i in range(layout.count())]
    buttons = [item.widget() for item in items if isinstance(item.widget(), QPushButton)]
    if isinstance(layout, QVBoxLayout):
        for b in buttons:
            layout.setAlignment(b, Qt.AlignLeft)
    elif isinstance(layout, QHBoxLayout) and buttons:
        if not any(item.expandingDirections() & Qt.Horizontal for item in items):
            layout.addStretch()
    for item in items:
        if item.layout() is not None:
            _natural_buttons(item.layout())
