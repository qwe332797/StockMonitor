# -*- coding: utf-8 -*-
from __future__ import annotations

from PyQt6.QtCore import Qt, QThreadPool
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QAbstractItemView,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from desktop_gui.api import ApiClient
from desktop_gui.pages.analyze import AnalyzeDialog
from desktop_gui.workers import Worker


class GroupEditDialog(QDialog):
    def __init__(self, groups: list[str], current: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("修改分组")
        self.resize(360, 140)
        self.group = ""

        v = QVBoxLayout(self)
        form = QFormLayout()
        self.cb = QComboBox()
        self.cb.addItem("（无分组）", "")
        for g in groups:
            self.cb.addItem(g, g)
        idx = self.cb.findData(current or "")
        if idx >= 0:
            self.cb.setCurrentIndex(idx)
        self.le = QLineEdit()
        self.le.setPlaceholderText("可直接输入新分组名（可留空表示无分组）")
        form.addRow("选择分组：", self.cb)
        form.addRow("或输入：", self.le)
        v.addLayout(form)
        btns = QHBoxLayout()
        ok = QPushButton("保存")
        ok.setObjectName("PrimaryButton")
        cancel = QPushButton("取消")
        cancel.clicked.connect(self.reject)
        ok.clicked.connect(self._ok)
        btns.addStretch(1)
        btns.addWidget(cancel)
        btns.addWidget(ok)
        v.addLayout(btns)

    def _ok(self):
        text = self.le.text().strip()
        self.group = text if text else (self.cb.currentData() or "")
        self.accept()


class WatchlistPage(QWidget):
    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self.pool = QThreadPool.globalInstance()

        self.current_group = "全部"
        self.all_groups: list[str] = []
        self.all_data: list[dict] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        header = QHBoxLayout()
        header.addWidget(QLabel("自选股管理"), 1)
        self.input_keyword = QLineEdit()
        self.input_keyword.setPlaceholderText("代码/名称 (例如 600519)")
        self.input_group = QLineEdit()
        self.input_group.setPlaceholderText("分组（可空）")
        self.btn_add = QPushButton("添加")
        self.btn_add.setObjectName("PrimaryButton")
        self.btn_add.clicked.connect(self.add_stock)
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.clicked.connect(self.refresh_all)
        header.addWidget(self.input_keyword)
        header.addWidget(self.input_group)
        header.addWidget(self.btn_add)
        header.addWidget(self.btn_refresh)
        root.addLayout(header)

        grp = QHBoxLayout()
        self.input_new_group = QLineEdit()
        self.input_new_group.setPlaceholderText("新建分组名")
        self.btn_create_group = QPushButton("创建分组")
        self.btn_create_group.setObjectName("PrimaryButton")
        self.btn_create_group.clicked.connect(self.create_group)
        self.cb_delete_group = QComboBox()
        self.cb_delete_group.addItem("选择要删除的分组…", "")
        self.btn_delete_group = QPushButton("删除分组")
        self.btn_delete_group.setObjectName("DangerButton")
        self.btn_delete_group.clicked.connect(self.delete_group)
        grp.addWidget(self.input_new_group)
        grp.addWidget(self.btn_create_group)
        grp.addSpacing(10)
        grp.addWidget(self.cb_delete_group)
        grp.addWidget(self.btn_delete_group)
        root.addLayout(grp)

        root.addWidget(QLabel("分组"))
        self.tab_group = QButtonGroup(self)
        self.tab_group.setExclusive(True)
        self.tab_bar = QWidget()
        self.tab_layout = QHBoxLayout(self.tab_bar)
        self.tab_layout.setContentsMargins(0, 0, 0, 0)
        self.tab_layout.setSpacing(8)
        self.tab_layout.addStretch(1)
        self.tab_scroll = QScrollArea()
        self.tab_scroll.setWidgetResizable(True)
        self.tab_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.tab_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tab_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.tab_scroll.setWidget(self.tab_bar)
        root.addWidget(self.tab_scroll)

        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["代码", "名称", "分组", "现价", "涨跌%", "RSI", "建议", "操作"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(7, 240)
        root.addWidget(self.table, 1)

        self.refresh_all()

    def _set_group(self, g: str) -> None:
        if not g:
            return
        self.current_group = g
        self.render_table()

    def refresh_all(self) -> None:
        self.btn_refresh.setEnabled(False)

        def _job():
            wl = self.api.get_json("/api/watchlist")
            groups = self.api.get_json("/api/groups")
            return {"watchlist": wl, "groups": groups}

        worker = Worker(_job)
        worker.signals.finished.connect(self._on_refresh)
        worker.signals.error.connect(self._on_error)
        self.pool.start(worker)

    def _on_refresh(self, payload: dict) -> None:
        self.btn_refresh.setEnabled(True)
        self.all_data = payload.get("watchlist") or []
        self.all_groups = payload.get("groups") or []

        group_set = {"全部"}
        for g in self.all_groups:
            if g and str(g).strip():
                group_set.add(str(g))
        for item in self.all_data:
            g = (item.get("group_name") or "").strip()
            if g:
                group_set.add(g)

        groups = sorted(group_set)
        self._render_tabs(groups)

        self.cb_delete_group.clear()
        self.cb_delete_group.addItem("选择要删除的分组…", "")
        for g in groups:
            if g != "全部":
                self.cb_delete_group.addItem(g, g)

        self.render_table()

    def _render_tabs(self, groups: list[str]) -> None:
        while self.tab_layout.count():
            item = self.tab_layout.takeAt(0)
            w = item.widget()
            if w:
                w.deleteLater()
        self.tab_layout.addStretch(1)
        for g in groups:
            btn = QPushButton(g)
            btn.setObjectName("TabButton")
            btn.setCheckable(True)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, name=g: self._set_group(name))
            self.tab_group.addButton(btn)
            if g == self.current_group:
                btn.setChecked(True)
            self.tab_layout.insertWidget(self.tab_layout.count() - 1, btn)

    def _on_error(self, msg: str) -> None:
        self.btn_refresh.setEnabled(True)
        QMessageBox.warning(self, "错误", msg)

    def render_table(self) -> None:
        rows = (
            self.all_data
            if self.current_group == "全部"
            else [x for x in self.all_data if (x.get("group_name") or "") == self.current_group]
        )
        # 按“今日涨跌幅”排序（同一分组内）。无涨跌幅的排到最后。
        def _sort_key(it: dict) -> float:
            v = it.get("change_pct")
            try:
                return float(v)
            except Exception:
                return float("-inf")

        rows = sorted(rows, key=_sort_key, reverse=True)
        self.table.setRowCount(len(rows))
        for r, item in enumerate(rows):
            code = item.get("code") or ""
            name = item.get("name") or ""
            group = item.get("group_name") or ""
            price = item.get("price")
            change = item.get("change_pct")
            rsi = item.get("rsi")
            advice = item.get("advice") or ""

            self.table.setItem(r, 0, QTableWidgetItem(code))
            self.table.setItem(r, 1, QTableWidgetItem(name))
            self.table.setItem(r, 2, QTableWidgetItem(group if group else "-"))
            self.table.setItem(r, 3, QTableWidgetItem(f"{price:.2f}" if isinstance(price, (int, float)) else (str(price) if price is not None else "-")))
            it_change = QTableWidgetItem(f"{change:+.2f}%" if isinstance(change, (int, float)) else "-")
            # A股习惯：红涨绿跌
            if isinstance(change, (int, float)):
                if change > 0:
                    it_change.setForeground(QColor(220, 38, 38))  # red
                elif change < 0:
                    it_change.setForeground(QColor(22, 163, 74))  # green
            self.table.setItem(r, 4, it_change)
            self.table.setItem(r, 5, QTableWidgetItem(f"{rsi:.2f}" if isinstance(rsi, (int, float)) else "-"))
            self.table.setItem(r, 6, QTableWidgetItem(advice))

            w = QWidget()
            h = QHBoxLayout(w)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(6)
            b_detail = QPushButton("详情")
            b_detail.setMinimumHeight(30)
            b_detail.setMinimumWidth(58)
            b_detail.clicked.connect(lambda _=False, c=code: self.open_detail(c))
            b_group = QPushButton("分组")
            b_group.setMinimumHeight(30)
            b_group.setMinimumWidth(58)
            b_group.clicked.connect(lambda _=False, c=code, g=group: self.edit_group(c, g))
            b_del = QPushButton("删除")
            b_del.setObjectName("DangerButton")
            b_del.setMinimumHeight(30)
            b_del.setMinimumWidth(58)
            b_del.clicked.connect(lambda _=False, c=code: self.remove_stock(c))
            h.addWidget(b_detail)
            h.addWidget(b_group)
            h.addWidget(b_del)
            self.table.setCellWidget(r, 7, w)
            self.table.setRowHeight(r, 44)

        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(7, 240)

    def add_stock(self) -> None:
        keyword = self.input_keyword.text().strip()
        group = self.input_group.text().strip()
        if not keyword:
            QMessageBox.information(self, "提示", "请输入股票代码或名称")
            return

        self.btn_add.setEnabled(False)

        def _job():
            return self.api.post_json("/api/watchlist", {"keyword": keyword, "group_name": group})

        worker = Worker(_job)
        worker.signals.finished.connect(lambda _res: self._after_mutation())
        worker.signals.error.connect(self._on_error)
        worker.signals.finished.connect(lambda _res: self.btn_add.setEnabled(True))
        worker.signals.error.connect(lambda _msg: self.btn_add.setEnabled(True))
        self.pool.start(worker)

    def create_group(self) -> None:
        name = self.input_new_group.text().strip()
        if not name:
            QMessageBox.information(self, "提示", "请输入分组名")
            return

        self.btn_create_group.setEnabled(False)

        def _job():
            return self.api.post_json("/api/watchlist", {"keyword": "", "group_name": name})

        worker = Worker(_job)
        worker.signals.finished.connect(lambda _res: self._after_mutation(clear_group_input=True))
        worker.signals.error.connect(self._on_error)
        worker.signals.finished.connect(lambda _res: self.btn_create_group.setEnabled(True))
        worker.signals.error.connect(lambda _msg: self.btn_create_group.setEnabled(True))
        self.pool.start(worker)

    def delete_group(self) -> None:
        name = self.cb_delete_group.currentData() or ""
        if not name:
            QMessageBox.information(self, "提示", "请选择要删除的分组")
            return
        ok = QMessageBox.question(
            self,
            "确认",
            f"确定删除分组「{name}」？删除后该组股票会变为无分组（仅显示在“全部”）。",
        )
        if ok != QMessageBox.StandardButton.Yes:
            return

        def _job():
            return self.api.delete(f"/api/groups/{name}")

        worker = Worker(_job)
        worker.signals.finished.connect(lambda _res: self._after_mutation(reset_group=True))
        worker.signals.error.connect(self._on_error)
        self.pool.start(worker)

    def edit_group(self, code: str, current: str) -> None:
        dlg = GroupEditDialog(groups=self.all_groups, current=current, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        def _job():
            return self.api.post_json("/api/watchlist/group", {"code": code, "group_name": dlg.group})

        worker = Worker(_job)
        worker.signals.finished.connect(lambda _res: self._after_mutation())
        worker.signals.error.connect(self._on_error)
        self.pool.start(worker)

    def remove_stock(self, code: str) -> None:
        ok = QMessageBox.question(self, "确认", f"确定删除 {code}？")
        if ok != QMessageBox.StandardButton.Yes:
            return

        def _job():
            return self.api.delete(f"/api/watchlist/{code}")

        worker = Worker(_job)
        worker.signals.finished.connect(lambda _res: self._after_mutation())
        worker.signals.error.connect(self._on_error)
        self.pool.start(worker)

    def open_detail(self, code: str) -> None:
        dlg = AnalyzeDialog(api=self.api, code=code, parent=self)
        dlg.exec()

    def _after_mutation(self, clear_group_input: bool = False, reset_group: bool = False) -> None:
        if clear_group_input:
            self.input_new_group.setText("")
        if reset_group:
            self.current_group = "全部"
        self.input_keyword.setText("")
        self.input_group.setText("")
        self.refresh_all()
