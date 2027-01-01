"""Every page of the application in one place, addressed by name instead of position."""

from collections import namedtuple

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QScrollArea, QVBoxLayout

import icons
import theme

Page = namedtuple('Page', 'title group summary per_server', defaults=(True,))

# Order here is the order in the sidebar.
PAGES = {
    'overview': Page('Overview', 'Operate', 'Status, setup and daily actions for this server.'),
    'rcon': Page('RCon & players', 'Operate', 'Talk to players, kick, ban and run countdowns.'),
    'players': Page('Player log & bans', 'Operate', 'Who played when, name history, and ban lists for every server.'),
    'logs': Page('Logs', 'Operate', 'Follow the newest RPT, script and admin logs.'),
    'automation': Page('Automation', 'Operate', 'Scheduled restarts, mod updates and crash recovery.'),
    'backups': Page('Backups', 'Operate', 'Create and restore server backups.'),
    'mods': Page('Mod library', 'Content', 'Enabled mods and their load order.'),
    'workshop': Page('Steam Workshop', 'Content', 'Find, add and download mods.'),
    'config': Page('Configuration', 'Content', 'Edit CFG, JSON and XML with review and history.'),
    'map': Page('Map & markers', 'Content', 'Places, spawn points and live overlays.'),
    'loot': Page('DZSA Loot Editor', 'Content', 'Edit types.xml for the active mission.'),
    'weather': Page(
        'Weather & disasters', 'Taldris', 'Zones, temperature, storms and disasters from the Taldris Weather mods.'
    ),
    'test_servers': Page('Test servers', 'Taldris', 'Start, stop and follow the test servers on this PC.', False),
    'performance': Page('Performance', 'Insight', 'CPU, priority and memory limits.'),
    'analytics': Page('Live analytics', 'Insight', 'FPS, resource use and player history.'),
    'discord': Page('Discord & service', 'Remote', 'Discord bot, permissions and the Windows service.', False),
    'mobile': Page('Android access', 'Remote', 'Pair phones and AI assistants, and manage their access.', False),
    'setup': Page('Get started', 'System', 'Install a server from an empty folder.'),
    'settings': Page('Server settings', 'System', 'Folders, ports and launch options.'),
    'updates': Page('Program updates', 'System', 'Update ServerLab and its background agent.', False),
}


class Sidebar(QFrame):
    """Grouped navigation. A page appears once the window has registered it."""

    def __init__(self, go):
        super().__init__()
        self.setObjectName('sidebar')
        self.setFixedWidth(224)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 16, 10, 8)
        outer.setSpacing(6)
        brand = QLabel('ServerLab')
        brand.setObjectName('brand')
        brand.setContentsMargins(10, 0, 0, 0)
        outer.addWidget(brand)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QFrame()
        links = QVBoxLayout(content)
        links.setContentsMargins(0, 0, 0, 0)
        links.setSpacing(1)
        self.buttons = {}
        self.headings = {}
        for key, page in PAGES.items():
            if page.group not in self.headings:
                heading = QLabel(page.group)
                heading.setObjectName('navgroup')
                heading.hide()
                links.addWidget(heading)
                self.headings[page.group] = heading
            # Qt treats a single '&' as a keyboard mnemonic.
            link = QPushButton(page.title.replace('&', '&&'))
            link.setObjectName('nav')
            link.setCheckable(True)
            link.setCursor(Qt.PointingHandCursor)
            link.setIcon(icons.icon(key, theme.MUTED, theme.ACCENT))
            link.setIconSize(QSize(18, 18))
            link.setMinimumHeight(32)
            link.setToolTip(page.summary)
            link.clicked.connect(lambda checked=False, k=key: go(k))
            link.hide()
            links.addWidget(link)
            self.buttons[key] = link
        links.addStretch()
        scroll.setWidget(content)
        self.scroll = scroll
        outer.addWidget(scroll, 1)

    def reveal(self, key):
        self.buttons[key].show()
        self.headings[PAGES[key].group].show()

    def select(self, key):
        for name, link in self.buttons.items():
            link.setChecked(name == key)
        self.scroll.ensureWidgetVisible(self.buttons[key])
