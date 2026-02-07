# -*- coding: utf-8 -*-
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

import requests


@dataclass(frozen=True)
class ApiError(Exception):
    message: str
    status_code: Optional[int] = None
    payload: Any = None

    def __str__(self) -> str:
        s = self.message
        if self.status_code:
            s += f" (HTTP {self.status_code})"
        return s


class ApiClient:
    def __init__(self, base_url: str, timeout: int = 15):
        self.base_url = (base_url or "").rstrip("/")
        self.timeout = int(timeout)
        self.session = requests.Session()

    def _url(self, path: str) -> str:
        if not path.startswith("/"):
            path = "/" + path
        return self.base_url + path

    def get_json(self, path: str, params: dict | None = None) -> Any:
        try:
            resp = self.session.get(self._url(path), params=params, timeout=self.timeout)
            if not resp.ok:
                raise ApiError("请求失败", resp.status_code, resp.text)
            return resp.json()
        except requests.RequestException as exc:
            raise ApiError(f"网络错误：{exc}") from exc

    def post_json(self, path: str, data: dict) -> Any:
        try:
            resp = self.session.post(self._url(path), json=data, timeout=self.timeout)
            if not resp.ok:
                raise ApiError("请求失败", resp.status_code, resp.text)
            return resp.json() if resp.text else {"ok": True}
        except requests.RequestException as exc:
            raise ApiError(f"网络错误：{exc}") from exc

    def delete(self, path: str) -> Any:
        try:
            resp = self.session.delete(self._url(path), timeout=self.timeout)
            if not resp.ok:
                raise ApiError("请求失败", resp.status_code, resp.text)
            return resp.json() if resp.text else {"ok": True}
        except requests.RequestException as exc:
            raise ApiError(f"网络错误：{exc}") from exc

