# -*- coding: utf-8 -*-
from __future__ import annotations

import concurrent.futures
from typing import Any, Callable

import flet as ft

try:
    from mobile_flet.api import ApiClient, ApiError
    from mobile_flet.config import BASE_URL, HTTP_TIMEOUT
    from mobile_flet.utils import fmt_pct, fmt_price, is_negative, is_positive, safe_float
except ModuleNotFoundError:
    # 兼容直接执行：python mobile_flet/main.py
    from api import ApiClient, ApiError
    from config import BASE_URL, HTTP_TIMEOUT
    from utils import fmt_pct, fmt_price, is_negative, is_positive, safe_float


_EXECUTOR = concurrent.futures.ThreadPoolExecutor(max_workers=6)


def _run_io(fn: Callable[[], Any]) -> concurrent.futures.Future:
    return _EXECUTOR.submit(fn)


def _snack(page: ft.Page, msg: str, *, error: bool = False) -> None:
    page.snack_bar = ft.SnackBar(
        content=ft.Text(msg),
        bgcolor=ft.Colors.RED_600 if error else ft.Colors.BLUE_600,
        open=True,
    )
    page.update()


def _badge_change(change_pct: Any) -> ft.Text:
    s = fmt_pct(change_pct)
    if is_positive(change_pct):
        return ft.Text(s, color=ft.Colors.RED_700, weight=ft.FontWeight.W_600)
    if is_negative(change_pct):
        return ft.Text(s, color=ft.Colors.GREEN_700, weight=ft.FontWeight.W_600)
    return ft.Text(s, color=ft.Colors.GREY_700)


