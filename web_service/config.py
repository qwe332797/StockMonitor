import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "database" / "stock_data.db"
LOG_PATH = BASE_DIR / "logs" / "system.log"

# 轻量 .env 读取（无需额外依赖）
# 用途：让配置“永久生效”，不用每次启动都手动设置环境变量。
# 规则：仅在进程环境未设置时才从 .env 注入，避免覆盖外部配置。
def _load_dotenv(path: Path) -> bool:
    try:
        if not path.exists():
            return False
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v
        return True
    except Exception:
        return False


# 兼容两种放置位置：
# - `web_service/.env`（推荐）
# - 项目根目录 `.env`（很多人习惯放在仓库根）
DOTENV_PATHS = [BASE_DIR / ".env", BASE_DIR.parent / ".env"]
DOTENV_LOADED = []
for _p in DOTENV_PATHS:
    if _load_dotenv(_p):
        DOTENV_LOADED.append(str(_p))

# MySQL 配置
MYSQL_CONFIG = {
    'host': os.getenv('MYSQL_HOST', '111.228.42.165'),
    'port': int(os.getenv('MYSQL_PORT', '33089')),
    'user': os.getenv('MYSQL_USER', 'root'),
    'password': os.getenv('MYSQL_PASSWORD', 'Aa332797..'),
    'database': os.getenv('MYSQL_DATABASE', 'stock_monitor'),
    'charset': 'utf8mb4'
}
USE_MYSQL = os.getenv('USE_MYSQL', 'true').lower() in ('true', '1', 'yes')

REFRESH_INTERVAL_OPTIONS = (30, 60)
REFRESH_INTERVAL = int(os.getenv("REFRESH_INTERVAL", "30"))
if REFRESH_INTERVAL not in REFRESH_INTERVAL_OPTIONS:
    REFRESH_INTERVAL = 30

KLINE_5M_COUNT = 1500
KLINE_DAY_COUNT = 100

SINA_REFERER = "https://finance.sina.com.cn/"
EASTMONEY_REFERER = "https://data.eastmoney.com/"

TRADING_SESSION_1 = ("09:30", "11:30")
TRADING_SESSION_2 = ("13:00", "15:00")
TIMEZONE = "Asia/Shanghai"

HTTP_TIMEOUT = 8

# ==============================
# AI 报告（可选）
# ==============================
# 说明：
# - “买入/卖出/持有/观望”结论仍由程序计算（engine/analyzer.py）
# - AI 仅负责把“最近1小时数据 + 程序结论”组织成可读报告
# 默认永久启用（不需要开关）；若未配置 API 地址/Key，则前端会提示“AI未配置”
AI_ENABLED = True
AI_REFRESH_SECONDS = int(os.getenv("AI_REFRESH_SECONDS", "3600"))  # 每只股票最短刷新间隔（秒）

# OpenAI 兼容 API（可接 DeepSeek/通义/心流/本地网关等）
# 兼容你提到的开源项目常用命名：OPENAI_BASE_URL / OPENAI_API_KEY / OPENAI_MODEL / OPENAI_TEMPERATURE
AI_BASE_URL = (os.getenv("AI_BASE_URL") or os.getenv("OPENAI_BASE_URL") or "").rstrip("/")
AI_API_KEY = os.getenv("AI_API_KEY") or os.getenv("OPENAI_API_KEY") or ""
AI_MODEL_PRIMARY = os.getenv("AI_MODEL_PRIMARY") or os.getenv("AI_MODEL") or os.getenv("OPENAI_MODEL") or "qwen3-max"
# 备用模型：主模型失败（网络/限流/服务异常）时自动切换
AI_MODEL_FALLBACK = os.getenv("AI_MODEL_FALLBACK") or "deepseek-r1"
AI_TEMPERATURE = float(os.getenv("AI_TEMPERATURE") or os.getenv("OPENAI_TEMPERATURE") or "0.6")
# 心流/通义等部分模型首包较慢，30s 容易超时导致队列一直失败；默认放宽到 120s（仍可用环境变量覆盖）
AI_REQUEST_TIMEOUT = int(os.getenv("AI_REQUEST_TIMEOUT", "120"))

# ==============================
# 资金流向（可选）
# ==============================
# 说明：
# - 东方财富资金流向API可能因为频率限制或IP封禁而无法访问
# - 设置为 False 可以禁用资金流向功能，避免大量错误日志
# - 禁用后界面中"主力资金"列将显示为"-"
FUND_FLOW_ENABLED = os.getenv("FUND_FLOW_ENABLED", "true").lower() in ("true", "1", "yes")
