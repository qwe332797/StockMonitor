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
        # 允许同线程重入，避免“持锁调用 _execute()”导致死锁
        self.lock = threading.RLock()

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
                cursorclass=pymysql.cursors.DictCursor,
                connect_timeout=5,  # 连接超时 5 秒
                read_timeout=10,    # 读取超时 10 秒
                write_timeout=10    # 写入超时 10 秒
            )
        except Exception as e:
            print(f"MySQL 连接失败: {e}")
            raise

    def _execute(self, sql, params=None):
        """统一的执行接口，读操作不加全局锁，增加耗时统计"""
        import time as t_mod
        start_t = t_mod.perf_counter()

        # 判断是否是读取操作
        is_read = sql.strip().upper().startswith("SELECT")

        # 始终加锁，因为 pymysql 连接对象是非线程安全的
        self.lock.acquire()

        try:
            if self.use_mysql:
                # 检查连接并重连
                try:
                    self.conn.ping(reconnect=True)
                except:
                    self._connect_mysql()

                cursor = self.conn.cursor()
                cursor.execute(sql, params or ())
                duration = t_mod.perf_counter() - start_t
                if duration > 1.0:
                    print(f" !!! SQL Slow ({duration:.3f}s): {sql[:100]}...")
                return cursor
            else:
                return self.conn.execute(sql, params or ())
        except Exception as e:
            if self.use_mysql and ("MySQL server has gone away" in str(e) or "Lost connection" in str(e)):
                print("MySQL 连接丢失，正在重连...")
                self._connect_mysql()
                cursor = self.conn.cursor()
                cursor.execute(sql, params or ())
                return cursor
            raise
        finally:
            self.lock.release()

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
        # _execute 内部已加锁，这里再套 with self.lock 会导致 Lock 二次获取而死锁
        cur1 = self._execute("SELECT DISTINCT group_name FROM watchlist")
        groups1 = {row["group_name"] for row in cur1.fetchall() if row["group_name"]}

        cur2 = self._execute("SELECT name FROM stock_groups")
        groups2 = {row["name"] for row in cur2.fetchall() if row["name"]}

        all_groups = groups1.union(groups2)
        # 空分组不作为“可选分组”返回（空分组仅表示“无分组”，只在“全部”里）
        all_groups = {g for g in all_groups if str(g).strip()}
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

    def add_watchlist(self, code: str, name: str, added_at: str, group_name: str = ""):
        # 允许空分组：空分组仅会出现在“全部”里，不会单独生成分组 Tab
        group_name = (group_name or "").strip()

        if self.use_mysql:
            self._execute(
                "INSERT INTO watchlist (code, name, added_at, group_name) VALUES (%s, %s, %s, %s) ON DUPLICATE KEY UPDATE name=%s, group_name=%s",
                (code, name, added_at, group_name, name, group_name)
            )
            if group_name:
                self._execute("INSERT INTO stock_groups (name) VALUES (%s) ON DUPLICATE KEY UPDATE name=name", (group_name,))
        else:
            self._execute(
                "INSERT OR REPLACE INTO watchlist (code, name, added_at, group_name) VALUES (?, ?, ?, ?)",
                (code, name, added_at, group_name)
            )
            if group_name:
                self._execute("INSERT OR REPLACE INTO stock_groups (name) VALUES (?)", (group_name,))
        self._commit()

    def update_watchlist_group(self, code: str, group_name: str):
        group_name = (group_name or "").strip()
        self._execute(
            "UPDATE watchlist SET group_name = %s WHERE code = %s" if self.use_mysql else "UPDATE watchlist SET group_name = ? WHERE code = ?",
            (group_name, code)
        )
        self._commit()

    def delete_group(self, name: str):
        """删除分组，并将该分组下股票置为“无分组”（空字符串）"""
        name = (name or "").strip()
        if not name:
            return 0
        self._execute(
            "UPDATE watchlist SET group_name = %s WHERE group_name = %s" if self.use_mysql else
            "UPDATE watchlist SET group_name = ? WHERE group_name = ?",
            ("", name)
        )
        self._execute(
            "DELETE FROM stock_groups WHERE name = %s" if self.use_mysql else
            "DELETE FROM stock_groups WHERE name = ?",
            (name,)
        )
        self._commit()

    def list_anomaly_configs(self, enabled_only: bool = True):
        sql = "SELECT * FROM anomaly_configs"
        params = ()
        if enabled_only:
            sql += " WHERE is_enabled = %s" if self.use_mysql else " WHERE is_enabled = ?"
            params = (1,)
        sql += " ORDER BY code"
        cur = self._execute(sql, params)
        return list(cur.fetchall())

    def delete_anomaly_config(self, code: str):
        code = (code or "").strip()
        if not code:
            return
        self._execute(
            "DELETE FROM anomaly_configs WHERE code = %s" if self.use_mysql else "DELETE FROM anomaly_configs WHERE code = ?",
            (code,)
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

    def get_kline_day_batch(self, codes: list, limit_per_code: int = 30):
        """批量获取多个股票的日线数据"""
        if not codes:
            return {}

        # 为了兼容性，我们获取这些股票最近一段时间的所有数据，然后在 Python 中分组
        # 实际生产中 MySQL 可以用窗口函数优化，但这里为了逻辑简单通用
        placeholders = ",".join(["%s" if self.use_mysql else "?"] * len(codes))

        # 估算总行数，给一个足够的 limit
        total_limit = len(codes) * limit_per_code

        sql = f"""
            SELECT code, date, open, high, low, close, volume, ma5_volume
            FROM kline_day
            WHERE code IN ({placeholders})
            ORDER BY date DESC
        """

        cur = self._execute(sql, codes)
        all_rows = cur.fetchall()

        result = {}
        for row in all_rows:
            c = row["code"]
            if c not in result:
                result[c] = []
            if len(result[c]) < limit_per_code:
                result[c].append(row)

        # 恢复顺序
        for c in result:
            result[c] = list(reversed(result[c]))
        return result

    def get_kline_5m_batch(self, codes: list, limit_per_code: int = 50):
        """批量获取多个股票的5分钟线数据"""
        if not codes:
            return {}

        placeholders = ",".join(["%s" if self.use_mysql else "?"] * len(codes))
        sql = f"""
            SELECT code, datetime, open, high, low, close, volume
            FROM kline_5m
            WHERE code IN ({placeholders})
            ORDER BY datetime DESC
        """

        cur = self._execute(sql, codes)
        all_rows = cur.fetchall()

        result = {}
        for row in all_rows:
            c = row["code"]
            if c not in result:
                result[c] = []
            if len(result[c]) < limit_per_code:
                result[c].append(row)

        for c in result:
            result[c] = list(reversed(result[c]))
        return result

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

    def upsert_buy_position(self, code, name, strategy_type, price, quantity, buy_time,
                           target_sell_price=None, stop_loss_price=None,
                           planned_sell_time=None, sell_plan=None):
        buy_amount = price * quantity
        # 买入手续费：万一，最低5元
        buy_commission = max(buy_amount * 0.0001, 5.0)
        total_buy_cost = buy_amount + buy_commission

        self.log_trade(code, name, "BUY", price, quantity, buy_amount, buy_time, strategy_type)

        existing = self.get_position(code)
        if existing and existing.get("status") == "HOLD":
            old_qty = float(existing["quantity"] or 0)
            old_cost = float(existing["avg_cost"] or 0)
            new_qty = old_qty + quantity
            # 新成本 = (旧总额 + 新买入总额(含费)) / 新总量
            new_cost = (old_cost * old_qty + total_buy_cost) / new_qty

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

        # 新持仓，成本价包含手续费
        actual_avg_cost = total_buy_cost / quantity
        if self.use_mysql:
            self._execute(
                """
                INSERT INTO positions (code, name, strategy_type, avg_cost, buy_price, quantity, buy_time, status, realized_pnl,
                                      target_sell_price, stop_loss_price, planned_sell_time, sell_plan)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE name=%s, strategy_type=%s, avg_cost=%s, buy_price=%s, quantity=%s, buy_time=%s, status=%s,
                                       realized_pnl = realized_pnl
                """,
                (code, name, strategy_type, actual_avg_cost, actual_avg_cost, quantity, buy_time, "HOLD", 0.0,
                 target_sell_price, stop_loss_price, planned_sell_time, sell_plan,
                 name, strategy_type, actual_avg_cost, actual_avg_cost, quantity, buy_time, "HOLD")
            )
        else:
            # SQLite: 先检查是否存在，保留 realized_pnl
            realized_pnl = 0.0
            if existing:
                realized_pnl = float(existing.get("realized_pnl") or 0)

            self._execute(
                """
                INSERT OR REPLACE INTO positions (code, name, strategy_type, avg_cost, buy_price, quantity, buy_time, status, realized_pnl,
                                                 target_sell_price, stop_loss_price, planned_sell_time, sell_plan)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (code, name, strategy_type, actual_avg_cost, actual_avg_cost, quantity, buy_time, "HOLD", realized_pnl,
                 target_sell_price, stop_loss_price, planned_sell_time, sell_plan)
            )
        self._commit()
        return {"code": code, "avg_cost": actual_avg_cost, "quantity": quantity}

    def upsert_sell_position(self, code: str, price: float, quantity: float, sell_time: str):
        existing = self.get_position(code)
        if not existing or existing.get("status") != "HOLD":
            raise ValueError("无可卖出的持仓")

        old_qty = float(existing["quantity"] or 0)
        if quantity > old_qty:
            quantity = old_qty
        avg_cost = float(existing["avg_cost"] or 0) # 这里的成本已含买入手续费
        realized = float(existing.get("realized_pnl") or 0)

        sell_amount = price * quantity
        # 卖出手续费：万一，最低5元
        commission = max(sell_amount * 0.0001, 5.0)
        # 印花税：卖出单边千一
        stamp_tax = sell_amount * 0.001

        # 净利 = 卖出额 - 成本额(含买入手续费) - 卖出手续费 - 印花税
        profit = sell_amount - (avg_cost * quantity) - commission - stamp_tax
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

    def list_grid_configs_batch(self, codes: list):
        """批量获取指定股票的网格配置"""
        if not codes:
            return {}
        placeholders = ",".join(["%s" if self.use_mysql else "?"] * len(codes))
        sql = f"SELECT * FROM grid_configs WHERE code IN ({placeholders})"
        cur = self._execute(sql, codes)
        rows = cur.fetchall()
        return {row["code"]: row for row in rows}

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

    # ==============================
    # 异动监控相关方法
    # ==============================

    def get_anomaly_config(self, code: str):
        cur = self._execute(
            "SELECT * FROM anomaly_configs WHERE code = %s" if self.use_mysql else "SELECT * FROM anomaly_configs WHERE code = ?",
            (code,)
        )
        return cur.fetchone()

    def upsert_anomaly_config(self, code: str, price_threshold: float, fund_threshold: float, is_enabled: bool = True):
        if self.use_mysql:
            self._execute(
                """
                INSERT INTO anomaly_configs (code, price_threshold, fund_threshold, is_enabled)
                VALUES (%s, %s, %s, %s)
                ON DUPLICATE KEY UPDATE price_threshold=%s, fund_threshold=%s, is_enabled=%s
                """,
                (code, price_threshold, fund_threshold, is_enabled, price_threshold, fund_threshold, is_enabled)
            )
        else:
            self._execute(
                "INSERT OR REPLACE INTO anomaly_configs (code, price_threshold, fund_threshold, is_enabled) VALUES (?, ?, ?, ?)",
                (code, price_threshold, fund_threshold, is_enabled)
            )
        self._commit()

    def add_anomaly_signal(self, code: str, type: str, content: str):
        if self.use_mysql:
            self._execute(
                "INSERT INTO anomaly_signals (code, type, content) VALUES (%s, %s, %s)",
                (code, type, content)
            )
        else:
            self._execute(
                "INSERT INTO anomaly_signals (code, type, content) VALUES (?, ?, ?)",
                (code, type, content)
            )
        self._commit()

    def get_today_anomaly_signals(self, limit: int = 50, types: list[str] | None = None):
        now_str = datetime.now().strftime("%Y-%m-%d")
        if types:
            types = [t for t in types if t]

        if self.use_mysql:
            if types:
                placeholders = ",".join(["%s"] * len(types))
                sql = f"SELECT * FROM anomaly_signals WHERE created_at LIKE %s AND type IN ({placeholders}) ORDER BY created_at DESC LIMIT %s"
                params = [f"{now_str}%", *types, limit]
            else:
                sql = "SELECT * FROM anomaly_signals WHERE created_at LIKE %s ORDER BY created_at DESC LIMIT %s"
                params = [f"{now_str}%", limit]
        else:
            if types:
                placeholders = ",".join(["?"] * len(types))
                sql = f"SELECT * FROM anomaly_signals WHERE created_at LIKE ? AND type IN ({placeholders}) ORDER BY created_at DESC LIMIT ?"
                params = [f"{now_str}%", *types, limit]
            else:
                sql = "SELECT * FROM anomaly_signals WHERE created_at LIKE ? ORDER BY created_at DESC LIMIT ?"
                params = [f"{now_str}%", limit]

        cur = self._execute(sql, params)
        return list(cur.fetchall())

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
