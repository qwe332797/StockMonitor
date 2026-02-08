import sys
from pathlib import Path

from PyQt6.QtCore import QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QFont
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.chart_renderer import render_chart_html
from core.collector_client import SinaCollectorClient
from core.indicators import enrich_records
from core.strategy import analyze_strategy, list_strategy_options


def format_strategy_report(result: dict) -> str:
    lines = [f"策略：{result['strategy_name']}"]
    lines.append(f"信号数：{len(result['points'])}，交易数：{result['entry_count']}")

    extra = result.get("extra") or {}
    if "initial_capital" in extra:
        lines.append(
            f"资金回测：初始 {extra.get('initial_capital')} -> 最终 {extra.get('final_capital')}，"
            f"总盈亏 {extra.get('total_pnl')} ({extra.get('total_pnl_pct')}%)"
        )
    if "stop_loss_pct" in extra:
        lines.append(f"止损阈值：-{extra.get('stop_loss_pct')}%")
    if extra.get("avg_range_pct") is not None:
        lines.append(f"平均振幅(%)：{extra.get('avg_range_pct')}")
    if extra.get("std_return_pct") is not None:
        lines.append(f"收益波动(标准差,%)：{extra.get('std_return_pct')}")
    if "rule_hint" in extra:
        lines.append(f"规则说明：{extra.get('rule_hint')}")
    if "win_rate_exit_rule" in extra:
        lines.append(f"离场规则胜率：{extra.get('win_rate_exit_rule')}%，平均盈亏：{extra.get('avg_pnl_exit_rule')}%")

    lines.append("")
    lines.append("3-5天高点法统计（入场价=当日收盘价）：")
    for hold_day in ("3", "4", "5"):
        item = result["stats"][hold_day]
        if item["count"] == 0:
            lines.append(f"{hold_day}天：无可评估样本")
            continue
        lines.append(f"{hold_day}天：样本{item['count']}，胜率{item['win_rate']}%，平均盈亏{item['avg_pnl']}%")

    lines.append("")
    lines.append("单笔交易：")
    trades = result.get("trades", [])
    if not trades:
        lines.append("暂无交易记录")
    else:
        for index, trade in enumerate(trades, start=1):
            partial_text = ""
            if trade.get("partial_exit_date"):
                partial_text = f" | 分批:{trade.get('partial_exit_date')}@{trade.get('partial_exit_price')}"
            lines.append(
                f"{index}. {trade['entry_date']} -> {trade.get('exit_date') or '-'}"
                f" | 3天:{trade.get('pnl_3d')} | 4天:{trade.get('pnl_4d')} | 5天:{trade.get('pnl_5d')}"
                f" | 离场盈亏:{trade.get('pnl_pct')} | 原因:{trade.get('exit_reason')}{partial_text}"
            )
    return "\n".join(lines)


def format_stoploss_compare_report(compare_items: list[tuple[int, dict]], best_sl: int) -> str:
    lines = ["止损档位对比（同一股票、同一周期、同一数据）", ""]
    if compare_items:
        extra0 = (compare_items[0][1].get("extra") or {})
        if extra0.get("avg_range_pct") is not None or extra0.get("std_return_pct") is not None:
            lines.append(f"平均振幅(%)：{extra0.get('avg_range_pct')} | 收益波动(标准差,%)：{extra0.get('std_return_pct')}")
            lines.append("")

    for sl, result in compare_items:
        extra = result.get("extra") or {}
        ratio = "-"
        try:
            v = float(extra.get("avg_range_pct") or 0.0)
            if v > 0:
                ratio = f"{sl / v:.2f}"
        except Exception:
            ratio = "-"

        lines.append(
            f"- 止损=-{sl}% | 交易数:{extra.get('trade_count')} | 胜率:{extra.get('win_rate_exit_rule')}% | "
            f"平均盈亏:{extra.get('avg_pnl_exit_rule')}% | 最终资金:{extra.get('final_capital')} | 总收益:{extra.get('total_pnl_pct')}% | "
            f"止损/平均振幅:{ratio}"
        )

    lines.append("")
    lines.append(f"最佳档位（按最终资金最大）：止损=-{best_sl}%")
    return "\n".join(lines)


