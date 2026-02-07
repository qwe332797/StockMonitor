# -*- coding: utf-8 -*-
from __future__ import annotations

from PyQt6.QtCore import QThreadPool
from PyQt6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)

from desktop_gui.api import ApiClient
from desktop_gui.workers import Worker


class AnalyzeDialog(QDialog):
    def __init__(self, api: ApiClient, code: str, parent=None):
        super().__init__(parent)
        self.api = api
        self.code = code
        self.pool = QThreadPool.globalInstance()

        self.setWindowTitle(f"详情 - {code}")
        self.resize(980, 720)

        root = QVBoxLayout(self)
        top = QHBoxLayout()
        self.title = QLabel(code)
        self.meta = QLabel("")
        self.meta.setStyleSheet("color: rgba(229,231,235,0.7);")
        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.setObjectName("PrimaryButton")
        self.btn_refresh.clicked.connect(lambda: self.load(force_ai=False))
        self.btn_refresh_ai = QPushButton("刷新 AI")
        self.btn_refresh_ai.setObjectName("PrimaryButton")
        self.btn_refresh_ai.clicked.connect(lambda: self.load(force_ai=True))
        top.addWidget(self.title, 1)
        top.addWidget(self.meta)
        top.addWidget(self.btn_refresh)
        top.addWidget(self.btn_refresh_ai)
        root.addLayout(top)

        body = QHBoxLayout()
        left = QVBoxLayout()
        right = QVBoxLayout()
        left.addWidget(QLabel("程序分析"))
        self.program = QTextBrowser()
        left.addWidget(self.program, 1)
        right.addWidget(QLabel("AI 分析"))
        self.ai = QTextBrowser()
        right.addWidget(self.ai, 1)
        body.addLayout(left, 1)
        body.addLayout(right, 1)
        root.addLayout(body, 1)

        self.load(force_ai=False)

    def load(self, force_ai: bool) -> None:
        self.meta.setText("加载中…")

        def _job():
            path = f"/api/analyze/{self.code}"
            if force_ai:
                path += "?force_ai=1"
            return self.api.get_json(path)

        worker = Worker(_job)
        worker.signals.finished.connect(self._render)
        worker.signals.error.connect(self._error)
        self.pool.start(worker)

    def _render(self, data: dict) -> None:
        name = data.get("name") or self.code
        self.title.setText(f"{name} ({self.code})")
        self.meta.setText(
            f"结论：{data.get('decision') or '-'}  评分：{data.get('score') if data.get('score') is not None else '-'}"
        )
        self.program.setPlainText(data.get("report") or "")

        ai = (data.get("ai") or {})
        if not ai.get("enabled"):
            self.ai.setPlainText("AI 未配置或不可用。")
            return
        if ai.get("ok") and ai.get("report_html"):
            self.ai.setHtml(ai.get("report_html"))
            return
        msg = ai.get("error") or "AI 报告暂不可用，可点击“刷新 AI”。"
        if ai.get("generating") or ai.get("queued"):
            msg = "AI 报告生成中，请稍候…"
        self.ai.setPlainText(msg)

    def _error(self, msg: str) -> None:
        self.meta.setText("加载失败")
        self.program.setPlainText(msg)
        self.ai.setPlainText(msg)

