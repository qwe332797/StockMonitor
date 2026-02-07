import json
import threading
from datetime import datetime
from typing import Iterable
import os

# 根据配置选择数据库驱动
from config import USE_MYSQL, MYSQL_CONFIG, DB_PATH

if USE_MYSQL:
    import pymysql
    pymysql.install_as_MySQLdb()

class DBManager:
    def __init__(self, db_path=None):
        self.use_mysql = USE_MYSQL
        self.lock = threading.Lock()

        if self.use_mysql:
            # MySQL 连接
            print(f"[DBManager] 使用 MySQL 数据库: {MYSQL_CONFIG['host']}:{MYSQL_CONFIG['port']}/{MYSQL_CONFIG['database']}")
            self.mysql_config = MYSQL_CONFIG
            self.conn = None
            self._connect_mysql()
        else:
            # SQLite 连接
            import sqlite3
            self.db_path = str(db_path or DB_PATH)
            print(f"[DBManager] 使用 SQLite 数据库: {self.db_path}")
            self.conn = sqlite3.connect(self.db_path, check_same_thread=False)
            self.conn.row_factory = sqlite3.Row

    def _connect_mysql(self):
        """建立 MySQL 连接（支持连接池和重连）"""
        try:
            self.conn = pymysql.connect(
                **self.mysql_config,
                autocommit=False,
                cursorclass=pymysql.cursors.DictCursor
            )
        except Exception as e:
            print(f"MySQL 连接失败: {e}")
            raise

    def _execute(self, sql, params=None):
        """统一的执行接口，自动处理 MySQL 重连"""
        with self.lock:
            try:
                if self.use_mysql:
                    cursor = self.conn.cursor()
                    cursor.execute(sql, params or ())
                    return cursor
                else:
                    return self.conn.execute(sql, params or ())
            except Exception as e:
                if self.use_mysql and "MySQL server has gone away" in str(e):
                    self._connect_mysql()
                    cursor = self.conn.cursor()
                    cursor.execute(sql, params or ())
                    return cursor
                raise

    def _executemany(self, sql, params_list):
        """批量执行"""
        with self.lock:
            if self.use_mysql:
                cursor = self.conn.cursor()
                cursor.executemany(sql, params_list)
            else:
                self.conn.executemany(sql, params_list)

    def _commit(self):
        """提交事务"""
        with self.lock:
            self.conn.commit()

    def init_db(self):
        """初始化数据库（仅 SQLite 需要，MySQL 已在服务器端创建）"""
        if not self.use_mysql:
            # 保持原有的 SQLite 初始化逻辑
            import sqlite3
            with self.lock:
                cur = self.conn.cursor()
                # ... 原有的 CREATE TABLE 语句
                self.conn.commit()

    def ensure_app_config_table(self) -> None:
        """确保 app_config 表存在（支持 MySQL / SQLite）。"""
        if self.use_mysql:
            self._execute(
                """
                CREATE TABLE IF NOT EXISTS app_config (
                    `key` VARCHAR(128) NOT NULL,
                    value TEXT,
                    updated_at DATETIME,
                    PRIMARY KEY (`key`)
                ) CHARACTER SET utf8mb4
                """
            )
        else:
            self._execute(
                """
                CREATE TABLE IF NOT EXISTS app_config (
                    key TEXT PRIMARY KEY,
                    value TEXT,
                    updated_at TEXT
                )
                """
            )
        self._commit()

    def get_app_config(self, key: str, default=None):
        try:
            self.ensure_app_config_table()
        except Exception:
            pass
        cur = self._execute("SELECT value FROM app_config WHERE `key` = %s" if self.use_mysql else "SELECT value FROM app_config WHERE key = ?", (key,))
        row = cur.fetchone()
        return row["value"] if row else default

    def set_app_config(self, key: str, value: str):
        self.ensure_app_config_table()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if self.use_mysql:
            self._execute(
                "INSERT INTO app_config (`key`, value, updated_at) VALUES (%s, %s, %s) ON DUPLICATE KEY UPDATE value=%s, updated_at=%s",
                (key, str(value), now, str(value), now)
            )
        else:
            self._execute(
                "INSERT OR REPLACE INTO app_config (key, value, updated_at) VALUES (?, ?, ?)",
                (key, str(value), now)
            )
        self._commit()

    def ensure_news_cache_table(self) -> None:
        """确保新闻缓存表存在（支持 MySQL / SQLite）。"""
        if self.use_mysql:
            self._execute(
                """
                CREATE TABLE IF NOT EXISTS stock_news_cache (
                    code VARCHAR(16) NOT NULL,
                    keyword VARCHAR(64) NULL,
                    data_json MEDIUMTEXT,
                    updated_at DATETIME,
                    PRIMARY KEY (code)
                ) CHARACTER SET utf8mb4
                """
            )
        else:
            self._execute(
                """
                CREATE TABLE IF NOT EXISTS stock_news_cache (
                    code TEXT PRIMARY KEY,
                    keyword TEXT,
                    data_json TEXT,
                    updated_at TEXT
                )
                """
            )
        self._commit()

    def get_news_cache(self, code: str):
        try:
            self.ensure_news_cache_table()
        except Exception:
            pass
        cur = self._execute(
            "SELECT code, keyword, data_json, updated_at FROM stock_news_cache WHERE code = %s"
            if self.use_mysql
            else "SELECT code, keyword, data_json, updated_at FROM stock_news_cache WHERE code = ?",
            (code,),
        )
        row = cur.fetchone()
        if not row:
            return None
        if not isinstance(row, dict):
            row = dict(row)
        data_json = row.get("data_json") or "[]"
        try:
            items = json.loads(data_json)
        except Exception:
            items = []
        updated_at = row.get("updated_at")
        if hasattr(updated_at, "isoformat"):
            updated_at = updated_at.isoformat()
        return {"code": row.get("code"), "keyword": row.get("keyword"), "items": items, "updated_at": updated_at}

    def set_news_cache(self, code: str, keyword: str, items: list):
        self.ensure_news_cache_table()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        data_json = json.dumps(items or [], ensure_ascii=False)
        if self.use_mysql:
            self._execute(
                """
                INSERT INTO stock_news_cache (code, keyword, data_json, updated_at)
                VALUES (%s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE keyword=%s, data_json=%s, updated_at=%s
                """,
                (code, keyword, data_json, now, keyword, data_json, now),
            )
        else:
            self._execute(
                "INSERT OR REPLACE INTO stock_news_cache (code, keyword, data_json, updated_at) VALUES (?, ?, ?, ?)",
                (code, keyword, data_json, now),
            )
        self._commit()

    def list_watchlist(self):
        cur = self._execute("SELECT code, name, added_at, group_name FROM watchlist ORDER BY added_at")
        rows = cur.fetchall()
        # 将 SQLite Row 对象转换为字典
        if not self.use_mysql and rows:
            return [dict(row) for row in rows]
        return list(rows)

    def list_all_groups(self):
        with self.lock:
            cur1 = self._execute("SELECT DISTINCT group_name FROM watchlist")
            groups1 = {row["group_name"] for row in cur1.fetchall() if row["group_name"]}

            cur2 = self._execute("SELECT name FROM stock_groups")
            groups2 = {row["name"] for row in cur2.fetchall() if row["name"]}

            all_groups = groups1.union(groups2)
            if not all_groups:
                all_groups = {"默认分组"}
            return sorted(list(all_groups))

    def add_group(self, name: str):
        if not name:
            return False
        cursor = self._execute("SELECT name FROM stock_groups WHERE name = %s" if self.use_mysql else "SELECT name FROM stock_groups WHERE name = ?", (name,))
        exists = cursor.fetchone() is not None

        if exists:
            return False

        self._execute("INSERT INTO stock_groups (name) VALUES (%s)" if self.use_mysql else "INSERT INTO stock_groups (name) VALUES (?)", (name,))
        self._commit()
        return True

    def add_watchlist(self, code: str, name: str, added_at: str, group_name: str = "默认分组"):
        if not group_name:
            group_name = "默认分组"

        if self.use_mysql:
            self._execute(
                "INSERT INTO watchlist (code, name, added_at, group_name) VALUES (%s, %s, %s, %s) ON DUPLICATE KEY UPDATE name=%s, group_name=%s",
                (code, name, added_at, group_name, name, group_name)
            )
            self._execute("INSERT INTO stock_groups (name) VALUES (%s) ON DUPLICATE KEY UPDATE name=name", (group_name,))
        else:
            self._execute(
                "INSERT OR REPLACE INTO watchlist (code, name, added_at, group_name) VALUES (?, ?, ?, ?)",
                (code, name, added_at, group_name)
            )
            self._execute("INSERT OR REPLACE INTO stock_groups (name) VALUES (?)", (group_name,))
        self._commit()

    def update_watchlist_group(self, code: str, group_name: str):
        if not group_name:
            group_name = "默认分组"
        self._execute(
            "UPDATE watchlist SET group_name = %s WHERE code = %s" if self.use_mysql else "UPDATE watchlist SET group_name = ? WHERE code = ?",
            (group_name, code)
        )
        self._commit()

    def remove_watchlist(self, code: str):
        self._execute("DELETE FROM watchlist WHERE code = %s" if self.use_mysql else "DELETE FROM watchlist WHERE code = ?", (code,))
        self._commit()

    def upsert_kline_5m(self, code: str, rows: Iterable[dict]):
        if self.use_mysql:
            sql = """
                INSERT INTO kline_5m (code, datetime, open, high, low, close, volume)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE open=VALUES(open), high=VALUES(high), low=VALUES(low), close=VALUES(close), volume=VALUES(volume)
            """
        else:
            sql = """
                INSERT OR REPLACE INTO kline_5m (code, datetime, open, high, low, close, volume)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """

        self._executemany(sql, [
            (code, row["datetime"], row["open"], row["high"], row["low"], row["close"], row["volume"])
            for row in rows
        ])
        self._commit()

    def upsert_kline_day(self, code: str, rows: Iterable[dict]):
        if self.use_mysql:
            sql = """
                INSERT INTO kline_day (code, date, open, high, low, close, volume, ma5_volume)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE open=VALUES(open), high=VALUES(high), low=VALUES(low), close=VALUES(close), volume=VALUES(volume), ma5_volume=VALUES(ma5_volume)
            """
        else:
            sql = """
                INSERT OR REPLACE INTO kline_day (code, date, open, high, low, close, volume, ma5_volume)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """

        self._executemany(sql, [
            (code, row["date"], row["open"], row["high"], row["low"], row["close"], row["volume"], row.get("ma5_volume"))
            for row in rows
        ])
        self._commit()

    def upsert_kline_30s(self, code: str, rows: Iterable[dict]):
        if self.use_mysql:
            sql = """
                INSERT INTO kline_30s (code, datetime, open, high, low, close, volume)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE open=VALUES(open), high=VALUES(high), low=VALUES(low), close=VALUES(close), volume=VALUES(volume)
            """
        else:
            sql = """
                INSERT OR REPLACE INTO kline_30s (code, datetime, open, high, low, close, volume)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """

        self._executemany(sql, [
            (code, row["datetime"], row["open"], row["high"], row["low"], row["close"], row["volume"])
            for row in rows
        ])
        self._commit()

    def get_kline_30s(self, code: str, limit: int = 200):
        cur = self._execute(
            "SELECT datetime, open, high, low, close, volume FROM kline_30s WHERE code = %s ORDER BY datetime DESC LIMIT %s" if self.use_mysql else
            "SELECT datetime, open, high, low, close, volume FROM kline_30s WHERE code = ? ORDER BY datetime DESC LIMIT ?",
            (code, limit)
        )
        rows = list(cur.fetchall())
        return list(reversed(rows))

    def get_kline_5m(self, code: str, limit: int = 200):
        cur = self._execute(
            "SELECT datetime, open, high, low, close, volume FROM kline_5m WHERE code = %s ORDER BY datetime DESC LIMIT %s" if self.use_mysql else
            "SELECT datetime, open, high, low, close, volume FROM kline_5m WHERE code = ? ORDER BY datetime DESC LIMIT ?",
            (code, limit)
        )
        rows = list(cur.fetchall())
        # 将 SQLite Row 对象转换为字典
        if not self.use_mysql and rows:
            rows = [dict(row) for row in rows]
        return list(reversed(rows))

    def get_kline_day(self, code: str, limit: int = 100):
        cur = self._execute(
            "SELECT date, open, high, low, close, volume, ma5_volume FROM kline_day WHERE code = %s ORDER BY date DESC LIMIT %s" if self.use_mysql else
            "SELECT date, open, high, low, close, volume, ma5_volume FROM kline_day WHERE code = ? ORDER BY date DESC LIMIT ?",
            (code, limit)
        )
        rows = list(cur.fetchall())
        # 将 SQLite Row 对象转换为字典
        if not self.use_mysql and rows:
            rows = [dict(row) for row in rows]
        return list(reversed(rows))

    def get_latest_day(self, code: str):
        cur = self._execute(
            "SELECT date, open, high, low, close, volume, ma5_volume FROM kline_day WHERE code = %s ORDER BY date DESC LIMIT 1" if self.use_mysql else
            "SELECT date, open, high, low, close, volume, ma5_volume FROM kline_day WHERE code = ? ORDER BY date DESC LIMIT 1",
            (code,)
        )
        return cur.fetchone()

    def get_prev_day_close(self, code: str):
        cur = self._execute(
            "SELECT close FROM kline_day WHERE code = %s ORDER BY date DESC LIMIT 1 OFFSET 1" if self.use_mysql else
            "SELECT close FROM kline_day WHERE code = ? ORDER BY date DESC LIMIT 1 OFFSET 1",
            (code,)
        )
        row = cur.fetchone()
        return row["close"] if row else None

    def upsert_quote_cache(self, rows: Iterable[dict]):
        if self.use_mysql:
            sql = """
                INSERT INTO quote_cache (code, name, price, open, prev_close, volume, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE name=VALUES(name), price=VALUES(price), open=VALUES(open), prev_close=VALUES(prev_close), volume=VALUES(volume), updated_at=VALUES(updated_at)
            """
        else:
            sql = """
                INSERT OR REPLACE INTO quote_cache (code, name, price, open, prev_close, volume, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """

        self._executemany(sql, [
            (row["code"], row["name"], row["price"], row["open"], row["prev_close"], row.get("volume"), row["updated_at"])
            for row in rows
        ])
        self._commit()

    def get_quote_cache(self, codes: Iterable[str]):
        codes = list(codes)
        if not codes:
            return []
        placeholder = ",".join(["%s" if self.use_mysql else "?"] * len(codes))
        cur = self._execute(
            f"SELECT code, name, price, open, prev_close, volume, updated_at FROM quote_cache WHERE code IN ({placeholder})",
            codes
        )
        rows = list(cur.fetchall())
        # 将 SQLite Row 对象转换为字典
        if not self.use_mysql and rows:
            return [dict(row) for row in rows]
        return rows

    def get_position(self, code: str):
        cur = self._execute(
            "SELECT * FROM positions WHERE code = %s" if self.use_mysql else "SELECT * FROM positions WHERE code = ?",
            (code,)
        )
        return cur.fetchone()

    def get_ai_report(self, code: str):
        cur = self._execute(
            "SELECT code, updated_at, model, template_version, report FROM ai_reports WHERE code = %s" if self.use_mysql else
            "SELECT code, updated_at, model, template_version, report FROM ai_reports WHERE code = ?",
            (code,)
        )
        return cur.fetchone()

    def upsert_ai_report(self, code: str, updated_at: str, model: str, template_version: str, report: str):
        if self.use_mysql:
            self._execute(
                """
                INSERT INTO ai_reports (code, updated_at, model, template_version, report)
                VALUES (%s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE updated_at=%s, model=%s, template_version=%s, report=%s
                """,
                (code, updated_at, model, template_version, report, updated_at, model, template_version, report)
            )
        else:
            self._execute(
                """
                INSERT OR REPLACE INTO ai_reports (code, updated_at, model, template_version, report)
                VALUES (?, ?, ?, ?, ?)
                """,
                (code, updated_at, model, template_version, report)
            )
        self._commit()

    def list_positions(self):
        cur = self._execute("SELECT * FROM positions ORDER BY buy_time")
        return list(cur.fetchall())
    
    def delete_position(self, code: str):
        """删除持仓记录"""
        self._execute(
            "DELETE FROM positions WHERE code = %s" if self.use_mysql else "DELETE FROM positions WHERE code = ?",
            (code,)
        )
        self._commit()
        logger.info(f"[{code}] 持仓记录已从数据库删除")

    def log_trade(self, code: str, name: str, trade_type: str, price: float, quantity: float, amount: float, trade_time: str, strategy_type: str = ""):
        if self.use_mysql:
            self._execute(
                """
                INSERT INTO trade_log (code, name, trade_type, price, quantity, amount, trade_time, strategy_type)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (code, name, trade_type, price, quantity, amount, trade_time, strategy_type)
            )
        else:
            self._execute(
                """
                INSERT INTO trade_log (code, name, trade_type, price, quantity, amount, trade_time, strategy_type)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (code, name, trade_type, price, quantity, amount, trade_time, strategy_type)
            )
        self._commit()

    def get_trades_by_date(self, date_str: str):
        cur = self._execute(
            "SELECT * FROM trade_log WHERE trade_time LIKE %s ORDER BY trade_time" if self.use_mysql else
            "SELECT * FROM trade_log WHERE trade_time LIKE ? ORDER BY trade_time",
            (f"{date_str}%",)
        )
        return list(cur.fetchall())

    def upsert_buy_position(self, code: str, name: str, strategy_type: str, price: float, quantity: float, buy_time: str,
                           target_sell_price: float | None = None, stop_loss_price: float | None = None,
                           planned_sell_time: str | None = None, sell_plan: str | None = None):
        self.log_trade(code, name, "BUY", price, quantity, price * quantity, buy_time, strategy_type)

        existing = self.get_position(code)
        if existing and existing.get("status") == "HOLD":
            old_qty = float(existing["quantity"] or 0)
            old_cost = float(existing["avg_cost"] or 0)
            new_qty = old_qty + quantity
            new_cost = (old_cost * old_qty + price * quantity) / new_qty

            if self.use_mysql:
                self._execute(
                    """
                    UPDATE positions
                    SET avg_cost = %s, buy_price = %s, quantity = %s, status = %s, strategy_type = %s, name = %s,
                        target_sell_price = COALESCE(%s, target_sell_price),
                        stop_loss_price = COALESCE(%s, stop_loss_price),
                        planned_sell_time = COALESCE(%s, planned_sell_time),
                        sell_plan = COALESCE(%s, sell_plan)
                    WHERE code = %s
                    """,
                    (new_cost, new_cost, new_qty, "HOLD", strategy_type or existing.get("strategy_type"), name,
                     target_sell_price, stop_loss_price, planned_sell_time, sell_plan, code)
                )
            else:
                self._execute(
                    """
                    UPDATE positions
                    SET avg_cost = ?, buy_price = ?, quantity = ?, status = ?, strategy_type = ?, name = ?,
                        target_sell_price = COALESCE(?, target_sell_price),
                        stop_loss_price = COALESCE(?, stop_loss_price),
                        planned_sell_time = COALESCE(?, planned_sell_time),
                        sell_plan = COALESCE(?, sell_plan)
                    WHERE code = ?
                    """,
                    (new_cost, new_cost, new_qty, "HOLD", strategy_type or existing.get("strategy_type"), name,
                     target_sell_price, stop_loss_price, planned_sell_time, sell_plan, code)
                )
            self._commit()
            return {"code": code, "avg_cost": new_cost, "quantity": new_qty}

        if self.use_mysql:
            self._execute(
                """
                INSERT INTO positions (code, name, strategy_type, avg_cost, buy_price, quantity, buy_time, status, realized_pnl,
                                      target_sell_price, stop_loss_price, planned_sell_time, sell_plan)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE name=%s, strategy_type=%s, avg_cost=%s, buy_price=%s, quantity=%s, buy_time=%s, status=%s
                """,
                (code, name, strategy_type, price, price, quantity, buy_time, "HOLD", 0.0,
                 target_sell_price, stop_loss_price, planned_sell_time, sell_plan,
                 name, strategy_type, price, price, quantity, buy_time, "HOLD")
            )
        else:
            self._execute(
                """
                INSERT OR REPLACE INTO positions (code, name, strategy_type, avg_cost, buy_price, quantity, buy_time, status, realized_pnl,
                                                 target_sell_price, stop_loss_price, planned_sell_time, sell_plan)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (code, name, strategy_type, price, price, quantity, buy_time, "HOLD", 0.0,
                 target_sell_price, stop_loss_price, planned_sell_time, sell_plan)
            )
        self._commit()
        return {"code": code, "avg_cost": price, "quantity": quantity}

    def upsert_sell_position(self, code: str, price: float, quantity: float, sell_time: str):
        existing = self.get_position(code)
        if not existing or existing.get("status") != "HOLD":
            raise ValueError("无可卖出的持仓")

        old_qty = float(existing["quantity"] or 0)
        if quantity > old_qty:
            quantity = old_qty
        avg_cost = float(existing["avg_cost"] or 0)
        realized = float(existing.get("realized_pnl") or 0)

        sell_amount = price * quantity
        commission = max(sell_amount * 0.0001, 5.0)
        stamp_tax = sell_amount * 0.001

        buy_amount = avg_cost * quantity
        buy_commission = max(buy_amount * 0.0001, 5.0)

        profit = sell_amount - buy_amount - commission - stamp_tax - buy_commission
        realized += profit

        remaining = old_qty - quantity

        self.log_trade(code, existing.get("name", ""), "SELL", price, quantity, price * quantity, sell_time, existing.get("strategy_type", ""))

        status = "HOLD" if remaining > 0 else "SOLD"
        if self.use_mysql:
            self._execute(
                """
                UPDATE positions
                SET quantity = %s, status = %s, realized_pnl = %s, last_sell_price = %s, last_sell_time = %s
                WHERE code = %s
                """,
                (remaining, status, realized, price, sell_time, code)
            )
        else:
            self._execute(
                """
                UPDATE positions
                SET quantity = ?, status = ?, realized_pnl = ?, last_sell_price = ?, last_sell_time = ?
                WHERE code = ?
                """,
                (remaining, status, realized, price, sell_time, code)
            )
        self._commit()
        return {"code": code, "remaining": remaining, "status": status, "realized_pnl": realized}

    def get_grid_config(self, code: str):
        cur = self._execute(
            "SELECT code, upper, lower, step, base_price, trade_num, is_auto, recommended_lookback, atr_init, created_at, updated_at, last_check_at FROM grid_configs WHERE code = %s" if self.use_mysql else
            "SELECT code, upper, lower, step, base_price, trade_num, is_auto, recommended_lookback, atr_init, created_at, updated_at, last_check_at FROM grid_configs WHERE code = ?",
            (code,)
        )
        return cur.fetchone()

    def list_grid_configs(self):
        cur = self._execute(
            "SELECT code, upper, lower, step, base_price, trade_num, is_auto, recommended_lookback, atr_init, created_at, updated_at, last_check_at FROM grid_configs ORDER BY code"
        )
        return list(cur.fetchall())

    def upsert_grid_config(self, code: str, upper: float, lower: float, step: float, base_price: float,
                          trade_num: int = 100, is_auto: int = 0, recommended_lookback: int = None, atr_init: float = None):
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if self.use_mysql:
            self._execute(
                """
                INSERT INTO grid_configs (code, upper, lower, step, base_price, trade_num, is_auto, recommended_lookback, atr_init, updated_at, last_check_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE upper=%s, lower=%s, step=%s, base_price=%s, trade_num=%s, is_auto=%s,
                                       recommended_lookback=%s, atr_init=%s, updated_at=%s, last_check_at=%s
                """,
                (code, upper, lower, step, base_price, trade_num, is_auto, recommended_lookback, atr_init, now, now,
                 upper, lower, step, base_price, trade_num, is_auto, recommended_lookback, atr_init, now, now)
            )
        else:
            self._execute(
                """
                INSERT OR REPLACE INTO grid_configs (code, upper, lower, step, base_price, trade_num, is_auto, recommended_lookback, atr_init, updated_at, last_check_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (code, upper, lower, step, base_price, trade_num, is_auto, recommended_lookback, atr_init, now, now)
            )
        self._commit()

    def update_grid_check_time(self, code: str):
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self._execute(
            "UPDATE grid_configs SET last_check_at = %s WHERE code = %s" if self.use_mysql else
            "UPDATE grid_configs SET last_check_at = ? WHERE code = ?",
            (now, code)
        )
        self._commit()

    def delete_grid_config(self, code: str):
        cursor = self._execute(
            "DELETE FROM grid_configs WHERE code = %s" if self.use_mysql else "DELETE FROM grid_configs WHERE code = ?",
            (code,)
        )
        self._commit()
        return cursor.rowcount > 0

    def upsert_watchlist_snapshot(self, code: str, name: str, price: float = None, 
                                   prev_close: float = None, change_pct: float = None,
                                   change_5d_pct: float = None, rsi: float = None,
                                   volume: int = None, vol_ratio: float = None,
                                   advice: str = None, analysis_decision: str = None,
                                   analysis_score: int = None, kline_day30_ok: bool = False,
                                   kline_min_ok: bool = False, kline_ok: bool = False):
        """更新自选股分析快照"""
        from datetime import datetime
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        if self.use_mysql:
            sql = """
                INSERT INTO watchlist_snapshot 
                (code, name, price, prev_close, change_pct, change_5d_pct, rsi, volume, vol_ratio,
                 advice, analysis_decision, analysis_score, kline_day30_ok, kline_min_ok, kline_ok, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE
                    name=VALUES(name), price=VALUES(price), prev_close=VALUES(prev_close),
                    change_pct=VALUES(change_pct), change_5d_pct=VALUES(change_5d_pct),
                    rsi=VALUES(rsi), volume=VALUES(volume), vol_ratio=VALUES(vol_ratio),
                    advice=VALUES(advice), analysis_decision=VALUES(analysis_decision),
                    analysis_score=VALUES(analysis_score), kline_day30_ok=VALUES(kline_day30_ok),
                    kline_min_ok=VALUES(kline_min_ok), kline_ok=VALUES(kline_ok), updated_at=VALUES(updated_at)
            """
        else:
            sql = """
                INSERT OR REPLACE INTO watchlist_snapshot
                (code, name, price, prev_close, change_pct, change_5d_pct, rsi, volume, vol_ratio,
                 advice, analysis_decision, analysis_score, kline_day30_ok, kline_min_ok, kline_ok, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """
        
        self._execute(sql, (
            code, name, price, prev_close, change_pct, change_5d_pct, rsi, volume, vol_ratio,
            advice, analysis_decision, analysis_score, 
            1 if kline_day30_ok else 0, 1 if kline_min_ok else 0, 1 if kline_ok else 0, now
        ))
        self._commit()
    
    def get_watchlist_snapshots(self, codes: list = None):
        """获取自选股快照数据"""
        if codes:
            placeholders = ','.join(['%s' if self.use_mysql else '?' for _ in codes])
            sql = f"SELECT * FROM watchlist_snapshot WHERE code IN ({placeholders})"
            cur = self._execute(sql, codes)
        else:
            sql = "SELECT * FROM watchlist_snapshot"
            cur = self._execute(sql)
        return list(cur.fetchall())
