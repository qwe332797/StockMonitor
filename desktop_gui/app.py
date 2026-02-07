# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from desktop_gui.api import ApiClient
from desktop_gui.pages.activity import ActivityPage
from desktop_gui.pages.ai_settings import AISettingsPage
from desktop_gui.pages.positions import PositionsPage
from desktop_gui.pages.signals import SignalsPage
from desktop_gui.pages.watchlist import WatchlistPage
from desktop_gui.ui.theme import apply_dark_theme


@dataclass(frozen=True)
class NavItem:
    key: str
    text: str


class StockMonitorApp(QMainWindow):
    def __init__(self, base_url: str):
        super().__init__()
        self.setWindowTitle("StockMonitor 桌面端")
        self.resize(1280, 760)

        self.api = ApiClient(base_url=base_url)

        apply_dark_theme(self)

        root = QWidget()
        layout = QHBoxLayout(root)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        self.sidebar = self._build_sidebar()
        self.stack = QStackedWidget()

        self.page_watchlist = WatchlistPage(api=self.api)
        self.page_positions = PositionsPage(api=self.api)
        self.page_signals = SignalsPage(api=self.api)
        self.page_activity = ActivityPage(api=self.api)
        self.page_ai_settings = AISettingsPage(api=self.api)

        self.stack.addWidget(self.page_watchlist)
        self.stack.addWidget(self.page_positions)
        self.stack.addWidget(self.page_signals)
        self.stack.addWidget(self.page_activity)
        self.stack.addWidget(self.page_ai_settings)

        layout.addWidget(self.sidebar)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        self._set_active("watchlist")

    def _build_sidebar(self) -> QWidget:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(220)
        v = QVBoxLayout(side)
        v.setContentsMargins(12, 12, 12, 12)
        v.setSpacing(10)

        title = QLabel("StockMonitor")
        title.setObjectName("SidebarTitle")
        v.addWidget(title)

        v.addSpacing(6)

        self.nav_buttons: dict[str, QPushButton] = {}
        items = [
            NavItem("watchlist", "自选监控"),
            NavItem("positions", "持仓概览"),
            NavItem("signals", "策略信号"),
            NavItem("activity", "异动监控"),
            NavItem("ai_settings", "AI 配置"),
        ]
        for item in items:
            btn = QPushButton(item.text)
            btn.setObjectName("NavButton")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.clicked.connect(lambda _=False, k=item.key: self._set_active(k))
            self.nav_buttons[item.key] = btn
            v.addWidget(btn)

        v.addStretch(1)

        base = QLabel(f"后端：{self.api.base_url}")
        base.setWordWrap(True)
        base.setObjectName("SidebarMeta")
        v.addWidget(base)

        return side

    def _set_active(self, key: str) -> None:
        order = ["watchlist", "positions", "signals", "activity", "ai_settings"]
        if key not in order:
            return
        idx = order.index(key)
        self.stack.setCurrentIndex(idx)
        for k, btn in self.nav_buttons.items():
            btn.setProperty("active", k == key)
            btn.style().unpolish(btn)
            btn.style().polish(btn)