def main(page: ft.Page) -> None:
    page.title = "StockMonitor"
    page.theme_mode = ft.ThemeMode.LIGHT
    page.padding = 12
    page.scroll = ft.ScrollMode.AUTO
    page.theme = ft.Theme(use_material3=True)

    api = ApiClient(BASE_URL, timeout=HTTP_TIMEOUT)

    content = ft.Container(expand=True)
    loading = ft.ProgressRing(visible=False)

    def set_loading(v: bool) -> None:
        loading.visible = v
        page.update()

    def _build_tabs(tab_defs: list[tuple[str, ft.Control]], selected_index: int = 0, *, expand: bool = True) -> tuple[ft.Tabs, ft.TabBar, ft.TabBarView]:
        tabbar = ft.TabBar(tabs=[ft.Tab(label=label) for label, _ in tab_defs], scrollable=False)
        tabview = ft.TabBarView(controls=[ctrl for _, ctrl in tab_defs], expand=True)
        tabs = ft.Tabs(
            content=ft.Column([tabbar, tabview], expand=True, spacing=0),
            length=len(tab_defs),
            selected_index=selected_index,
            animation_duration=200,
            expand=expand,
        )
        return tabs, tabbar, tabview

    # -----------------------------
    # 详情页（程序分析 + AI）
    # -----------------------------
    def view_analyze(code: str, name: str | None = None) -> ft.View:
        title = f"{name or code}（{code}）"
        md_program = ft.Markdown("加载中...", selectable=True, extension_set=ft.MarkdownExtensionSet.GITHUB_WEB)
        md_ai = ft.Markdown("加载中...", selectable=True, extension_set=ft.MarkdownExtensionSet.GITHUB_WEB)

        btn_refresh_ai = ft.ElevatedButton("刷新AI", icon=ft.Icons.REFRESH)

        def load(force_ai: bool = False) -> None:
            set_loading(True)

            def _job():
                return api.get_json(f"/api/analyze/{code}", params={"force_ai": "1" if force_ai else "0"})

            fut = _run_io(_job)

            def _done(_f: concurrent.futures.Future):
                try:
                    data = _f.result()
                    prog = (data.get("report") or "").strip() or "暂无程序分析"
                    ai_payload = data.get("ai") or {}
                    if ai_payload.get("ok") and (ai_payload.get("report") or "").strip():
                        ai_text = ai_payload.get("report") or ""
                    else:
                        err = ai_payload.get("error") or "AI 未配置或不可用"
                        if ai_payload.get("queued") or ai_payload.get("generating"):
                            err += "（正在生成中）"
                        ai_text = err
                    md_program.value = prog
                    md_ai.value = ai_text
                except ApiError as exc:
                    md_program.value = f"加载失败：{exc}"
                    md_ai.value = f"加载失败：{exc}"
                except Exception as exc:
                    md_program.value = f"加载失败：{exc}"
                    md_ai.value = f"加载失败：{exc}"
                finally:
                    set_loading(False)
                    page.update()

            fut.add_done_callback(_done)

        btn_refresh_ai.on_click = lambda _e: load(force_ai=True)
        load(force_ai=False)

        tabs, _tb, _tv = _build_tabs(
            [
                ("程序分析", ft.Container(content=md_program, padding=8)),
                (
                    "AI分析",
                    ft.Column(
                        controls=[
                            ft.Row([btn_refresh_ai], alignment=ft.MainAxisAlignment.END),
                            ft.Container(content=md_ai, padding=8),
                        ],
                        expand=True,
                        scroll=ft.ScrollMode.AUTO,
                    ),
                ),
            ],
            selected_index=0,
            expand=True,
        )

        return ft.View(
            route=f"/analyze/{code}",
            appbar=ft.AppBar(title=ft.Text(title), bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST),
            controls=[tabs],
        )

    # -----------------------------
    # 自选页
    # -----------------------------
    def page_watchlist() -> tuple[ft.Control, Callable[[bool], None]]:
        group_row = ft.Row(spacing=6, scroll=ft.ScrollMode.AUTO)
        list_col = ft.Column(spacing=10, expand=True, scroll=ft.ScrollMode.AUTO)

        state = {"group": "全部", "all": [], "groups": []}

        def _render_groups() -> None:
            groups = ["全部"] + [g for g in (state["groups"] or []) if g and str(g).strip()]

            def _chip(g: str) -> ft.Control:
                selected = g == state["group"]
                return ft.Chip(label=ft.Text(g), selected=selected, on_select=lambda e, name=g: _select_group(name))

            group_row.controls = [_chip(str(g)) for g in groups]

        def _filtered_rows() -> list[dict]:
            rows = state["all"] or []
            g = state["group"]
            if g != "全部":
                rows = [x for x in rows if (x.get("group_name") or "") == g]

            def _sort_key(it: dict) -> float:
                v = it.get("change_pct")
                try:
                    return float(v)
                except Exception:
                    return float("-inf")

            return sorted(rows, key=_sort_key, reverse=True)

        def _stock_card(item: dict) -> ft.Control:
            code = item.get("code") or ""
            name = item.get("name") or ""
            group_name = (item.get("group_name") or "").strip() or "未分组"
            price = item.get("price")
            change_pct = item.get("change_pct")
            rsi = item.get("rsi")
            advice = (item.get("advice") or "").strip()

            subtitle = ft.Text(f"{group_name} · 现价 {fmt_price(price)}", color=ft.Colors.GREY_700, size=12)
            right = ft.Column(
                controls=[
                    _badge_change(change_pct),
                    ft.Text(f"RSI {safe_float(rsi):.2f}" if safe_float(rsi) is not None else "RSI -", size=12),
                ],
                horizontal_alignment=ft.CrossAxisAlignment.END,
                spacing=2,
            )

            def _open_detail(_e):
                page.views.append(view_analyze(code, name))
                page.push_route(f"/analyze/{code}")

            def _delete(_e):
                set_loading(True)

                def _job():
                    return api.delete(f"/api/watchlist/{code}")

                fut = _run_io(_job)

                def _done(_f: concurrent.futures.Future):
                    try:
                        _f.result()
                        _snack(page, f"已删除 {code}")
                        refresh()
                    except Exception as exc:
                        _snack(page, f"删除失败：{exc}", error=True)
                    finally:
                        set_loading(False)
                        page.update()

                fut.add_done_callback(_done)

            def _move_group(_e):
                groups = [""] + [g for g in (state["groups"] or []) if g and str(g).strip()]
                dd = ft.Dropdown(
                    label="选择分组（空表示未分组）",
                    value=item.get("group_name") or "",
                    options=[ft.dropdown.Option(key=g, text=(g or "未分组")) for g in groups],
                    expand=True,
                )

                def _save(_e2):
                    new_g = (dd.value or "").strip()
                    set_loading(True)

                    def _job2():
                        return api.post_json("/api/watchlist/group", {"code": code, "group_name": new_g})

                    fut2 = _run_io(_job2)

                    def _done2(_f2: concurrent.futures.Future):
                        try:
                            _f2.result()
                            page.close(bottom_sheet)
                            _snack(page, "分组已更新")
                            refresh()
                        except Exception as exc:
                            _snack(page, f"更新失败：{exc}", error=True)
                        finally:
                            set_loading(False)
                            page.update()

                    fut2.add_done_callback(_done2)

                bottom_sheet = ft.BottomSheet(
                    content=ft.Container(
                        padding=16,
                        content=ft.Column(
                            tight=True,
                            controls=[
                                ft.Text(f"移动分组：{name}（{code}）", weight=ft.FontWeight.W_600),
                                dd,
                                ft.Row(
                                    controls=[
                                        ft.TextButton("取消", on_click=lambda _e3: page.close(bottom_sheet)),
                                        ft.FilledButton("保存", on_click=_save),
                                    ],
                                    alignment=ft.MainAxisAlignment.END,
                                ),
                            ],
                        ),
                    )
                )
                page.open(bottom_sheet)

            menu = ft.PopupMenuButton(
                icon=ft.Icons.MORE_VERT,
                items=[
                    ft.PopupMenuItem(content="详情", on_click=_open_detail),
                    ft.PopupMenuItem(content="移动分组", on_click=_move_group),
                    ft.PopupMenuItem(content="删除", on_click=_delete),
                ],
            )

            return ft.Card(
                content=ft.Container(
                    padding=12,
                    content=ft.Column(
                        spacing=6,
                        controls=[
                            ft.Row(
                                controls=[
                                    ft.Column([ft.Text(name, weight=ft.FontWeight.W_600), subtitle], spacing=2, expand=True),
                                    right,
                                    menu,
                                ],
                                vertical_alignment=ft.CrossAxisAlignment.START,
                            ),
                            ft.Text(advice if advice else "建议：-", max_lines=2, overflow=ft.TextOverflow.ELLIPSIS),
                        ],
                    ),
                )
            )

        def _render_list() -> None:
            rows = _filtered_rows()
            list_col.controls = [_stock_card(it) for it in rows] if rows else [ft.Text("暂无数据", color=ft.Colors.GREY_600)]

        def refresh(force: bool = False) -> None:
            set_loading(True)

            def _job():
                wl = api.get_json("/api/watchlist")
                groups = api.get_json("/api/groups")
                return {"watchlist": wl, "groups": groups}

            fut = _run_io(_job)

            def _done(_f: concurrent.futures.Future):
                try:
                    payload = _f.result()
                    state["all"] = payload.get("watchlist") or []
                    state["groups"] = payload.get("groups") or []
                    _render_groups()
                    _render_list()
                except Exception as exc:
                    _snack(page, f"刷新失败：{exc}", error=True)
                finally:
                    set_loading(False)
                    page.update()

            fut.add_done_callback(_done)

        def _select_group(g: str) -> None:
            state["group"] = g
            _render_groups()
            _render_list()
            page.update()

        def _open_group_manage(_e):
            tf = ft.TextField(label="新建分组名", autofocus=True)
            dd = ft.Dropdown(
                label="删除分组（删除后股票回到未分组）",
                options=[ft.dropdown.Option(key=g, text=g) for g in (state["groups"] or []) if g and str(g).strip()],
                value=None,
            )

            def _create(_e2):
                name = (tf.value or "").strip()
                if not name:
                    _snack(page, "分组名不能为空", error=True)
                    return
                set_loading(True)

                def _job2():
                    return api.post_json("/api/watchlist", {"keyword": "", "group_name": name})

                fut2 = _run_io(_job2)

                def _done2(_f2: concurrent.futures.Future):
                    try:
                        _f2.result()
                        _snack(page, "分组已创建")
                        refresh()
                    except Exception as exc:
                        _snack(page, f"创建失败：{exc}", error=True)
                    finally:
                        set_loading(False)
                        page.update()

                fut2.add_done_callback(_done2)

            def _delete(_e2):
                g = (dd.value or "").strip()
                if not g:
                    _snack(page, "请选择要删除的分组", error=True)
                    return
                set_loading(True)

                def _job2():
                    return api.delete(f"/api/groups/{g}")

                fut2 = _run_io(_job2)

                def _done2(_f2: concurrent.futures.Future):
                    try:
                        _f2.result()
                        _snack(page, "分组已删除")
                        refresh()
                    except Exception as exc:
                        _snack(page, f"删除失败：{exc}", error=True)
                    finally:
                        set_loading(False)
                        page.update()

                fut2.add_done_callback(_done2)

            bottom_sheet = ft.BottomSheet(
                content=ft.Container(
                    padding=16,
                    content=ft.Column(
                        tight=True,
                        controls=[
                            ft.Text("分组管理", weight=ft.FontWeight.W_600),
                            tf,
                            ft.Row([ft.OutlinedButton("创建分组", on_click=_create)], alignment=ft.MainAxisAlignment.END),
                            ft.Divider(),
                            dd,
                            ft.Row([ft.FilledTonalButton("删除分组", on_click=_delete)], alignment=ft.MainAxisAlignment.END),
                            ft.Row([ft.TextButton("关闭", on_click=lambda _e3: page.close(bottom_sheet))], alignment=ft.MainAxisAlignment.END),
                        ],
                    ),
                )
            )
            page.open(bottom_sheet)

        def _open_add_stock(_e):
            tf_kw = ft.TextField(label="代码/名称（如 600519）", autofocus=True)
            dd = ft.Dropdown(
                label="分组（可选）",
                options=[ft.dropdown.Option(key="", text="未分组")]
                + [ft.dropdown.Option(key=g, text=g) for g in (state["groups"] or []) if g and str(g).strip()],
                value=state["group"] if state["group"] != "全部" else "",
            )

            def _add(_e2):
                kw = (tf_kw.value or "").strip()
                if not kw:
                    _snack(page, "请输入代码/名称", error=True)
                    return
                g = (dd.value or "").strip()
                set_loading(True)

                def _job2():
                    return api.post_json("/api/watchlist", {"keyword": kw, "group_name": g})

                fut2 = _run_io(_job2)

                def _done2(_f2: concurrent.futures.Future):
                    try:
                        res = _f2.result()
                        page.close(bottom_sheet)
                        _snack(page, f"已添加：{res.get('name') or kw}")
                        refresh()
                    except Exception as exc:
                        _snack(page, f"添加失败：{exc}", error=True)
                    finally:
                        set_loading(False)
                        page.update()

                fut2.add_done_callback(_done2)

            bottom_sheet = ft.BottomSheet(
                content=ft.Container(
                    padding=16,
                    content=ft.Column(
                        tight=True,
                        controls=[
                            ft.Text("添加自选股", weight=ft.FontWeight.W_600),
                            tf_kw,
                            dd,
                            ft.Row(
                                controls=[
                                    ft.TextButton("取消", on_click=lambda _e3: page.close(bottom_sheet)),
                                    ft.FilledButton("添加", on_click=_add),
                                ],
                                alignment=ft.MainAxisAlignment.END,
                            ),
                        ],
                    ),
                )
            )
            page.open(bottom_sheet)

        toolbar = ft.Row(
            controls=[
                ft.FilledButton("添加", icon=ft.Icons.ADD, on_click=_open_add_stock),
                ft.FilledTonalButton("分组", icon=ft.Icons.FOLDER, on_click=_open_group_manage),
                ft.IconButton(icon=ft.Icons.REFRESH, on_click=lambda _e: refresh(True)),
            ],
            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
        )

        root = ft.Column(
            controls=[
                toolbar,
                group_row,
                ft.Divider(height=1),
                list_col,
                ft.Text(f"后端：{BASE_URL}", size=12, color=ft.Colors.GREY_600),
            ],
            expand=True,
        )

        refresh(True)
        return root, refresh

    # -----------------------------
    # 持仓页（卡片）
    # -----------------------------
    def page_positions() -> tuple[ft.Control, Callable[[bool], None]]:
        summary = ft.Text("加载中...", size=12, color=ft.Colors.GREY_700)
        tabs, positions_tabbar, positions_tabview = _build_tabs(
            [("持仓(0)", ft.Column(controls=[ft.Text("加载中...", color=ft.Colors.GREY_600)], expand=True, scroll=ft.ScrollMode.AUTO)),
             ("已清仓(0)", ft.Column(controls=[ft.Text("加载中...", color=ft.Colors.GREY_600)], expand=True, scroll=ft.ScrollMode.AUTO))],
            expand=True,
        )

        def _pnl_text(v: Any) -> ft.Text:
            x = safe_float(v)
            if x is None:
                return ft.Text("-", color=ft.Colors.GREY_700)
            color = ft.Colors.RED_700 if x > 0 else (ft.Colors.GREEN_700 if x < 0 else ft.Colors.GREY_700)
            sign = "+" if x > 0 else ""
            return ft.Text(f"{sign}{x:.2f}", color=color, weight=ft.FontWeight.W_600)

        def _card(pos: dict) -> ft.Control:
            code = pos.get("code") or ""
            name = pos.get("name") or code
            price = pos.get("price")
            qty = pos.get("quantity")
            mv = pos.get("market_value")
            pnl = pos.get("pnl")
            pnl_pct = pos.get("pnl_pct")
            today_pnl = pos.get("today_pnl")
            today_chg = pos.get("today_change_pct")

            top = ft.Row(
                controls=[
                    ft.Column([ft.Text(name, weight=ft.FontWeight.W_600), ft.Text(code, size=12, color=ft.Colors.GREY_700)], spacing=2, expand=True),
                    ft.Column([_badge_change(today_chg), ft.Text(f"现价 {fmt_price(price)}", size=12)], spacing=2, horizontal_alignment=ft.CrossAxisAlignment.END),
                ]
            )

            mid = ft.Row(
                controls=[
                    ft.Text(f"持仓 {qty} 股", size=12, color=ft.Colors.GREY_700),
                    ft.Text(f"市值 {safe_float(mv):.2f}" if safe_float(mv) is not None else "市值 -", size=12, color=ft.Colors.GREY_700),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            )

            bottom = ft.Row(
                controls=[
                    ft.Row([ft.Text("总盈亏：", size=12), _pnl_text(pnl), ft.Text(f"({fmt_pct(pnl_pct)})", size=12, color=ft.Colors.GREY_700)], spacing=4),
                    ft.Row([ft.Text("今日：", size=12), _pnl_text(today_pnl)], spacing=4),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            )

            def _open(_e):
                page.views.append(view_analyze(code, name))
                page.push_route(f"/analyze/{code}")

            return ft.Card(
                content=ft.Container(
                    padding=12,
                    content=ft.Column(
                        controls=[top, ft.Divider(height=1), mid, bottom, ft.Row([ft.TextButton("详情", on_click=_open)], alignment=ft.MainAxisAlignment.END)],
                        spacing=8,
                    ),
                )
            )

        def refresh(force: bool = False) -> None:
            set_loading(True)

            def _job():
                return api.get_json("/api/positions")

            fut = _run_io(_job)

            def _done(_f: concurrent.futures.Future):
                try:
                    data = _f.result() or {}
                    summary.value = (
                        f"总市值：{fmt_price(data.get('total_market_value'))}  "
                        f"成本：{fmt_price(data.get('total_cost_value'))}  "
                        f"今日盈亏：{fmt_price(data.get('total_today_pnl'))}  "
                        f"总盈亏：{fmt_price(data.get('total_pnl'))}（{fmt_pct(data.get('total_pnl_pct'))}）"
                    )

                    holdings = data.get("positions") or []
                    cleared = data.get("cleared") or []
                    positions_tabbar.tabs = [ft.Tab(label=f"持仓({len(holdings)})"), ft.Tab(label=f"已清仓({len(cleared)})")]
                    positions_tabview.controls = [
                        ft.Column(
                            controls=[_card(p) for p in holdings] if holdings else [ft.Text("暂无持仓", color=ft.Colors.GREY_600)],
                            scroll=ft.ScrollMode.AUTO,
                            expand=True,
                        ),
                        ft.Column(
                            controls=[ft.Text(f"{p.get('name') or p.get('code')}（{p.get('code')}）", size=13) for p in cleared]
                            if cleared
                            else [ft.Text("暂无记录", color=ft.Colors.GREY_600)],
                            scroll=ft.ScrollMode.AUTO,
                            expand=True,
                        ),
                    ]
                    tabs.length = 2
                except Exception as exc:
                    _snack(page, f"刷新失败：{exc}", error=True)
                finally:
                    set_loading(False)
                    page.update()

            fut.add_done_callback(_done)

        root = ft.Column(
            controls=[
                ft.Row([ft.Text("持仓概览", weight=ft.FontWeight.W_600), ft.IconButton(icon=ft.Icons.REFRESH, on_click=lambda _e: refresh(True))], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                ft.Container(content=summary, padding=8, bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST, border_radius=8),
                tabs,
            ],
            expand=True,
        )
        refresh(True)
        return root, refresh

    # -----------------------------
    # 网格/策略信号页（卡片+进度条）
    # -----------------------------
    def page_signals() -> tuple[ft.Control, Callable[[bool], None]]:
        list_col = ft.Column(spacing=10, expand=True, scroll=ft.ScrollMode.AUTO)

        def _progress(current_price: Any, next_buy: Any, next_sell: Any) -> float:
            cp = safe_float(current_price)
            nb = safe_float(next_buy)
            ns = safe_float(next_sell)
            if cp is None or nb is None or ns is None or ns <= nb:
                return 0.5
            p = (cp - nb) / (ns - nb)
            return max(0.0, min(1.0, float(p)))

        def _card(it: dict) -> ft.Control:
            code = it.get("code") or ""
            name = it.get("name") or code
            cp = it.get("current_price")
            chg = it.get("change_pct")
            upper = it.get("upper")
            lower = it.get("lower")
            step = it.get("step")
            nb = it.get("next_buy")
            ns = it.get("next_sell")

            info = ft.Row(
                controls=[
                    ft.Column([ft.Text(name, weight=ft.FontWeight.W_600), ft.Text(code, size=12, color=ft.Colors.GREY_700)], spacing=2, expand=True),
                    ft.Column([_badge_change(chg), ft.Text(f"现价 {fmt_price(cp)}", size=12, color=ft.Colors.GREY_700)], spacing=2, horizontal_alignment=ft.CrossAxisAlignment.END),
                ]
            )
            grid_line = ft.Row(
                controls=[
                    ft.Text(f"上沿 {fmt_price(upper)}", size=12, color=ft.Colors.GREY_700),
                    ft.Text(f"下沿 {fmt_price(lower)}", size=12, color=ft.Colors.GREY_700),
                    ft.Text(f"步长 {fmt_price(step)}", size=12, color=ft.Colors.GREY_700),
                ],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            )
            hint = ft.Row(
                controls=[ft.Text(f"买入点 {fmt_price(nb)}", size=12, color=ft.Colors.GREEN_700), ft.Text(f"卖出点 {fmt_price(ns)}", size=12, color=ft.Colors.RED_700)],
                alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            )
            bar = ft.ProgressBar(value=_progress(cp, nb, ns), height=10, bgcolor=ft.Colors.BLUE_50, color=ft.Colors.BLUE_600)

            def _open(_e):
                page.views.append(view_analyze(code, name))
                page.push_route(f"/analyze/{code}")

            return ft.Card(
                content=ft.Container(
                    padding=12,
                    content=ft.Column(
                        controls=[info, ft.Divider(height=1), grid_line, hint, bar, ft.Row([ft.TextButton("详情", on_click=_open)], alignment=ft.MainAxisAlignment.END)],
                        spacing=8,
                    ),
                )
            )

        def refresh(force: bool = False) -> None:
            set_loading(True)

            def _job():
                return api.get_json("/api/signals")

            fut = _run_io(_job)

            def _done(_f: concurrent.futures.Future):
                try:
                    data = _f.result() or {}
                    rows = data.get("strategies") or []
                    list_col.controls = [_card(x) for x in rows] if rows else [ft.Text("暂无策略信号", color=ft.Colors.GREY_600)]
                except Exception as exc:
                    _snack(page, f"刷新失败：{exc}", error=True)
                finally:
                    set_loading(False)
                    page.update()

            fut.add_done_callback(_done)

        root = ft.Column(
            controls=[
                ft.Row([ft.Text("策略信号", weight=ft.FontWeight.W_600), ft.IconButton(icon=ft.Icons.REFRESH, on_click=lambda _e: refresh(True))], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                list_col,
            ],
            expand=True,
        )
        refresh(True)
        return root, refresh

    # -----------------------------
    # 异动监控页（信号列表 + 配置）
    # -----------------------------
    def page_activity() -> tuple[ft.Control, Callable[[bool], None]]:
        signals_col = ft.Column(spacing=10, expand=True, scroll=ft.ScrollMode.AUTO)
        config_col = ft.Column(spacing=10, expand=True, scroll=ft.ScrollMode.AUTO)
        tabs, activity_tabbar, activity_tabview = _build_tabs(
            [("异动信号", signals_col), ("异动配置", config_col)],
            expand=True,
        )

        def _load_signals() -> None:
            def _job():
                return api.get_json("/api/anomaly/signals", params={"limit": 50})

            fut = _run_io(_job)

            def _done(_f: concurrent.futures.Future):
                try:
                    res = _f.result() or {}
                    rows = (res.get("data") if isinstance(res, dict) else []) or []
                    if not rows:
                        signals_col.controls = [ft.Text("暂无异动记录", color=ft.Colors.GREY_600)]
                    else:
                        cards = []
                        for it in rows:
                            code = it.get("code") or ""
                            name = it.get("name") or code
                            msg = it.get("message") or ""
                            ts = it.get("created_at") or ""
                            cards.append(
                                ft.Card(
                                    content=ft.Container(
                                        padding=12,
                                        content=ft.Column(
                                            controls=[
                                                ft.Text(f"{name}（{code}）", weight=ft.FontWeight.W_600),
                                                ft.Text(msg),
                                                ft.Text(ts, size=12, color=ft.Colors.GREY_700),
                                            ],
                                            spacing=6,
                                        ),
                                    )
                                )
                            )
                        signals_col.controls = cards
                except Exception as exc:
                    signals_col.controls = [ft.Text(f"加载失败：{exc}", color=ft.Colors.RED_700)]
                finally:
                    page.update()

            fut.add_done_callback(_done)

        def _load_configs() -> None:
            def _job():
                cfgs = api.get_json("/api/anomaly/configs")
                cands = api.get_json("/api/anomaly/candidates")
                return {"cfgs": cfgs, "cands": cands}

            fut = _run_io(_job)

            def _done(_f: concurrent.futures.Future):
                try:
                    res = _f.result() or {}
                    cfgs = (res.get("cfgs") or {}).get("data") if isinstance(res.get("cfgs"), dict) else []
                    cands = (res.get("cands") or {}).get("data") if isinstance(res.get("cands"), dict) else []

                    candidate_map = {x.get("code"): x.get("name") for x in cands if isinstance(x, dict)}
                    dd = ft.Dropdown(
                        label="添加监控（仅持仓/自选）",
                        options=[
                            ft.dropdown.Option(key=x.get("code"), text=f"{x.get('code')} {x.get('name') or ''}".strip())
                            for x in cands
                            if x.get("code")
                        ],
                        expand=True,
                    )
                    tf = ft.TextField(label="阈值(%)", value="1.5", width=120)

                    def _add(_e):
                        code = (dd.value or "").strip()
                        if not code:
                            _snack(page, "请选择股票", error=True)
                            return
                        try:
                            thr = float((tf.value or "").strip())
                        except Exception:
                            _snack(page, "阈值格式错误", error=True)
                            return
                        set_loading(True)

                        def _job2():
                            return api.post_json("/api/anomaly/config", {"code": code, "price_threshold": thr, "is_enabled": 1})

                        fut2 = _run_io(_job2)

                        def _done2(_f2: concurrent.futures.Future):
                            try:
                                _f2.result()
                                _snack(page, "已添加监控")
                                _load_configs()
                            except Exception as exc:
                                _snack(page, f"添加失败：{exc}", error=True)
                            finally:
                                set_loading(False)
                                page.update()

                        fut2.add_done_callback(_done2)

                    header = ft.Card(
                        content=ft.Container(
                            padding=12,
                            content=ft.Column(
                                controls=[
                                    ft.Text("异动配置", weight=ft.FontWeight.W_600),
                                    ft.Row([dd, tf], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                                    ft.Row([ft.FilledButton("添加", icon=ft.Icons.ADD, on_click=_add)], alignment=ft.MainAxisAlignment.END),
                                ],
                                spacing=8,
                            ),
                        )
                    )

                    items: list[ft.Control] = [header]
                    if not cfgs:
                        items.append(ft.Text("暂无配置", color=ft.Colors.GREY_600))
                    else:
                        for it in cfgs:
                            code = it.get("code") or ""
                            name = candidate_map.get(code) or it.get("name") or ""
                            thr = it.get("price_threshold")

                            def _del_factory(c: str):
                                def _del(_e):
                                    set_loading(True)

                                    def _job3():
                                        return api.delete(f"/api/anomaly/config/{c}")

                                    fut3 = _run_io(_job3)

                                    def _done3(_f3: concurrent.futures.Future):
                                        try:
                                            _f3.result()
                                            _snack(page, "已删除")
                                            _load_configs()
                                        except Exception as exc:
                                            _snack(page, f"删除失败：{exc}", error=True)
                                        finally:
                                            set_loading(False)
                                            page.update()

                                    fut3.add_done_callback(_done3)

                                return _del

                            items.append(
                                ft.Card(
                                    content=ft.Container(
                                        padding=12,
                                        content=ft.Row(
                                            controls=[
                                                ft.Column(
                                                    [
                                                        ft.Text(f"{code} {name}".strip(), weight=ft.FontWeight.W_600),
                                                        ft.Text(f"阈值：{thr}%", size=12, color=ft.Colors.GREY_700),
                                                    ],
                                                    spacing=2,
                                                    expand=True,
                                                ),
                                                ft.IconButton(icon=ft.Icons.DELETE, icon_color=ft.Colors.RED_700, on_click=_del_factory(code)),
                                            ],
                                            alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                                        ),
                                    )
                                )
                            )

                    config_col.controls = items
                except Exception as exc:
                    config_col.controls = [ft.Text(f"加载失败：{exc}", color=ft.Colors.RED_700)]
                finally:
                    page.update()

            fut.add_done_callback(_done)

        def refresh_all(force: bool = False) -> None:
            set_loading(True)

            def _job():
                _load_signals()
                _load_configs()
                return True

            fut = _run_io(_job)
            fut.add_done_callback(lambda _f: (set_loading(False), page.update()))

        activity_tabbar.tabs = [ft.Tab(label="异动信号"), ft.Tab(label="异动配置")]
        activity_tabview.controls = [signals_col, config_col]
        tabs.length = 2
        root = ft.Column(
            controls=[
                ft.Row([ft.Text("异动监控", weight=ft.FontWeight.W_600), ft.IconButton(icon=ft.Icons.REFRESH, on_click=lambda _e: refresh_all(True))], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                tabs,
            ],
            expand=True,
        )
        refresh_all(True)
        return root, refresh_all

    # -----------------------------
    # AI 状态页
    # -----------------------------
    def page_ai_status() -> tuple[ft.Control, Callable[[bool], None]]:
        status_txt = ft.Text("加载中...", selectable=True)

        def refresh(force: bool = False) -> None:
            set_loading(True)

            def _job():
                return api.get_json("/api/ai/status")

            fut = _run_io(_job)

            def _done(_f: concurrent.futures.Future):
                try:
                    st = _f.result() or {}
                    lines = [
                        f"enabled: {st.get('enabled')}",
                        f"base_url: {st.get('base_url')}",
                        f"has_api_key: {st.get('has_api_key')}",
                        f"template_version: {st.get('template_version')}",
                        f"queue_size: {st.get('queue_size')}",
                        f"pending_count: {st.get('pending_count')}",
                        f"inflight: {st.get('inflight_code')} {st.get('inflight_name') or ''}".strip(),
                        f"inflight_started_at: {st.get('inflight_started_at')}",
                        f"last_generated: {st.get('last_generated_code')} @ {st.get('last_generated_at')}",
                        f"last_error: {st.get('last_error_code')} @ {st.get('last_error_at')}",
                        f"last_error_message: {st.get('last_error_message')}",
                    ]
                    status_txt.value = "\n".join(lines)
                except Exception as exc:
                    status_txt.value = f"加载失败：{exc}"
                finally:
                    set_loading(False)
                    page.update()

            fut.add_done_callback(_done)

        root = ft.Column(
            controls=[
                ft.Row([ft.Text("AI 状态", weight=ft.FontWeight.W_600), ft.IconButton(icon=ft.Icons.REFRESH, on_click=lambda _e: refresh(True))], alignment=ft.MainAxisAlignment.SPACE_BETWEEN),
                ft.Container(padding=12, border_radius=8, bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST, content=status_txt),
                ft.Text("说明：此测试版 App 后端地址固定不可修改。", size=12, color=ft.Colors.GREY_600),
            ],
            expand=True,
        )
        refresh(True)
        return root, refresh

    # -----------------------------
    # 底部导航（移动端）
    # -----------------------------
    pages = [
        ("自选", ft.Icons.STAR, page_watchlist),
        ("持仓", ft.Icons.ACCOUNT_BALANCE_WALLET, page_positions),
        ("信号", ft.Icons.SHOW_CHART, page_signals),
        ("异动", ft.Icons.NOTIFICATIONS, page_activity),
        ("AI", ft.Icons.SMART_TOY, page_ai_status),
    ]
    page_cache: dict[int, ft.Control] = {}
    page_refreshers: dict[int, Callable[[bool], None]] = {}

    def render_tab(idx: int) -> None:
        idx = max(0, min(idx, len(pages) - 1))
        title, _icon, builder = pages[idx]
        page.appbar = ft.AppBar(title=ft.Text(f"StockMonitor · {title}"), bgcolor=ft.Colors.SURFACE_CONTAINER_HIGHEST)
        if idx not in page_cache:
            tab_control, tab_refresh = builder()
            page_cache[idx] = tab_control
            page_refreshers[idx] = tab_refresh
        content.content = page_cache[idx]
        page.update()

    NavigationBarDestination = getattr(ft, "NavigationBarDestination", None) or getattr(ft, "NavigationDestination")
    center_alignment = getattr(getattr(ft, "alignment", None), "center", None) or ft.Alignment.CENTER

    nav = ft.NavigationBar(
        destinations=[NavigationBarDestination(icon=icon, label=label) for (label, icon, _builder) in pages],
        selected_index=0,
        on_change=lambda e: render_tab(int(e.control.selected_index)),
    )

    def on_route_change(e: ft.RouteChangeEvent) -> None:
        if e.route.startswith("/analyze/"):
            page.update()
            return
        while len(page.views) > 1:
            page.views.pop()
        page.update()

    def on_view_pop(e: ft.ViewPopEvent) -> None:
        page.views.pop()
        top = page.views[-1]
        page.push_route(top.route)

    page.on_route_change = on_route_change
    page.on_view_pop = on_view_pop

    page.views.clear()
    page.views.append(
        ft.View(
            route="/",
            controls=[ft.Stack([content, ft.Container(content=loading, alignment=center_alignment)])],
            navigation_bar=nav,
        )
    )
    render_tab(0)
    page.push_route("/")


if __name__ == "__main__":
    ft.run(main)
