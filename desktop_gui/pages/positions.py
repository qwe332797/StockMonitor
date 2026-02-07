# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from PyQt6.QtCore import QThreadPool, QTimer
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from desktop_gui.api import ApiClient
from desktop_gui.workers import Worker


@dataclass
class TradeRequest:
    code: str
    price: float
    quantity: int
    strategy_type: str = "Manual"


class TradeDialog(QDialog):
    def __init__(self, mode: str, code: str, ref_price: Optional[float], ref_qty: Optional[int], parent=None):
        super().__init__(parent)
        self.mode = mode  # BUY/SELL
        self.code = code
        self.setWindowTitle("买入" if mode == "BUY" else "卖出")
        self.resize(360, 160)

        v = QVBoxLayout(self)
        form = QFormLayout()
        self.le_price = QLineEdit("" if ref_price is None else str(ref_price))
        self.le_qty = QLineEdit("" if ref_qty is None else str(ref_qty))
        form.addRow("代码：", QLabel(code))
        form.addRow("价格：", self.le_price)
        form.addRow("数量：", self.le_qty)
        v.addLayout(form)

        btns = QHBoxLayout()
        ok = QPushButton("确认")
        ok.setObjectName("PrimaryButton")
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self.accept)
        btns.addStretch(1)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        v.addLayout(btns)

    def payload(self) -> TradeRequest:
        return TradeRequest(
            code=self.code,
            price=float(self.le_price.text().strip()),
            quantity=int(float(self.le_qty.text().strip())),
        )


