# -*- coding: utf-8 -*-
from __future__ import annotations

from PyQt6.QtWidgets import QWidget


def apply_dark_theme(widget: QWidget) -> None:
    widget.setStyleSheet(
        """
        QWidget {
          background: #f6f7fb;
          color: #111827;
          font-size: 13px;
        }
        QLabel#Metrics {
          color: rgba(17,24,39,0.75);
          font-size: 12px;
        }
        QFrame#Sidebar {
          background: #ffffff;
          border: 1px solid rgba(17,24,39,0.10);
          border-radius: 14px;
        }
        QLabel#SidebarTitle {
          font-size: 18px;
          font-weight: 700;
          color: #111827;
        }
        QLabel#SidebarMeta {
          font-size: 11px;
          color: rgba(17,24,39,0.65);
        }
        QPushButton#NavButton {
          background: #ffffff;
          border: 1px solid rgba(17,24,39,0.10);
          border-radius: 10px;
          padding: 10px 10px;
          text-align: left;
        }
        QPushButton#NavButton[active="true"] {
          background: rgba(99,102,241,0.12);
          border: 1px solid rgba(99,102,241,0.45);
        }
        QPushButton#TabButton {
          background: #ffffff;
          border: 1px solid rgba(17,24,39,0.10);
          border-radius: 999px;
          padding: 6px 12px;
        }
        QPushButton#TabButton:checked {
          background: rgba(99,102,241,0.14);
          border: 1px solid rgba(99,102,241,0.55);
        }
        QPushButton {
          background: #ffffff;
          border: 1px solid rgba(17,24,39,0.12);
          border-radius: 10px;
          padding: 6px 10px;
          color: #111827;
        }
        QPushButton:hover {
          background: rgba(17,24,39,0.04);
        }
        QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
          background: #ffffff;
          border: 1px solid rgba(17,24,39,0.12);
          border-radius: 10px;
          padding: 8px 10px;
        }
        QComboBox::drop-down { border: 0px; }
        QTableWidget {
          background: #ffffff;
          border: 1px solid rgba(17,24,39,0.10);
          border-radius: 12px;
          gridline-color: rgba(17,24,39,0.06);
        }
        QTableWidget::item {
          background: #ffffff;
          color: #111827;
          padding: 4px 6px;
        }
        QTableWidget::item:alternate {
          background: #f3f4f6;
        }
        QTableWidget::item:selected {
          background: rgba(59,130,246,0.18);
          color: #111827;
        }
        QTableCornerButton::section {
          background: #f3f4f6;
          border: 0px;
        }
        QHeaderView::section {
          background: #f3f4f6;
          padding: 8px;
          border: 0px;
          color: rgba(17,24,39,0.85);
          font-weight: 600;
        }
        QPushButton#PrimaryButton {
          background: rgba(99,102,241,0.90);
          border: 1px solid rgba(99,102,241,0.95);
          border-radius: 10px;
          padding: 7px 12px;
          font-weight: 700;
          color: #ffffff;
        }
        QPushButton#DangerButton {
          background: rgba(239,68,68,0.90);
          border: 1px solid rgba(239,68,68,0.95);
          border-radius: 10px;
          padding: 7px 12px;
          font-weight: 700;
          color: #ffffff;
        }
        QTextBrowser {
          background: #ffffff;
          border: 1px solid rgba(17,24,39,0.10);
          border-radius: 12px;
          padding: 10px;
        }
        """
    )
