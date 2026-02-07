# -*- coding: utf-8 -*-
from __future__ import annotations

from PyQt6.QtCore import QThreadPool, QTimer
from PyQt6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from desktop_gui.api import ApiClient
from desktop_gui.workers import Worker


class AISettingsPage(QWidget):
    def __init__(self, api: ApiClient):
        super().__init__()
        self.api = api
        self.pool = QThreadPool.globalInstance()
        self._status_loading = False
        self.timer = QTimer(self)
        self.timer.setInterval(3000)
        self.timer.timeout.connect(self.refresh_status)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(QLabel("AI 配置"), 1)
        self.btn_auto = QPushButton("自动刷新：开")
        self.btn_auto.clicked.connect(self.toggle_auto)
        self.btn_status = QPushButton("刷新状态")
        self.btn_status.clicked.connect(self.refresh_status)
        top.addWidget(self.btn_auto)
        top.addWidget(self.btn_status)
        root.addLayout(top)

        self.lbl_status = QLabel("状态：-")
        self.lbl_status.setStyleSheet("color: rgba(17,24,39,0.70);")
        root.addWidget(self.lbl_status)

        self.status_detail = QTextBrowser()
        self.status_detail.setMaximumHeight(170)
        self.status_detail.setPlainText("")
        root.addWidget(self.status_detail)

        form = QFormLayout()
        self.le_base_url = QLineEdit()
        self.le_base_url.setPlaceholderText("例如：https://apis.iflow.cn/v1（留空则不修改）")
        self.le_api_key = QLineEdit()
        self.le_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.le_api_key.setPlaceholderText("以 sk- 开头（留空则不修改）")
        form.addRow("OpenAI Base URL：", self.le_base_url)
        form.addRow("API Key：", self.le_api_key)
        root.addLayout(form)

        tip = QLabel("说明：保存后会写入服务器配置（无需重启）。Key 会以明文存储在服务器数据库中，请自行保管。")
        tip.setWordWrap(True)
        tip.setStyleSheet("color: rgba(17,24,39,0.65); font-size: 12px;")
        root.addWidget(tip)

        actions = QHBoxLayout()
        actions.addStretch(1)
        self.btn_save = QPushButton("保存到服务器")
        self.btn_save.setObjectName("PrimaryButton")
        self.btn_save.clicked.connect(self.save)
        actions.addWidget(self.btn_save)
        root.addLayout(actions)

        root.addStretch(1)
        self.refresh_status()
        self.timer.start()

    def toggle_auto(self) -> None:
        if self.timer.isActive():
            self.timer.stop()
            self.btn_auto.setText("自动刷新：关")
        else:
            self.timer.start()
            self.btn_auto.setText("自动刷新：开")

    def refresh_status(self) -> None:
        if self._status_loading:
            return
        self._status_loading = True
        self.btn_status.setEnabled(False)

        def _job():
            return self.api.get_json("/api/ai/status")

        worker = Worker(_job)
        worker.signals.finished.connect(self._render_status)
        worker.signals.error.connect(self._error)
        worker.signals.finished.connect(lambda _res: self._after_status())
        worker.signals.error.connect(lambda _msg: self._after_status())
        self.pool.start(worker)

    def _after_status(self) -> None:
        self._status_loading = False
        self.btn_status.setEnabled(True)

    def _render_status(self, data: dict) -> None:
        enabled = bool(data.get("enabled"))
        base_url = data.get("base_url") or "-"
        has_key = bool(data.get("has_api_key"))
        qsize = data.get("queue_size")
        pending = data.get("pending_count")
        inflight = data.get("inflight_code") or "-"
        inflight_name = data.get("inflight_name") or "-"
        inflight_started_at = data.get("inflight_started_at") or "-"
        last_generated_code = data.get("last_generated_code") or "-"
        last_generated_at = data.get("last_generated_at") or "-"
        last_error_code = data.get("last_error_code") or "-"
        last_error_at = data.get("last_error_at") or "-"
        last_error_message = data.get("last_error_message") or "-"
        template_version = data.get("template_version") or "-"
        self.lbl_status.setText(
            f"状态：{'可用' if enabled else '不可用'} | Base URL：{base_url} | Key：{'已配置' if has_key else '未配置'}"
            + (f" | 队列：{qsize} | 生成中：{inflight}" if qsize is not None else "")
        )

        self.status_detail.setPlainText(
            "\n".join(
                [
                    f"enabled: {enabled}",
                    f"base_url: {base_url}",
                    f"has_api_key: {has_key}",
                    f"queue_size: {qsize}",
                    f"pending_count: {pending}",
                    f"inflight_code: {inflight}",
                    f"inflight_name: {inflight_name}",
                    f"inflight_started_at: {inflight_started_at}",
                    f"last_generated_code: {last_generated_code}",
                    f"last_generated_at: {last_generated_at}",
                    f"last_error_code: {last_error_code}",
                    f"last_error_at: {last_error_at}",
                    f"last_error_message: {last_error_message}",
                    f"template_version: {template_version}",
                ]
            )
        )

        if not self.le_base_url.text().strip():
            if base_url and base_url != "-":
                self.le_base_url.setText(str(base_url))
            else:
                self.le_base_url.setText("https://apis.iflow.cn/v1")

    def save(self) -> None:
        base_url = self.le_base_url.text().strip()
        api_key = self.le_api_key.text().strip()
        payload = {}
        if base_url:
            payload["base_url"] = base_url
        if api_key:
            payload["api_key"] = api_key

        if not payload:
            QMessageBox.information(self, "提示", "Base URL 和 API Key 都为空：没有需要保存的内容")
            return

        self.btn_save.setEnabled(False)

        def _job():
            return self.api.post_json("/api/ai/config", payload)

        worker = Worker(_job)
        worker.signals.finished.connect(self._after_save)
        worker.signals.error.connect(self._error)
        worker.signals.finished.connect(lambda _res: self.btn_save.setEnabled(True))
        worker.signals.error.connect(lambda _msg: self.btn_save.setEnabled(True))
        self.pool.start(worker)

    def _after_save(self, data: dict) -> None:
        if not data.get("ok"):
            QMessageBox.warning(self, "错误", data.get("error") or "保存失败")
            return
        self.le_api_key.setText("")
        QMessageBox.information(self, "成功", "已保存到服务器（不会回显完整 Key）")
        self.refresh_status()

    def _error(self, msg: str) -> None:
        QMessageBox.warning(self, "错误", msg)