class PositionsPage(QWidget):
    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self.pool = QThreadPool.globalInstance()
        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self.refresh)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("持仓概览"), 1)
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_auto = QPushButton("自动刷新：关")
        self.btn_auto.clicked.connect(self.toggle_auto)
        top.addWidget(self.btn_auto)
        top.addWidget(self.btn_refresh)
        root.addLayout(top)

        self.metrics = QLabel("")
        self.metrics.setObjectName("Metrics")
        root.addWidget(self.metrics)

        root.addWidget(QLabel("持仓列表"))
        self.table_hold = QTableWidget(0, 10)
        self.table_hold.setHorizontalHeaderLabels(
            ["代码", "名称", "数量", "成本", "现价", "市值", "今日盈亏", "总盈亏(%)", "下次买入", "操作"]
        )
        self.table_hold.verticalHeader().setVisible(False)
        self.table_hold.verticalHeader().setDefaultSectionSize(44)
        self.table_hold.setAlternatingRowColors(True)
        self.table_hold.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header_hold = self.table_hold.horizontalHeader()
        header_hold.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header_hold.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header_hold.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header_hold.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header_hold.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header_hold.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        header_hold.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        header_hold.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        header_hold.setSectionResizeMode(8, QHeaderView.ResizeMode.ResizeToContents)
        header_hold.setSectionResizeMode(9, QHeaderView.ResizeMode.Fixed)
        self.table_hold.setColumnWidth(9, 240)
        root.addWidget(self.table_hold, 1)

        root.addWidget(QLabel("已清仓历史"))
        self.table_clear = QTableWidget(0, 6)
        self.table_clear.setHorizontalHeaderLabels(["代码", "名称", "卖出均价", "卖出时间", "现价", "操作"])
        self.table_clear.verticalHeader().setVisible(False)
        self.table_clear.verticalHeader().setDefaultSectionSize(44)
        self.table_clear.setAlternatingRowColors(True)
        self.table_clear.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header_clear = self.table_clear.horizontalHeader()
        header_clear.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header_clear.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header_clear.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header_clear.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header_clear.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        header_clear.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self.table_clear.setColumnWidth(5, 120)
        root.addWidget(self.table_clear, 1)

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
            return self.api.get_json("/api/positions")

        worker = Worker(_job)
        worker.signals.finished.connect(self._render)
        worker.signals.error.connect(self._error)
        self.pool.start(worker)

    def _render(self, data: dict) -> None:
        self.btn_refresh.setEnabled(True)
        self.metrics.setText(
            f"总市值：{data.get('total_market_value', 0)}   "
            f"总成本：{data.get('total_cost_value', 0)}   "
            f"今日盈亏：{data.get('total_today_pnl', 0)}   "
            f"总盈亏：{data.get('total_pnl', 0)} ({data.get('total_pnl_pct', 0)}%)"
        )

        holdings = data.get("positions") or []
        self.table_hold.setRowCount(len(holdings))
        for r, p in enumerate(holdings):
            code = p.get("code") or ""
            self.table_hold.setItem(r, 0, QTableWidgetItem(code))
            self.table_hold.setItem(r, 1, QTableWidgetItem(p.get("name") or ""))
            self.table_hold.setItem(r, 2, QTableWidgetItem(str(p.get("quantity") or "")))
            self.table_hold.setItem(r, 3, QTableWidgetItem(str(p.get("avg_cost") or "")))
            self.table_hold.setItem(r, 4, QTableWidgetItem(str(p.get("price") or "")))
            self.table_hold.setItem(r, 5, QTableWidgetItem(str(p.get("market_value") or "")))
            self.table_hold.setItem(r, 6, QTableWidgetItem(str(p.get("today_pnl") or "")))
            self.table_hold.setItem(r, 7, QTableWidgetItem(str(p.get("pnl_pct") or "")))
            self.table_hold.setItem(r, 8, QTableWidgetItem(str(p.get("grid_next_buy") or "")))

            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(6)
            b_buy = QPushButton("加仓")
            b_buy.setMinimumHeight(30)
            b_buy.setMinimumWidth(58)
            b_buy.clicked.connect(lambda _=False, c=code, pr=p.get("price"): self.trade("BUY", c, pr, 100))
            b_sell = QPushButton("卖出")
            b_sell.setMinimumHeight(30)
            b_sell.setMinimumWidth(58)
            b_sell.clicked.connect(
                lambda _=False, c=code, pr=p.get("price"), q=p.get("quantity"): self.trade("SELL", c, pr, q)
            )
            b_del = QPushButton("删除")
            b_del.setObjectName("DangerButton")
            b_del.setMinimumHeight(30)
            b_del.setMinimumWidth(58)
            b_del.clicked.connect(lambda _=False, c=code: self.delete_position(c))
            h.addWidget(b_buy)
            h.addWidget(b_sell)
            h.addWidget(b_del)
            self.table_hold.setCellWidget(r, 9, w)
            self.table_hold.setRowHeight(r, 44)

        cleared = data.get("cleared") or []
        self.table_clear.setRowCount(len(cleared))
        for r, p in enumerate(cleared):
            code = p.get("code") or ""
            self.table_clear.setItem(r, 0, QTableWidgetItem(code))
            self.table_clear.setItem(r, 1, QTableWidgetItem(p.get("name") or ""))
            self.table_clear.setItem(r, 2, QTableWidgetItem(str(p.get("sell_price") or "")))
            self.table_clear.setItem(r, 3, QTableWidgetItem(str(p.get("last_sell_time") or "")))
            self.table_clear.setItem(r, 4, QTableWidgetItem(str(p.get("price") or "")))
            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            b_buy = QPushButton("买回")
            b_buy.setMinimumHeight(30)
            b_buy.setMinimumWidth(58)
            b_buy.clicked.connect(lambda _=False, c=code, pr=p.get("price"): self.trade("BUY", c, pr, 100))
            h.addWidget(b_buy)
            self.table_clear.setCellWidget(r, 5, w)
            self.table_clear.setRowHeight(r, 44)

        self.table_hold.setColumnWidth(9, 240)
        self.table_clear.setColumnWidth(5, 120)

    def _error(self, msg: str) -> None:
        self.btn_refresh.setEnabled(True)
        QMessageBox.warning(self, "错误", msg)

    def trade(self, mode: str, code: str, ref_price: Optional[float], ref_qty: Optional[int]) -> None:
        dlg = TradeDialog(mode=mode, code=code, ref_price=ref_price, ref_qty=ref_qty, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        try:
            payload = dlg.payload()
        except Exception:
            QMessageBox.warning(self, "错误", "请输入正确的价格和数量")
            return

        endpoint = "/api/buy" if mode == "BUY" else "/api/sell"
        data = {"code": payload.code, "price": payload.price, "quantity": payload.quantity}
        if mode == "BUY":
            data["strategy_type"] = payload.strategy_type

        def _job():
            return self.api.post_json(endpoint, data)

        worker = Worker(_job)
        worker.signals.finished.connect(lambda _res: self.refresh())
        worker.signals.error.connect(self._error)
        self.pool.start(worker)

    def delete_position(self, code: str) -> None:
        ok = QMessageBox.question(self, "确认", f"确定删除持仓记录 {code}？")
        if ok != QMessageBox.StandardButton.Yes:
            return

        def _job():
            return self.api.post_json("/api/position/delete", {"code": code})

        worker = Worker(_job)
        worker.signals.finished.connect(lambda _res: self.refresh())
        worker.signals.error.connect(self._error)
        self.pool.start(worker)
