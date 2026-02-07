# Web 服务（本地运行）

## 启动

在 `StockMonitor/web_service` 目录下执行：

```powershell
python web_server.py --host 127.0.0.1 --port 8000
```

## AI 配置（解决“AI 未配置或不可用”）

程序会自动读取以下两个位置的 `.env`（二选一即可）：

- `StockMonitor/web_service/.env`（推荐）
- `StockMonitor/.env`（兼容）

最少需要配置：

```ini
AI_BASE_URL=http://你的OpenAI兼容接口/v1
AI_API_KEY=你的key（如果接口不需要key可留空）
```

可参考模板：`web_service/.env.example`。

浏览器打开：

- `http://127.0.0.1:8000/`（自选股）
- `http://127.0.0.1:8000/positions`（持仓）
- `http://127.0.0.1:8000/analyze/sz000559`（详情页示例）

## 卡住/一直加载的快速排查

1. 先看接口是否能返回（任一接口长时间 Pending 都会导致页面一直转圈）：
   - `http://127.0.0.1:8000/api/groups`
   - `http://127.0.0.1:8000/api/positions`
2. 若接口不返回，优先查看 `web_service/logs/web_server.log` 的最新错误信息。
