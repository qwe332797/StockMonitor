import csv
import sys
from datetime import datetime
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.collector_client import SinaCollectorClient
from core.indicators import enrich_records
from core.strategy import analyze_strategy, STRATEGY_3


CODES = [
    "sh515790",
    "sh561910",
    "sh600089",
    "sh600343",
    "sh600580",
    "sh600703",
    "sh600879",
    "sh601012",
    "sh601689",
    "sh603112",
    "sh603122",
    "sh603200",
    "sh603663",
    "sz000070",
    "sz000559",
    "sz002050",
    "sz002074",
    "sz002167",
    "sz002340",
    "sz002413",
    "sz002506",
]


def _to_float(value):
    try:
        if value is None:
            return None
        return float(value)
    except Exception:
        return None


def _pick_dynamic_stop(avg_range_pct: float) -> int:
    # 方案二：平均振幅 > 3.5% 用 -5%，否则用 -3%
    if avg_range_pct is None:
        return 5
    return 5 if avg_range_pct > 3.5 else 3


def run_batch_backtest(scale: int = 240, count: int = 400) -> Path:
    client = SinaCollectorClient()
    output_dir = ROOT / "output"
    output_dir.mkdir(parents=True, exist_ok=True)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = output_dir / f"quick_batch_backtest_scheme12_{ts}.csv"

    rows = []
    for raw_code in CODES:
        code = client.normalize_code(raw_code)
        if not code:
            print(f"[跳过] 代码无效: {raw_code}")
            continue

        print(f"[处理] {code} ...")
        kline = client.fetch_kline(code, scale=scale, count=count)
        if not kline:
            print(f"[失败] 无法抓取K线: {code}")
            rows.append(
                {
                    "code": code,
                    "scheme": "scheme1_fixed_stop",
                    "stop_loss_pct": 5,
                    "avg_range_pct": None,
                    "trade_count": None,
                    "win_rate_exit_rule": None,
                    "avg_pnl_exit_rule": None,
                    "total_pnl_pct": None,
                    "final_capital": None,
                }
            )
            rows.append(
                {
                    "code": code,
                    "scheme": "scheme2_dynamic_stop",
                    "stop_loss_pct": None,
                    "avg_range_pct": None,
                    "trade_count": None,
                    "win_rate_exit_rule": None,
                    "avg_pnl_exit_rule": None,
                    "total_pnl_pct": None,
                    "final_capital": None,
                }
            )
            continue

        enriched = enrich_records(kline)

        # 先跑一次 -5%，拿到平均振幅，并作为方案一结果
        fixed_result = analyze_strategy(STRATEGY_3, code, enriched, stop_loss_pct=5)
        fixed_extra = fixed_result.get("extra") or {}
        avg_range_pct = _to_float(fixed_extra.get("avg_range_pct"))

        rows.append(
            {
                "code": code,
                "scheme": "scheme1_fixed_stop",
                "stop_loss_pct": 5,
                "avg_range_pct": fixed_extra.get("avg_range_pct"),
                "trade_count": fixed_extra.get("trade_count"),
                "win_rate_exit_rule": fixed_extra.get("win_rate_exit_rule"),
                "avg_pnl_exit_rule": fixed_extra.get("avg_pnl_exit_rule"),
                "total_pnl_pct": fixed_extra.get("total_pnl_pct"),
                "final_capital": fixed_extra.get("final_capital"),
            }
        )

        dynamic_stop = _pick_dynamic_stop(avg_range_pct)
        dynamic_result = analyze_strategy(STRATEGY_3, code, enriched, stop_loss_pct=dynamic_stop)
        dynamic_extra = dynamic_result.get("extra") or {}
        rows.append(
            {
                "code": code,
                "scheme": "scheme2_dynamic_stop",
                "stop_loss_pct": dynamic_stop,
                "avg_range_pct": dynamic_extra.get("avg_range_pct"),
                "trade_count": dynamic_extra.get("trade_count"),
                "win_rate_exit_rule": dynamic_extra.get("win_rate_exit_rule"),
                "avg_pnl_exit_rule": dynamic_extra.get("avg_pnl_exit_rule"),
                "total_pnl_pct": dynamic_extra.get("total_pnl_pct"),
                "final_capital": dynamic_extra.get("final_capital"),
            }
        )

    headers = [
        "code",
        "scheme",
        "stop_loss_pct",
        "avg_range_pct",
        "trade_count",
        "win_rate_exit_rule",
        "avg_pnl_exit_rule",
        "total_pnl_pct",
        "final_capital",
    ]
    with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)

    print("\n===== 两方案汇总(跨全部代码) =====")
    for scheme in ("scheme1_fixed_stop", "scheme2_dynamic_stop"):
        bucket = [r for r in rows if r["scheme"] == scheme and r["total_pnl_pct"] is not None]
        if not bucket:
            print(f"{scheme}: 无有效数据")
            continue
        avg_ret = mean([float(r["total_pnl_pct"]) for r in bucket])
        avg_win = mean([float(r["win_rate_exit_rule"]) for r in bucket if r["win_rate_exit_rule"] is not None])
        avg_amp = mean([float(r["avg_range_pct"]) for r in bucket if r["avg_range_pct"] is not None])
        print(
            f"{scheme} | 样本:{len(bucket)} | 平均总收益:{avg_ret:.2f}% | 平均胜率:{avg_win:.2f}% | 平均振幅:{avg_amp:.2f}%"
        )

    print("\n===== 单代码结果 =====")
    code_map = {}
    for r in rows:
        code_map.setdefault(r["code"], []).append(r)
    for code, items in sorted(code_map.items()):
        fixed = next((x for x in items if x["scheme"] == "scheme1_fixed_stop"), None)
        dynamic = next((x for x in items if x["scheme"] == "scheme2_dynamic_stop"), None)
        if not fixed or not dynamic:
            print(f"{code} | 数据不完整")
            continue
        print(
            f"{code} | 平均振幅:{fixed.get('avg_range_pct')}% | "
            f"方案一(-5%)收益:{fixed.get('total_pnl_pct')}% | "
            f"方案二(-{dynamic.get('stop_loss_pct')}%)收益:{dynamic.get('total_pnl_pct')}%"
        )

    print(f"\nCSV结果文件: {csv_path.resolve()}")
    return csv_path


if __name__ == "__main__":
    run_batch_backtest(scale=240, count=400)
