import sys
import ctypes
import subprocess
from PyQt6.QtWidgets import QApplication, QMainWindow, QVBoxLayout, QLabel, QWidget
from PyQt6.QtCore import QTimer, Qt

# 定义 Windows API 结构体用于获取空闲时间
class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

def get_idle_duration():
    """获取系统空闲时长（秒）"""
    lastInputInfo = LASTINPUTINFO()
    lastInputInfo.cbSize = ctypes.sizeof(lastInputInfo)
    if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lastInputInfo)):
        # GetTickCount 获取系统启动后的毫秒数
        millis = ctypes.windll.kernel32.GetTickCount() - lastInputInfo.dwTime
        return millis / 1000.0
    return 0

class AutoCloseAssistant(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("StockMonitor 远程连接守护助手")
        self.setFixedSize(350, 150)

        # 界面布局 (UI UX PRO MAX 风格 - 简洁)
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)

        self.status_label = QLabel("守护中：监控系统空闲状态...")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setStyleSheet("font-size: 14px; color: #333;")
        layout.addWidget(self.status_label)

        self.idle_label = QLabel("当前闲置时间: 0s")
        self.idle_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.idle_label.setStyleSheet("font-size: 18px; font-weight: bold; color: #0078D4;")
        layout.addWidget(self.idle_label)

        # 设置阈值：3600秒 (1小时)
        self.idle_threshold = 3600
        self.closed_flag = False

        # 每秒执行一次检查
        self.timer = QTimer()
        self.timer.timeout.connect(self.update_status)
        self.timer.start(1000)

    def update_status(self):
        idle_time = get_idle_duration()
        self.idle_label.setText(f"当前闲置时间: {int(idle_time)}s")

        # 如果闲置超过阈值且尚未执行过关闭操作
        if idle_time >= self.idle_threshold and not self.closed_flag:
            self.execute_cleanup()

        # 如果用户恢复操作，重置标记
        if idle_time < 10:
            self.closed_flag = False
            self.status_label.setText("守护中：监控系统空闲状态...")

    def execute_cleanup(self):
        """强制结束 v2rayN 及其内核进程"""
        self.status_label.setText("检测到长时间闲置，正在关闭 v2rayN...")

        # 需要清理的进程列表
        processes_to_kill = ["v2rayN.exe", "v2ray.exe", "xray.exe", "wv2ray.exe"]

        for proc in processes_to_kill:
            try:
                # 使用 taskkill 强制结束进程树 (/F 强制, /T 结束子进程, /IM 映像名称)
                subprocess.run(["taskkill", "/F", "/T", "/IM", proc],
                               capture_output=True, check=False)
            except Exception:
                pass

        self.closed_flag = True
        self.status_label.setText("状态：已自动关闭软件以恢复远程访问")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    # 设置应用样式
    app.setStyle("Fusion")

    assistant = AutoCloseAssistant()
    assistant.show()
    sys.exit(app.exec())
