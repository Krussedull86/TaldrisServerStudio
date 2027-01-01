"""One line-icon set for the whole application, drawn from inline SVG paths."""

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

PATHS = {
    'players': '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="8.5" cy="11" r="2.200"/><path d="M5.500 16.500c.6-1.600 1.700-2.300 3-2.300s2.400.7 3 2.300M14 10h4M14 13.500h4"/>',
    'overview': '<rect x="3.5" y="3.5" width="7" height="9" rx="1.5"/><rect x="13.5" y="3.5" width="7" height="5" rx="1.5"/><rect x="13.5" y="11.5" width="7" height="9" rx="1.5"/><rect x="3.5" y="15.5" width="7" height="5" rx="1.5"/>',
    'rcon': '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 19.5c.5-3.5 3-5.5 6.500-5.500s6 2 6.500 5.500M16 5a3.200 3.200 0 0 1 0 6M18 14.500c2 .7 3.200 2.500 3.500 5"/>',
    'logs': '<path d="M6 3.500h8.500l4 4v13H6zM14 3.500v4.500h4.500M9 12.500h6.500M9 16h6.500"/>',
    'automation': '<circle cx="12" cy="12" r="8.500"/><path d="M12 7v5.200l3.500 2"/>',
    'backups': '<path d="M3.500 4.500h17v4h-17zM5 8.500v11h14v-11M9.500 12.500h5"/>',
    'mods': '<path d="M12 3l8 4.300v9.400L12 21l-8-4.300V7.300zM4 7.300l8 4.400 8-4.400M12 11.700V21"/>',
    'workshop': '<circle cx="10.500" cy="10.500" r="6.500"/><path d="M15.500 15.500L21 21M10.500 7.500v6M7.500 10.500h6"/>',
    'config': '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    'map': '<path d="M3.500 6.500l5.500-2.500 6 2.500 5.500-2.500v13.500L15 20l-6-2.500L3.500 20zM9 4v13.500M15 6.500V20"/>',
    'loot': '<path d="M4 10.500h16v9H4zM4 10.500c0-3.500 2-6 4.500-6h7c2.500 0 4.500 2.500 4.500 6M10 10.500v3.500h4v-3.500"/>',
    'performance': '<path d="M4.500 18a9 9 0 1 1 15 0M12 13.500l4-4.500"/><circle cx="12" cy="13.500" r="1.200"/>',
    'analytics': '<path d="M3.500 20.500h17M4 15l4.500-5 4 3.500L20 5.500M15.500 5.500H20V10"/>',
    'discord': '<path d="M4 5h16v11h-8l-5 4v-4H4zM8.500 10.500h.01M12 10.500h.01M15.500 10.500h.01"/>',
    'mobile': '<rect x="6.500" y="2.500" width="11" height="19" rx="2.500"/><path d="M10.500 18.500h3"/>',
    'setup': '<path d="M12 3.500v11M7.500 10.500l4.500 4.500 4.500-4.500M4 16.500v4h16v-4"/>',
    'settings': '<rect x="3.500" y="4" width="17" height="6.500" rx="1.500"/><rect x="3.500" y="13.500" width="17" height="6.500" rx="1.500"/><path d="M7 7.200h.01M7 16.700h.01M11 7.200h6M11 16.700h6"/>',
    'updates': '<path d="M20 12a8 8 0 1 1-2.500-5.800L20 8.500M20 4v4.500h-4.500"/>',
    'test_servers': '<path d="M9 3.500h6M10 3.500v6L4.500 18.500a1.400 1.400 0 0 0 1.200 2h12.600a1.400 1.400 0 0 0 1.200-2L14 9.500v-6M7.500 15h9"/>',
    'weather': '<path d="M7 15.500a4 4 0 0 1-.3-8 5.500 5.500 0 0 1 10.600 1.300 3.400 3.400 0 0 1-.3 6.700M12.500 11.500l-3 5h4l-2.500 4.500"/>',
    'start': '<path d="M7.500 4.500l11 7.500-11 7.500z"/>',
    'stop': '<rect x="6" y="6" width="12" height="12" rx="1.500"/>',
    'restart': '<path d="M4 12a8 8 0 1 0 2.500-5.800L4 8.500M4 4v4.500h4.500"/>',
    'connect': '<path d="M13.500 4.500h6v6M19.500 4.500l-8.500 8.500M18 14v5.500H4.500V6H10"/>',
    'add': '<path d="M12 5v14M5 12h14"/>',
    'ok': '<circle cx="12" cy="12" r="8.500"/><path d="M8 12.300l2.800 2.800L16 9.500"/>',
    'todo': '<path d="M12 4L2.800 19.500h18.400zM12 10v4.500M12 17h.01"/>',
    'optional': '<circle cx="12" cy="12" r="8.500" stroke-dasharray="3 3"/>',
}


def pixmap(name, color, size=18, ratio=2.0):
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">{PATHS[name]}</svg>'
    )
    image = QPixmap(round(size * ratio), round(size * ratio))
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(0, 0, image.width(), image.height()))
    painter.end()
    image.setDevicePixelRatio(ratio)
    return image


def icon(name, color, active=None, disabled='#56616a'):
    """`active` is used for checked buttons, such as the current page in the sidebar."""
    result = QIcon(pixmap(name, color))
    result.addPixmap(pixmap(name, active or color), QIcon.Normal, QIcon.On)
    result.addPixmap(pixmap(name, disabled), QIcon.Disabled)
    return result


def dot(color, size=10, ratio=2.0):
    image = QPixmap(round(size * ratio), round(size * ratio))
    image.fill(Qt.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(color)
    edge = ratio
    painter.drawEllipse(QRectF(edge, edge, image.width() - 2 * edge, image.height() - 2 * edge))
    painter.end()
    image.setDevicePixelRatio(ratio)
    return image
