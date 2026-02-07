# StockMonitor 移动端（Flet）
本目录提供一个无需 Android Studio 的移动端实现：
- 本机用 `flet run` 快速验证界面与接口
- 后续可将仓库推到 GitHub，再用 GitHub Actions 云端编译 APK

## 固定后端地址
测试服务端固定为 `http://111.228.42.165:81`（App 内不可修改）。

## 本机运行（Windows）
在项目根目录执行：

```powershell
pip install "flet>=0.80.5" requests
# 推荐：包方式运行（避免导入路径问题）
python -m mobile_flet.main
# 或使用 flet CLI
flet run mobile_flet/main.py
```

浏览器模式（更快验证）：

```powershell
flet run --web mobile_flet/main.py
```

## CI 构建 APK（GitHub Actions）
- 工作流在仓库根目录运行，但 APK 构建命令在 `mobile_flet/` 目录执行。
- 入口模块使用 `main.py`（`--module-name main.py`）。
- 如需本地模拟 CI 构建，可执行：

```powershell
pip install -r mobile_flet/requirements.txt
cd mobile_flet
flet build apk --module-name main.py --project stockmonitor --product StockMonitor --yes
```

## 功能范围（移动端适配）
- 自选：分组筛选、添加、移动分组、删除、详情
- 持仓：概览 + 持仓卡片
- 信号：网格策略卡片 + 进度条（买入点/卖出点区间）
- 异动：异动信号列表 + 异动配置（仅自选/持仓候选下拉添加/删除）
- AI：状态页（队列正在生成/最后错误）
