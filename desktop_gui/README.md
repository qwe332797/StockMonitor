# StockMonitor 桌面端（PyQt6）

## 运行

在项目根目录执行：

```powershell
python desktop_gui/main.py
```

默认连接后端：`http://111.228.42.165:81`

临时切换后端可设置环境变量：

```powershell
$env:STOCKMONITOR_BASE_URL="http://127.0.0.1:8000"
python desktop_gui/main.py
```

## AI 配置（心流 iFlow）

桌面端左侧菜单进入 `AI 配置`：
- `OpenAI Base URL`：填写 `https://apis.iflow.cn/v1`
- `API Key`：粘贴你的 Key（每周更新时再次保存即可）

保存后会调用后端接口 `POST /api/ai/config` 写入服务器配置，无需重启。

