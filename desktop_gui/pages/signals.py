# -*- coding: utf-8 -*-
from __future__ import annotations

from PyQt6.QtCore import QPointF, QThreadPool, QTimer, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from desktop_gui.api import ApiClient
from desktop_gui.workers import Worker


def _to_float(value, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except Exception:
        return default


class _PriceRangeBar(QWidget):
    def __init__(self):
        super().__init__()
        self.buy_price: float | None = None
        self.sell_price: float | None = None
        self.current_price: float | None = None
        self.setMinimumHeight(64)

    def set_prices(self, buy_price: float | None, sell_price: float | None, current_price: float | None) -> None:
        self.buy_price = buy_price
        self.sell_price = sell_price
        self.current_price = current_price
        self.update()

    def _percentage(self) -> float:
        if self.buy_price is None or self.sell_price is None or self.current_price is None:
            return 50.0
        rng = float(self.sell_price) - float(self.buy_price)
        if rng <= 0:
            return 50.0
        pct = (float(self.current_price) - float(self.buy_price)) / rng * 100.0
        return max(0.0, min(100.0, pct))

    def paintEvent(self, _ev) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = self.width()
        h = self.height()

        # bar rect (leave space for bubble)
        bubble_h = 28
        bar_h = 22
        pad_x = 10
        bar_y = bubble_h + 6
        bar_x = pad_x
        bar_w = max(10, w - pad_x * 2)

        # background gradient similar to web (green -> neutral -> red)
        grad = QLinearGradient(bar_x, 0, bar_x + bar_w, 0)
        grad.setColorAt(0.0, QColor("#ecfdf5"))
        grad.setColorAt(0.5, QColor("#f1f5f9"))
        grad.setColorAt(1.0, QColor("#fef2f2"))

        painter.setPen(QPen(QColor("#cbd5e1"), 2))
        painter.setBrush(grad)
        painter.drawRoundedRect(bar_x, bar_y, bar_w, bar_h, 11, 11)

        # ticks (30 parts, major every 5)
        for i in range(1, 30):
            pos = bar_x + bar_w * (i / 30.0)
            is_major = i % 5 == 0
            tick_h = bar_h * (0.60 if is_major else 0.40)
            opacity = 0.40 if is_major else 0.20
            painter.setPen(QPen(QColor(0, 0, 0, int(255 * opacity)), 1))
            painter.drawLine(int(pos), int(bar_y + (bar_h - tick_h) / 2), int(pos), int(bar_y + (bar_h + tick_h) / 2))

        # marker & bubble
        pct = self._percentage()
        cx = bar_x + bar_w * (pct / 100.0)
        current = self.current_price
        label = "-" if current is None else f"{float(current):.2f}"

        bubble_w = max(54, QFontMetrics(self.font()).horizontalAdvance(label) + 22)
        bubble_x = max(bar_x, min(bar_x + bar_w - bubble_w, cx - bubble_w / 2))
        bubble_y = 2

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#2563eb"))
        painter.drawRoundedRect(int(bubble_x), int(bubble_y), int(bubble_w), int(24), 12, 12)

        painter.setPen(QColor("#ffffff"))
        font = QFont(self.font())
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(int(bubble_x), int(bubble_y), int(bubble_w), int(24), int(Qt.AlignmentFlag.AlignCenter), label)

        # triangle pointer
        painter.setBrush(QColor("#2563eb"))
        tri_w = 10
        tri_h = 6
        tri_x = max(bar_x + 8, min(bar_x + bar_w - 8, cx))
        points = [
            QPointF(tri_x - tri_w / 2, bubble_y + 24),
            QPointF(tri_x + tri_w / 2, bubble_y + 24),
            QPointF(tri_x, bubble_y + 24 + tri_h),
        ]
        painter.drawPolygon(QPolygonF(points))


class _SignalCard(QFrame):
    def __init__(self, item: dict):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet(
            """
            QFrame {
              background: #ffffff;
              border: 1px solid rgba(17,24,39,0.10);
              border-radius: 12px;
            }
            """
        )

        code = item.get("code") or ""
        name = item.get("name") or ""
        current_price = item.get("current_price")
        change_pct = _to_float(item.get("change_pct"), default=0.0)

        upper = item.get("upper")
        lower = item.get("lower")
        step = item.get("step")
        next_buy = item.get("next_buy")
        next_sell = item.get("next_sell")
        buy_price = _to_float(next_buy, default=0.0) if next_buy is not None else None
        sell_price = _to_float(next_sell, default=0.0) if next_sell is not None else None
        cur_price = _to_float(current_price, default=0.0) if current_price is not None else None

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(6)

        head = QHBoxLayout()
        title = QLabel(f"{name}  ({code})" if name else code)
        title.setStyleSheet("font-size: 14px; font-weight: 700; color: #111827;")
        head.addWidget(title, 1)

        pct = QLabel(f"{change_pct:+.2f}%")
        pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        pct.setStyleSheet(f"font-size: 13px; font-weight: 700; color: {'#ef4444' if change_pct > 0 else ('#16a34a' if change_pct < 0 else 'rgba(17,24,39,0.65)')};")
        head.addWidget(pct)
        root.addLayout(head)

        sub = QLabel(
            f"现价：{current_price}    上沿：{upper}    下沿：{lower}    步长：{step}    下次买入：{next_buy}    下次卖出：{next_sell}"
        )
        sub.setStyleSheet("color: rgba(17,24,39,0.75);")
        sub.setWordWrap(True)
        root.addWidget(sub)

        # price range section (Web v2 style)
        range_box = QFrame()
        range_box.setStyleSheet(
            "QFrame{background:#f1f5f9; border-radius:12px; padding:12px;}"
        )
        v = QVBoxLayout(range_box)
        v.setContentsMargins(12, 10, 12, 10)
        v.setSpacing(8)

        label_row = QHBoxLayout()
        left = QVBoxLayout()
        lbl_b = QLabel("买入点")
        lbl_b.setStyleSheet("color:#059669; font-weight:600;")
        val_b = QLabel("-" if buy_price is None else f"{buy_price:.2f}")
        val_b.setStyleSheet("font-size:16px; font-weight:700; color:#059669;")
        left.addWidget(lbl_b)
        left.addWidget(val_b)
        right = QVBoxLayout()
        lbl_s = QLabel("卖出点")
        lbl_s.setStyleSheet("color:#dc2626; font-weight:600;")
        val_s = QLabel("-" if sell_price is None else f"{sell_price:.2f}")
        val_s.setStyleSheet("font-size:16px; font-weight:700; color:#dc2626;")
        right.addWidget(lbl_s, 0, Qt.AlignmentFlag.AlignRight)
        right.addWidget(val_s, 0, Qt.AlignmentFlag.AlignRight)
        label_row.addLayout(left, 1)
        label_row.addLayout(right, 1)
        v.addLayout(label_row)

        bar = _PriceRangeBar()
        bar.set_prices(buy_price, sell_price, cur_price)
        v.addWidget(bar)

        # distance hint
        hint = QLabel("")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setStyleSheet("color: rgba(17,24,39,0.65); font-size:12px;")
        if buy_price is not None and sell_price is not None and cur_price is not None:
            to_buy = abs(cur_price - buy_price)
            to_sell = abs(sell_price - cur_price)
            if to_buy < to_sell:
                hint.setText(f"距离买入点 {to_buy:.2f} 元")
                hint.setStyleSheet("color:#059669; font-weight:600; font-size:12px;")
            else:
                hint.setText(f"距离卖出点 {to_sell:.2f} 元")
                hint.setStyleSheet("color:#dc2626; font-weight:600; font-size:12px;")
        v.addWidget(hint)

        root.addWidget(range_box)


class SignalsPage(QWidget):
    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self.pool = QThreadPool.globalInstance()
        self.timer = QTimer(self)
        self.timer.setInterval(10000)
        self.timer.timeout.connect(self.refresh)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("策略信号"), 1)
        self.btn_auto = QPushButton("自动刷新：开")
        self.btn_auto.clicked.connect(self.toggle_auto)
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.clicked.connect(self.refresh)
        top.addWidget(self.btn_auto)
        top.addWidget(self.btn_refresh)
        root.addLayout(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        root.addWidget(self.scroll, 1)

        self.container = QWidget()
        self.vbox = QVBoxLayout(self.container)
        self.vbox.setContentsMargins(0, 0, 0, 0)
        self.vbox.setSpacing(10)
        self.vbox.addStretch(1)
        self.scroll.setWidget(self.container)

        self.timer.start()
        self.refresh()

    def toggle_auto(self) -> None:
        if self.timer.isActive():
            self.timer.stop()
            self.btn_auto.setText("自动刷新：关")
        else:
            self.timer.start()
            self.btn_auto.setText("自动刷新：开")

    def refresh(self) -> None:
        self.btn_refresh.setEnabled(False)

        def _job():
            return self.api.get_json("/api/signals")

        worker = Worker(_job)
        worker.signals.finished.connect(self._render)
        worker.signals.error.connect(self._error)
        self.pool.start(worker)

    def _clear_cards(self) -> None:
        while self.vbox.count():
            item = self.vbox.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _render(self, data: dict) -> None:
        self.btn_refresh.setEnabled(True)
        items = (data.get("strategies") or []) if data.get("ok") else []

        self._clear_cards()
        if not items:
            empty = QLabel("暂无策略信号")
            empty.setStyleSheet("color: rgba(17,24,39,0.65); padding: 6px;")
            self.vbox.addWidget(empty)
            self.vbox.addStretch(1)
            return

        for it in items:
            card = _SignalCard(it)
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
            self.vbox.addWidget(card)
        self.vbox.addStretch(1)

    def _error(self, msg: str) -> None:
        self.btn_refresh.setEnabled(True)
        QMessageBox.warning(self, "错误", msg)
