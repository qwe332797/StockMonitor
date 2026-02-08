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
        bubble_h = 28
        bar_h = 22
        pad_x = 10
        bar_y = bubble_h + 6
        bar_x = pad_x
        bar_w = max(10, w - pad_x * 2)

        grad = QLinearGradient(bar_x, 0, bar_x + bar_w, 0)
        grad.setColorAt(0.0, QColor("#ecfdf5"))
        grad.setColorAt(0.5, QColor("#f1f5f9"))
        grad.setColorAt(1.0, QColor("#fef2f2"))

        painter.setPen(QPen(QColor("#cbd5e1"), 2))
        painter.setBrush(grad)
        painter.drawRoundedRect(bar_x, bar_y, bar_w, bar_h, 11, 11)

        for i in range(1, 30):
            pos = bar_x + bar_w * (i / 30.0)
            is_major = i % 5 == 0
            tick_h = bar_h * (0.60 if is_major else 0.40)
            opacity = 0.40 if is_major else 0.20
            painter.setPen(QPen(QColor(0, 0, 0, int(255 * opacity)), 1))
            painter.drawLine(int(pos), int(bar_y + (bar_h - tick_h) / 2), int(pos), int(bar_y + (bar_h + tick_h) / 2))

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
    def __init__(self, item: dict, highlight: bool = False):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        border_color = "#2563eb" if highlight else "rgba(17,24,39,0.10)"
        self.setStyleSheet(
            f"""
            QFrame {{
              background: #ffffff;
              border: 1px solid {border_color};
              border-radius: 12px;
            }}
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

        if highlight:
            badge = QLabel("金叉命中")
            badge.setStyleSheet(
                "padding:2px 8px; border-radius:10px; color:#ffffff; background:#2563eb; font-size:12px; font-weight:700;"
            )
            head.addWidget(badge)

        pct = QLabel(f"{change_pct:+.2f}%")
        pct.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        pct.setStyleSheet(
            f"font-size: 13px; font-weight: 700; color: {'#ef4444' if change_pct > 0 else ('#16a34a' if change_pct < 0 else 'rgba(17,24,39,0.65)')};"
        )
        head.addWidget(pct)
        root.addLayout(head)

        sub = QLabel(
            f"现价: {current_price}    上沿: {upper}    下沿: {lower}    步长: {step}    下次买入: {next_buy}    下次卖出: {next_sell}"
        )
        sub.setStyleSheet("color: rgba(17,24,39,0.75);")
        sub.setWordWrap(True)
        root.addWidget(sub)

        range_box = QFrame()
        range_box.setStyleSheet("QFrame{background:#f1f5f9; border-radius:12px; padding:12px;}")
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


class _GoldenCrossCard(QFrame):
    def __init__(self, item: dict, on_bought):
        super().__init__()
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet(
            """
            QFrame {
              background: #eff6ff;
              border: 1px solid #93c5fd;
              border-radius: 12px;
            }
            """
        )

        code = item.get("code") or ""
        name = item.get("name") or ""
        signal_date = item.get("signal_date") or "-"
        price = item.get("price")
        ma5 = item.get("ma5")
        dif = item.get("dif")
        dea = item.get("dea")
        group_name = item.get("group_name") or "-"

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(4)

        title = QLabel(f"{name} ({code})")
        title.setStyleSheet("font-size: 14px; font-weight: 700; color: #1e3a8a;")
        root.addWidget(title)

        desc = QLabel(
            f"日期: {signal_date} | 分组: {group_name} | 现价: {price} | MA5: {ma5} | DIF: {dif} | DEA: {dea}"
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #1e40af;")
        root.addWidget(desc)

        plan = QLabel(
            f"平均振幅: {item.get('avg_amplitude_pct')}% | 动态止损: -{item.get('dynamic_stop_loss_pct')}% | "
            f"+3.5%: {item.get('tp35_price')} | +5%: {item.get('tp5_price')} | 止损价: {item.get('stop_price')}"
        )
        plan.setWordWrap(True)
        plan.setStyleSheet("color: #1e3a8a; font-weight: 600;")
        root.addWidget(plan)

        row = QHBoxLayout()
        status_text = "买入窗口内" if item.get("in_buy_window") else "非买入窗口(14:50-14:57)"
        status = QLabel(status_text)
        status.setStyleSheet("color: #1f2937;")
        btn = QPushButton("我已买入，给出卖出挂单")
        btn.setObjectName("PrimaryButton")
        btn.clicked.connect(lambda: on_bought(item))
        row.addWidget(status, 1)
        row.addWidget(btn)
        root.addLayout(row)


class SignalsPage(QWidget):
    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self.pool = QThreadPool.globalInstance()
        self.timer = QTimer(self)
        self.timer.setInterval(10000)
        self.timer.timeout.connect(self.refresh)
        self.scan_hit_codes: set[str] = set()
        self._notified_hits: set[str] = set()

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("策略信号"), 1)
        self.btn_auto = QPushButton("自动刷新：开")
        self.btn_auto.clicked.connect(self.toggle_auto)
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_scan = QPushButton("立即扫描金叉")
        self.btn_scan.setObjectName("PrimaryButton")
        self.btn_scan.clicked.connect(self.scan_golden_cross)
        top.addWidget(self.btn_auto)
        top.addWidget(self.btn_refresh)
        top.addWidget(self.btn_scan)
        root.addLayout(top)

        self.scan_summary = QLabel("金叉扫描：未执行")
        self.scan_summary.setStyleSheet("color: rgba(17,24,39,0.75); padding: 2px 0;")
        root.addWidget(self.scan_summary)

        self.scan_panel = QFrame()
        self.scan_panel.setFrameShape(QFrame.Shape.NoFrame)
        self.scan_panel.setStyleSheet(
            """
            QFrame {
              background: rgba(37,99,235,0.08);
              border: 1px solid rgba(37,99,235,0.25);
              border-radius: 12px;
            }
            """
        )
        self.scan_layout = QVBoxLayout(self.scan_panel)
        self.scan_layout.setContentsMargins(10, 8, 10, 8)
        self.scan_layout.setSpacing(8)
        root.addWidget(self.scan_panel)
        self._render_scan_results([])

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
        self.scan_golden_cross(silent=True)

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
        self.scan_golden_cross(silent=True)

    def scan_golden_cross(self, silent: bool = False) -> None:
        self.btn_scan.setEnabled(False)
        if not silent:
            self.scan_summary.setText("金叉扫描：执行中...")

        def _job():
            return self.api.get_json("/api/signals/golden-cross-scan")

        worker = Worker(_job)
        worker.signals.finished.connect(lambda data: self._on_scan_result(data, silent=silent))
        worker.signals.error.connect(self._on_scan_error)
        self.pool.start(worker)

    def _clear_cards(self) -> None:
        while self.vbox.count():
            item = self.vbox.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _clear_scan_cards(self) -> None:
        while self.scan_layout.count():
            item = self.scan_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _render_scan_results(self, items: list[dict]) -> None:
        self._clear_scan_cards()
        title = QLabel("策略3金叉扫描结果（仅自选股票/ETF）")
        title.setStyleSheet("font-size: 13px; font-weight: 700; color: #1e3a8a;")
        self.scan_layout.addWidget(title)
        if not items:
            empty = QLabel("当前未发现符合“金叉且站上MA5”的标的。")
            empty.setStyleSheet("color: rgba(30,58,138,0.75);")
            self.scan_layout.addWidget(empty)
            return
        for it in items:
            card = _GoldenCrossCard(it, on_bought=self._on_user_bought)
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
            self.scan_layout.addWidget(card)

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
            code = str(it.get("code") or "")
            card = _SignalCard(it, highlight=(code in self.scan_hit_codes))
            card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
            self.vbox.addWidget(card)
        self.vbox.addStretch(1)

    def _on_scan_result(self, data: dict, silent: bool = False) -> None:
        self.btn_scan.setEnabled(True)
        items = data.get("items") or []
        self.scan_hit_codes = {str(item.get("code") or "") for item in items}
        scanned = int(data.get("scanned") or 0)
        count = int(data.get("count") or 0)
        scan_time = data.get("scan_time") or "-"
        in_buy_window = bool(data.get("in_buy_window"))
        self.scan_summary.setText(
            f"金叉扫描：已扫描 {scanned} 个，命中 {count} 个（{scan_time}） | "
            f"{'买入窗口内' if in_buy_window else '非买入窗口'}"
        )
        self._render_scan_results(items)

        # 新命中仅提醒一次，避免重复弹窗轰炸
        new_hits = []
        for item in items:
            key = f"{item.get('code')}@{item.get('signal_date')}"
            if key not in self._notified_hits:
                self._notified_hits.add(key)
                new_hits.append(item)
        if new_hits and (not silent):
            brief = "、".join([f"{x.get('code')}" for x in new_hits[:8]])
            QMessageBox.information(
                self,
                "Code 3.0 买点提醒",
                f"检测到新的买点信号：{brief}\n请在14:50-14:57窗口确认买入。",
            )

    def _on_user_bought(self, item: dict) -> None:
        code = item.get("code") or "-"
        name = item.get("name") or ""
        entry = item.get("price")
        tp35 = item.get("tp35_price")
        tp5 = item.get("tp5_price")
        stop_pct = item.get("dynamic_stop_loss_pct")
        stop_price = item.get("stop_price")
        lines = [
            f"{name} ({code})",
            f"买入参考价：{entry}",
            f"挂单1：{tp35}（T+1起触及+3.5%，先卖50%）",
            f"挂单2：{tp5}（T+1起触及+5%，强制清仓）",
            f"止损：{stop_price}（动态-{stop_pct}%）",
            "若持仓到T+5收盘仍未触发上述条件，14:55强制清仓。",
        ]
        QMessageBox.information(self, "Code 3.0 卖出挂单建议", "\n".join(lines))

    def _on_scan_error(self, msg: str) -> None:
        self.btn_scan.setEnabled(True)
        self.scan_summary.setText("金叉扫描：失败")
        QMessageBox.warning(self, "扫描失败", msg)

    def _error(self, msg: str) -> None:
        self.btn_refresh.setEnabled(True)
        QMessageBox.warning(self, "错误", msg)
