# Project Memory: StockMonitor

## Server Information
- **Server Name**: `my-server` (Accessible via SSH without password)
- **Role**: Data collection and Database server.

## Docker Containers (as of 2026-02-05)
- `mysql-server`: MySQL database (Port mapping: `33089` -> `3306`).
- `stock-web`: Web service (Port mapping: `81` -> `8000`).
- `stock-collector`: Data collector service (writes market data to MySQL).

## Notes (2026-02-06)
- `stock-web` 与 `stock-collector` 通过 `--link mysql-server:mysql-server` 访问 MySQL（`MYSQL_HOST=mysql-server`）。
- Web 服务新增在线 AI 配置接口：`POST /api/ai/config`（写入 `app_config`，无需重启）。

## Open Ports
- `22`: SSH
- `81`: StockMonitor Web Service
- `33089`: MySQL Service
- `111`: RPC
- `1234`: Custom/Internal service

## Rules & Context
- When referring to "the server" or "database server", always assume `my-server`.
- Web service connects to MySQL on `my-server` via port `33089`.
- **Environment Management**: Any changes to Docker containers on `my-server` (adding, removing, or updating) or changes in open ports must be immediately updated in this `CLAUDE.md` file to ensure project memory accuracy.
- **Project Structure**: New projects must use a `main` program as the entry point. All other code and resources must be categorized and stored in subdirectories.
- **GUI Framework**: Python applications with a GUI must use `PyQt6` by default.
- **Design Style**: Web and GUI interfaces should follow the "UI UX PRO MAX" open-source project style for UI/UX.
- **Reporting Protocol**: After completing a task, provide a concise, simple summary of the problem and the local steps taken to solve it. Avoid unnecessary filler and focus on clarity.
- **Communication Style**: All code and operations are handled by the AI. Do not explain specific code or implementation details to the user; only briefly state what is needed to achieve the functionality.
- **Language Requirement**: All code (comments/docs), AI thinking, and responses must be entirely in Chinese.
