# -*- coding: utf-8 -*-
import os
import sys
from pathlib import Path

# 允许直接运行 `python desktop_gui/main.py`
# 把项目根目录加入 sys.path，确保 `import desktop_gui` 可用
_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from PyQt6.QtWidgets import QApplication

from desktop_gui.app import StockMonitorApp


def main() -> int:
    base_url = os.getenv("STOCKMONITOR_BASE_URL", "http://111.228.42.165:81").rstrip("/")
    app = QApplication(sys.argv)
    window = StockMonitorApp(base_url=base_url)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