class GenerateWorker(QThread):
    finished_signal = pyqtSignal(str, int, str, dict, str)
    error_signal = pyqtSignal(str)
    status_signal = pyqtSignal(str)

    def __init__(self, strategy_id: str, stop_loss_pct: int, code: str, count: int, scale: int, title: str, output_dir: Path):
        super().__init__()
        self.strategy_id = strategy_id
        self.stop_loss_pct = stop_loss_pct
        self.code = code
        self.count = count
        self.scale = scale
        self.title = title
        self.output_dir = output_dir

    def run(self):
        try:
            self.status_signal.emit("正在抓取历史数据...")
            client = SinaCollectorClient()
            normalized_code = client.normalize_code(self.code)
            if not normalized_code:
                self.error_signal.emit(f"股票代码无效：{self.code}")
                return

            rows = client.fetch_kline(normalized_code, scale=self.scale, count=self.count)
            if not rows:
                self.error_signal.emit(f"抓取失败或无数据：{normalized_code}")
                return

            self.status_signal.emit("正在计算指标与回测...")
            enriched = enrich_records(rows)

            if int(self.stop_loss_pct) == 0:
                compare_items: list[tuple[int, dict]] = []
                per_sl_outputs: dict[int, Path] = {}

                for sl in (1, 2, 3, 4, 5):
                    self.status_signal.emit(f"正在回测止损=-{sl}% ...")
                    result = analyze_strategy(self.strategy_id, normalized_code, enriched, stop_loss_pct=sl)
                    compare_items.append((sl, result))

                    report_text = format_strategy_report(result)
                    output_path = self.output_dir / f"{normalized_code}_{self.strategy_id}_sl{sl}.html"
                    per_sl_outputs[sl] = output_path
                    render_chart_html(
                        code=normalized_code,
                        records=enriched,
                        strategy_points=result["points"],
                        output_path=output_path,
                        title=self.title,
                        strategy_report_text=report_text,
                        strategy_trades=result.get("trades", []),
                    )

                def _final_capital(item: tuple[int, dict]) -> float:
                    extra = (item[1].get("extra") or {})
                    try:
                        return float(extra.get("final_capital") or 0.0)
                    except Exception:
                        return 0.0

                best_sl, best_result = max(compare_items, key=_final_capital)
                compare_report = format_stoploss_compare_report(compare_items, best_sl=best_sl)

                self.status_signal.emit("正在生成对比汇总图表...")
                best_output_path = self.output_dir / f"{normalized_code}_{self.strategy_id}_sl1-5_best{best_sl}.html"
                merged_report = compare_report + "\n\n" + "最佳档位详细回测：" + "\n\n" + format_strategy_report(best_result)
                render_chart_html(
                    code=normalized_code,
                    records=enriched,
                    strategy_points=best_result["points"],
                    output_path=best_output_path,
                    title=self.title,
                    strategy_report_text=merged_report,
                    strategy_trades=best_result.get("trades", []),
                )

                self.finished_signal.emit(
                    normalized_code,
                    len(enriched),
                    str(best_output_path.resolve()),
                    best_result,
                    merged_report,
                )
                return

            strategy_result = analyze_strategy(self.strategy_id, normalized_code, enriched, stop_loss_pct=self.stop_loss_pct)
            strategy_report_text = format_strategy_report(strategy_result)

            self.status_signal.emit("正在生成图表...")
            output_path = self.output_dir / f"{normalized_code}_{self.strategy_id}_sl{self.stop_loss_pct}.html"
            render_chart_html(
                code=normalized_code,
                records=enriched,
                strategy_points=strategy_result["points"],
                output_path=output_path,
                title=self.title,
                strategy_report_text=strategy_report_text,
                strategy_trades=strategy_result.get("trades", []),
            )
            self.finished_signal.emit(
                normalized_code,
                len(enriched),
                str(output_path.resolve()),
                strategy_result,
                strategy_report_text,
            )
        except Exception as exc:
            self.error_signal.emit(f"生成失败：{exc}")


class StockChartWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("StockMonitor 图表工作台")
        self.resize(1120, 820)
        self.setMinimumSize(920, 620)

        self.worker = None
        self.latest_output_path = ""
        self.strategy_options = list_strategy_options()

        app_dir = Path(__file__).resolve().parent
        self.default_output_dir = app_dir / "output"

        root = QWidget()
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        self.setCentralWidget(root)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        root_layout.addWidget(scroll)

        container = QWidget()
        scroll.setWidget(container)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)

        title = QLabel("历史股票数据可视化")
        title.setObjectName("titleLabel")
        title.setFont(QFont("Microsoft YaHei", 22, QFont.Weight.Bold))
        subtitle = QLabel("策略3回测（非上帝视角，仅基于当日及历史数据）")
        subtitle.setObjectName("subtitleLabel")

        form_card = QFrame()
        form_card.setObjectName("panelCard")
        form_layout = QFormLayout(form_card)
        form_layout.setHorizontalSpacing(18)
        form_layout.setVerticalSpacing(12)

        self.strategy_input = QComboBox()
        for strategy_id, label in self.strategy_options:
            self.strategy_input.addItem(label, strategy_id)
        self.strategy_input.setEnabled(False)

        self.stop_loss_input = QComboBox()
        self.stop_loss_input.addItem("一键回测(1%-5%)", 0)
        for value in (1, 2, 3, 4, 5):
            self.stop_loss_input.addItem(str(value), value)
        self.stop_loss_input.setCurrentIndex(self.stop_loss_input.findData(5))

        self.code_input = QLineEdit("000001")
        self.code_input.setPlaceholderText("输入股票代码，例如 000001 或 sz000001")

        self.count_input = QSpinBox()
        self.count_input.setRange(60, 3000)
        self.count_input.setValue(400)

        self.scale_input = QComboBox()
        self.scale_input.addItems(["240", "60", "30", "15", "5"])
        self.scale_input.setCurrentText("240")

        self.title_input = QLineEdit("")
        self.title_input.setPlaceholderText("可选，自定义图表标题")

        self.output_label = QLabel(str(self.default_output_dir))
        self.output_label.setObjectName("pathLabel")

        form_layout.addRow("回测策略", self.strategy_input)
        form_layout.addRow("止损阈值(%)", self.stop_loss_input)
        form_layout.addRow("股票代码", self.code_input)
        form_layout.addRow("数据条数", self.count_input)
        form_layout.addRow("K线周期", self.scale_input)
        form_layout.addRow("图表标题", self.title_input)
        form_layout.addRow("输出目录", self.output_label)

        action_row = QHBoxLayout()
        self.generate_button = QPushButton("生成图表并回测")
        self.open_button = QPushButton("打开图表")
        self.open_button.setEnabled(False)
        action_row.addWidget(self.generate_button)
        action_row.addWidget(self.open_button)
        action_row.addStretch(1)

        status_card = QFrame()
        status_card.setObjectName("statusCard")
        status_layout = QGridLayout(status_card)
        status_layout.setContentsMargins(18, 14, 18, 14)
        status_layout.setHorizontalSpacing(16)
        status_layout.setVerticalSpacing(10)

        self.status_value = QLabel("就绪")
        self.count_value = QLabel("-")
        self.path_value = QLabel("-")
        self.path_value.setObjectName("pathValue")
        self.path_value.setWordWrap(True)

        status_layout.addWidget(QLabel("任务状态"), 0, 0)
        status_layout.addWidget(self.status_value, 0, 1)
        status_layout.addWidget(QLabel("本次条数"), 1, 0)
        status_layout.addWidget(self.count_value, 1, 1)
        status_layout.addWidget(QLabel("图表文件"), 2, 0)
        status_layout.addWidget(self.path_value, 2, 1)

        report_card = QFrame()
        report_card.setObjectName("statusCard")
        report_layout = QVBoxLayout(report_card)
        report_layout.setContentsMargins(18, 14, 18, 14)
        report_layout.setSpacing(8)
        report_layout.addWidget(QLabel("策略回测结果"))

        self.report_text = QTextEdit()
        self.report_text.setReadOnly(True)
        self.report_text.setPlaceholderText("生成后会展示策略统计、胜率与单笔结果。")
        report_layout.addWidget(self.report_text)

        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addWidget(form_card)
        layout.addLayout(action_row)
        layout.addWidget(status_card)
        layout.addWidget(report_card)
        layout.addStretch(1)

        self.generate_button.clicked.connect(self.handle_generate)
        self.open_button.clicked.connect(self.handle_open)
        self._apply_style()

    def _apply_style(self):
        self.setStyleSheet(
            """
            QMainWindow {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                    stop:0 #f8fbff, stop:0.45 #edf3ff, stop:1 #eef2ff);
            }
            QLabel { color: #0f172a; font-size: 14px; }
            QLabel#titleLabel { color: #0b1220; font-size: 30px; font-weight: 700; }
            QLabel#subtitleLabel { color: #334155; font-size: 14px; }
            QFrame#panelCard, QFrame#statusCard {
                background: rgba(255, 255, 255, 0.9);
                border: 1px solid #dbe5ff;
                border-radius: 16px;
            }
            QLineEdit, QSpinBox, QComboBox, QTextEdit {
                min-height: 36px;
                border: 1px solid #cfdcff;
                border-radius: 10px;
                padding: 6px 10px;
                background: #ffffff;
                color: #0f172a;
                font-size: 14px;
            }
            QTextEdit { min-height: 220px; }
            QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QTextEdit:focus {
                border: 2px solid #4f46e5;
            }
            QPushButton {
                min-height: 40px;
                border-radius: 10px;
                font-size: 14px;
                font-weight: 600;
                padding: 0 18px;
            }
            QPushButton#primary {
                background: #1d4ed8;
                color: #ffffff;
                border: none;
            }
            QPushButton#primary:hover { background: #1e40af; }
            QPushButton#secondary {
                background: #ffffff;
                color: #1e40af;
                border: 1px solid #bfd0ff;
            }
            QPushButton#secondary:hover { background: #eff6ff; }
            QPushButton:disabled {
                background: #cbd5e1;
                color: #64748b;
                border: none;
            }
            QLabel#pathLabel, QLabel#pathValue { color: #1d4ed8; }
            """
        )
        self.generate_button.setObjectName("primary")
        self.open_button.setObjectName("secondary")
        self.generate_button.style().polish(self.generate_button)
        self.open_button.style().polish(self.open_button)
        self.generate_button.style().polish(self.generate_button)
        self.open_button.style().polish(self.open_button)

    def handle_generate(self):
        if self.worker and self.worker.isRunning():
            return

        code = self.code_input.text().strip()
        if not code:
            QMessageBox.warning(self, "输入错误", "请先输入股票代码。")
            return

        strategy_id = str(self.strategy_input.currentData())
        stop_loss_pct = int(self.stop_loss_input.currentData())

        self.generate_button.setEnabled(False)
        self.open_button.setEnabled(False)
        self.status_value.setText("处理中")
        self.count_value.setText("-")
        self.path_value.setText("-")
        self.report_text.clear()

        self.worker = GenerateWorker(
            strategy_id=strategy_id,
            stop_loss_pct=stop_loss_pct,
            code=code,
            count=int(self.count_input.value()),
            scale=int(self.scale_input.currentText()),
            title=self.title_input.text().strip(),
            output_dir=self.default_output_dir,
        )
        self.worker.status_signal.connect(self._on_worker_status)
        self.worker.error_signal.connect(self._on_worker_error)
        self.worker.finished_signal.connect(self._on_worker_finished)
        self.worker.finished.connect(self._on_worker_end)
        self.worker.start()

    def handle_open(self):
        if self.latest_output_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.latest_output_path))

    def _on_worker_status(self, text: str):
        self.status_value.setText(text)

    def _on_worker_error(self, text: str):
        self.status_value.setText("失败")
        QMessageBox.critical(self, "生成失败", text)

    def _on_worker_finished(self, code: str, rows: int, output_path: str, strategy_result: dict, report_text: str):
        _ = strategy_result
        self.latest_output_path = output_path
        self.status_value.setText(f"完成（{code}）")
        self.count_value.setText(str(rows))
        self.path_value.setText(output_path)
        self.report_text.setPlainText(report_text)
        self.open_button.setEnabled(True)

    def _on_worker_end(self):
        self.generate_button.setEnabled(True)


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = StockChartWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()