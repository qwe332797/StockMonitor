# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

import requests

logger = logging.getLogger(__name__)


class NewsFetcher:
    API_URL = "https://search-api.eastmoney.com/v3/search/get"

    def __init__(self, db, ttl_seconds: int = 1800):
        self.db = db
        self.ttl_seconds = int(ttl_seconds)

    def get_latest(self, code: str, name: str, limit: int = 10, force: bool = False) -> list[dict[str, Any]]:
        code = (code or "").strip().lower()
        name = (name or "").strip()
        cache = None
        try:
            cache = self.db.get_news_cache(code)
        except Exception:
            cache = None

        if cache and not force:
            try:
                updated_at = cache.get("updated_at")
                if updated_at:
                    dt = datetime.fromisoformat(updated_at.replace("Z", "+00:00"))
                    age = (datetime.now(timezone.utc) - dt).total_seconds()
                    if age < self.ttl_seconds:
                        return cache.get("items") or []
            except Exception:
                pass

        keyword_candidates = [k for k in [name, self._code6(code), code] if k]
        items: list[dict[str, Any]] = []
        for kw in keyword_candidates:
            try:
                items = self._fetch_by_keyword(kw, limit=limit)
            except Exception as exc:
                logger.warning("新闻抓取失败: code=%s kw=%s err=%s", code, kw, exc)
                items = []
            if items:
                break

        try:
            self.db.set_news_cache(code, name or self._code6(code) or code, items)
        except Exception as exc:
            logger.warning("新闻缓存写入失败: %s", exc)

        return items

    def _fetch_by_keyword(self, keyword: str, limit: int) -> list[dict[str, Any]]:
        keyword = (keyword or "").strip()
        if not keyword:
            return []

        params = {
            "type": "news",
            "keyword": keyword,
            "pageindex": 1,
            "pagesize": int(limit),
            "name": "s_column",
        }
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/121.0.0.0 Safari/537.36"
            ),
            "Referer": "https://so.eastmoney.com/",
            "Accept": "application/json, text/plain, */*",
        }

        # 优先使用 curl_cffi（更接近真实浏览器），不可用时回退 requests
        try:
            from curl_cffi import requests as c_requests  # type: ignore

            resp = c_requests.get(self.API_URL, params=params, headers=headers, impersonate="chrome120", timeout=10)
            if resp.status_code == 403:
                raise RuntimeError("Eastmoney search-api 403")
            resp.raise_for_status()
            data = resp.json()
        except Exception:
            resp = requests.get(self.API_URL, params=params, headers=headers, timeout=10)
            if resp.status_code == 403:
                return self._fetch_via_akshare(keyword, limit=limit)
            resp.raise_for_status()
            data = resp.json()

        raw_items = data.get("Data") or data.get("data") or []
        out: list[dict[str, Any]] = []
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            out.append(
                {
                    "title": it.get("Title") or "",
                    "time": it.get("ShowTime") or "",
                    "media": it.get("MediaName") or "",
                    "url": it.get("Url") or "",
                    "content": (it.get("Content") or it.get("content") or "")[:800],
                }
            )
        # 去重
        seen = set()
        uniq = []
        for it in out:
            key = (it.get("title") or "").strip()
            if not key or key in seen:
                continue
            seen.add(key)
            uniq.append(it)
        return uniq[: int(limit)]

    def _fetch_via_akshare(self, keyword: str, limit: int) -> list[dict[str, Any]]:
        """
        兜底方案：search-api 可能返回 403，若环境里安装了 akshare，则用其内置实现抓取。
        web_service 默认不强依赖 akshare；未安装时返回空列表。
        """
        try:
            import akshare as ak  # type: ignore
        except Exception:
            return []
        try:
            df = ak.stock_news_em(symbol=keyword)
        except Exception as exc:
            logger.warning("akshare 新闻抓取失败: kw=%s err=%s", keyword, exc)
            return []
        out: list[dict[str, Any]] = []
        for _, row in df.head(int(limit)).iterrows():
            out.append(
                {
                    "title": str(row.get("新闻标题") or ""),
                    "time": str(row.get("发布时间") or ""),
                    "media": str(row.get("文章来源") or ""),
                    "url": str(row.get("新闻链接") or ""),
                    "content": str(row.get("新闻内容") or "")[:800],
                }
            )
        return out

    def _code6(self, code: str) -> str:
        s = (code or "").strip().lower()
        if s.startswith(("sh", "sz")) and len(s) >= 8:
            return s[2:8]
        if s.isdigit() and len(s) == 6:
            return s
        return s[-6:]
