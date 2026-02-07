# -*- coding: utf-8 -*-
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from PyQt6.QtCore import QThreadPool, QTimer
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDoubleSpinBox,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from desktop_gui.api import ApiClient
from desktop_gui.workers import Worker


class ActivityPage(QWidget):
    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self.pool = QThreadPool.globalInstance()
        self.timer = QTimer(self)
        self.timer.setInterval(10000)
        self.timer.timeout.connect(self.refresh_signals)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("异动监控"), 1)
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.clicked.connect(self.refresh_all)
        top.addWidget(self.btn_refresh)
        root.addLayout(top)

        body = QHBoxLayout()

        left = QVBoxLayout()
        left.addWidget(QLabel("实时信号"))
        self.table_signals = QTableWidget(0, 4)
        self.table_signals.setHorizontalHeaderLabels(["时间", "代码", "名称", "内容"])
        self.table_signals.verticalHeader().setVisible(False)
        self.table_signals.setAlternatingRowColors(True)
        self.table_signals.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table_signals.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        left.addWidget(self.table_signals, 1)
        body.addLayout(left, 3)

        right = QVBoxLayout()
        right.addWidget(QLabel("阈值配置"))

        addbar = QHBoxLayout()
        self.cb_candidates = QComboBox()
        self.cb_candidates.addItem("选择股票…", "")
        self.spin_price = QDoubleSpinBox()
        self.spin_price.setDecimals(2)
        self.spin_price.setRange(0.1, 50.0)
        self.spin_price.setSingleStep(0.1)
        self.spin_price.setValue(1.5)
        self.btn_add = QPushButton("添加")
        self.btn_add.setObjectName("PrimaryButton")
        self.btn_add.clicked.connect(self.add_config)
        addbar.addWidget(self.cb_candidates, 1)
        addbar.addWidget(QLabel("阈值"))
        addbar.addWidget(self.spin_price)
        addbar.addWidget(self.btn_add)
        right.addLayout(addbar)

        self.table_cfg = QTableWidget(0, 4)
        self.table_cfg.setHorizontalHeaderLabels(["股票", "阈值(%)", "保存", "删除"])
        self.table_cfg.verticalHeader().setVisible(False)
        self.table_cfg.setAlternatingRowColors(True)
        self.table_cfg.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header_cfg = self.table_cfg.horizontalHeader()
        header_cfg.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header_cfg.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header_cfg.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header_cfg.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table_cfg.setColumnWidth(2, 90)
        self.table_cfg.setColumnWidth(3, 90)
        right.addWidget(self.table_cfg, 1)
        body.addLayout(right, 2)

        root.addLayout(body, 1)

        self.timer.start()
        self.refresh_all()

    def refresh_all(self) -> None:
        self.refresh_signals()
        self.refresh_candidates()
        self.refresh_configs()

    def refresh_signals(self) -> None:
        def _job():
            return self.api.get_json("/api/anomaly/signals", params={"limit": 50})

        worker = Worker(_job)
        worker.signals.finished.connect(self._render_signals)
        worker.signals.error.connect(self._error)
        self.pool.start(worker)

    def refresh_candidates(self) -> None:
        def _job():
            return self.api.get_json("/api/anomaly/candidates")

        worker = Worker(_job)
        worker.signals.finished.connect(self._render_candidates)
        worker.signals.error.connect(self._error)
        self.pool.start(worker)

    def refresh_configs(self) -> None:
        def _job():
            return self.api.get_json("/api/anomaly/configs")

        worker = Worker(_job)
        worker.signals.finished.connect(self._render_configs)
        worker.signals.error.connect(self._error)
        self.pool.start(worker)

    def _fmt_time(self, raw: str) -> str:
        if not raw:
            return "-"
        try:
            if raw.endswith("Z") or "+" in raw:
                dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            else:
                dt = datetime.fromisoformat(raw).replace(tzinfo=timezone.utc)
            sh = dt.astimezone(ZoneInfo("Asia/Shanghai"))
            return sh.strftime("%m-%d %H:%M")
        except Exception:
            return raw

    def _render_signals(self, data: dict) -> None:
        rows = (data.get("data") or []) if data.get("success") else []
        self.table_signals.setRowCount(len(rows))
        for r, s in enumerate(rows):
            self.table_signals.setItem(r, 0, QTableWidgetItem(self._fmt_time(s.get("created_at") or "")))
            self.table_signals.setItem(r, 1, QTableWidgetItem(s.get("code") or ""))
            self.table_signals.setItem(r, 2, QTableWidgetItem(s.get("name") or ""))
            self.table_signals.setItem(r, 3, QTableWidgetItem(s.get("content") or ""))
        self.table_signals.resizeColumnsToContents()

    def _render_candidates(self, data: dict) -> None:
        items = (data.get("data") or []) if data.get("success") else []
        self.cb_candidates.clear()
        self.cb_candidates.addItem("选择股票…", "")
        for it in items:
            code = it.get("code") or ""
            name = it.get("name") or ""
            label = f"{name} ({code})" if name else code
            self.cb_candidates.addItem(label, code)

    def _render_configs(self, data: dict) -> None:
        items = (data.get("data") or []) if data.get("success") else []
        self.table_cfg.setRowCount(len(items))
        for r, cfg in enumerate(items):
            code = cfg.get("code") or ""
            name = cfg.get("name") or ""
            title = f"{name} ({code})" if name else code
            price = float(cfg.get("price_threshold") or 0)
            self.table_cfg.setItem(r, 0, QTableWidgetItem(title))
            self.table_cfg.setItem(r, 1, QTableWidgetItem(f"{price:.2f}"))

            b_save = QPushButton("保存")
            b_save.setObjectName("PrimaryButton")
            b_save.setMinimumWidth(72)
            b_save.setMinimumHeight(28)
            b_save.clicked.connect(lambda _=False, c=code, row=r: self.save_config(c, row))
            self.table_cfg.setCellWidget(r, 2, b_save)

            b_del = QPushButton("删除")
            b_del.setObjectName("DangerButton")
            b_del.setMinimumWidth(72)
            b_del.setMinimumHeight(28)
            b_del.clicked.connect(lambda _=False, c=code: self.delete_config(c))
            self.table_cfg.setCellWidget(r, 3, b_del)

        self.table_cfg.resizeColumnsToContents()
        self.table_cfg.setColumnWidth(2, 90)
        self.table_cfg.setColumnWidth(3, 90)

    def add_config(self) -> None:
        code = self.cb_candidates.currentData() or ""
        if not code:
            QMessageBox.information(self, "提示", "请选择股票")
            return
        price = float(self.spin_price.value())

        def _job():
            return self.api.post_json(
                "/api/anomaly/config",
                {"code": code, "price_threshold": price, "is_enabled": True},
            )

        worker = Worker(_job)
        worker.signals.finished.connect(lambda _res: self.refresh_configs())
        worker.signals.error.connect(self._error)
        self.pool.start(worker)

    def save_config(self, code: str, row: int) -> None:
        try:
            price = float((self.table_cfg.item(row, 1).text() if self.table_cfg.item(row, 1) else "").strip())
        except Exception:
            QMessageBox.warning(self, "错误", "阈值格式不正确")
            return

        def _job():
            return self.api.post_json(
                "/api/anomaly/config",
                {"code": code, "price_threshold": price, "is_enabled": True},
            )

        worker = Worker(_job)
        worker.signals.finished.connect(lambda _res: self.refresh_configs())
        worker.signals.error.connect(self._error)
        self.pool.start(worker)

    def delete_config(self, code: str) -> None:
        ok = QMessageBox.question(self, "确认", f"确定删除 {code} 的监控配置？")
        if ok != QMessageBox.StandardButton.Yes:
            return

        def _job():
            return self.api.delete(f"/api/anomaly/config/{code}")

        worker = Worker(_job)
        worker.signals.finished.connect(lambda _res: self.refresh_configs())
        worker.signals.error.connect(self._error)
        self.pool.start(worker)

    def _error(self, msg: str) -> None:
        QMessageBox.warning(self, "错误", msg)

