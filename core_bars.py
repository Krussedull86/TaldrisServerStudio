"""One bar per logical CPU."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

import theme

HIGH = 90


def describe(live, host):
    """One line about the server's own share, in the same words as the phone app."""
    parts = []
    if live.get('cpu_share') is not None:
        parts.append(f'This server uses {live["cpu_share"]:.0f} % of the whole PC')
    busiest = live.get('cpu_busiest_thread')
    if busiest is not None:
        parts.append(f'its busiest thread fills {busiest} % of one core')
    allowed = live.get('cpu_allowed') or []
    cores = host.get('cores') or []
    if allowed and len(allowed) < len(cores):
        parts.append('it may only use CPU ' + ', '.join(map(str, allowed)))
    return '. '.join(p[0].upper() + p[1:] for p in parts) + ('.' if parts else '')


class CoreBars(QWidget):
    def __init__(self):
        super().__init__()
        self.cores = []
        self.allowed = None
        self.setMinimumHeight(84)

    def show_load(self, cores, allowed=None):
        self.cores = cores
        self.allowed = set(allowed) if allowed else None
        busy = [f'CPU {n}: {load} %' for n, load in enumerate(cores)]
        self.setToolTip('\n'.join(busy))
        self.setAccessibleName('Load per CPU. ' + ', '.join(busy))
        self.update()

    def paintEvent(self, event):
        if not self.cores:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        gap = 4 if len(self.cores) <= 32 else 1
        width = min(56, (self.width() - gap * (len(self.cores) - 1)) / len(self.cores))
        labels = width >= 22
        top, bottom = (16, self.height() - 16) if labels else (2, self.height() - 2)
        for n, load in enumerate(self.cores):
            x = n * (width + gap)
            usable = self.allowed is None or n in self.allowed
            color = theme.STOPPED if not usable else theme.WARNING if load >= HIGH else theme.ACCENT
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.FIELD))
            p.drawRoundedRect(QRectF(x, top, width, bottom - top), 3, 3)
            height = (bottom - top) * min(100, load) / 100
            p.setBrush(QColor(color))
            p.drawRoundedRect(QRectF(x, bottom - height, width, height), 3, 3)
            if labels:
                p.setPen(QColor(theme.TEXT))
                p.drawText(QRectF(x, 0, width, 14), Qt.AlignCenter, str(load))
                p.setPen(QColor(theme.MUTED))
                p.drawText(QRectF(x, bottom + 2, width, 14), Qt.AlignCenter, str(n))
