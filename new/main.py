import argparse
from pathlib import Path

from src.chart_renderer import render_chart_html
from src.collector_client import SinaCollectorClient
from src.indicators import enrich_records
from src.strategy import get_strategy_points


def parse_args():
    parser = argparse.ArgumentParser(description="抓取历史股票数据并生成K线图。")
    # 兼容两种用法：
    # 1) python new/main.py --code 000001
    # 2) python new/main.py 000001
    parser.add_argument("code", nargs="?", help="股票代码，例如 000001 或 sz000001")
    parser.add_argument("--code", dest="code_opt", default=None, help="股票代码，例如 000001 或 sz000001")
    parser.add_argument("--count", type=int, default=240, help="拉取K线条数，默认240")
    parser.add_argument("--scale", type=int, default=240, help="K线周期，240表示日K")
    parser.add_argument("--output-dir", default="", help="输出目录，默认写入 new/output")
    parser.add_argument("--title", default="", help="图表标题，可选")
    return parser.parse_args()


def main():
    args = parse_args()

    client = SinaCollectorClient()
    raw_code = (args.code_opt or args.code or "").strip()
    if not raw_code:
        raw_code = input("请输入股票代码（例如 000001 或 sz000001）: ").strip()

    normalized_code = client.normalize_code(raw_code)
    if not normalized_code:
        raise SystemExit(f"股票代码无效: {raw_code}")

    rows = client.fetch_kline(normalized_code, scale=args.scale, count=args.count)
    if not rows:
        raise SystemExit(f"K线数据抓取失败: {normalized_code}")

    enriched = enrich_records(rows)
    strategy_points = get_strategy_points(normalized_code, enriched)

    base_dir = Path(__file__).resolve().parent
    output_dir = Path(args.output_dir) if args.output_dir else (base_dir / "output")
    output_path = output_dir / f"{normalized_code}_kline.html"
    render_chart_html(
        code=normalized_code,
        records=enriched,
        strategy_points=strategy_points,
        output_path=output_path,
        title=args.title,
    )

    print(f"代码: {normalized_code}")
    print(f"数据条数: {len(enriched)}")
    print(f"输出文件: {output_path.resolve()}")


if __name__ == "__main__":
    main()
