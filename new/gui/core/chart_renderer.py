import html
import json
from pathlib import Path
from typing import List


def _split_day(value: str) -> str:
    return str(value).split(" ")[0]


def _build_mark_points(strategy_points: List[dict]) -> List[dict]:
    mark_points: List[dict] = []
    for point in strategy_points:
        point_date = point.get("date")
        point_price = point.get("price")
        point_label = point.get("label", "SIGNAL")
        point_kind = point.get("kind", "")
        if not point_date or point_price is None:
            continue

        color = "#1d4ed8"
        if point_kind == "spike":
            color = "#ef4444"
        elif point_kind == "entry":
            color = "#16a34a"
        elif point_kind == "exit":
            color = "#f59e0b"

        mark_points.append(
            {
                "name": point_label,
                "value": point_label,
                "coord": [_split_day(point_date), float(point_price)],
                "itemStyle": {"color": color},
                "label": {"color": "#ffffff", "fontSize": 10},
            }
        )
    return mark_points


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _normalize_trades(strategy_trades: List[dict]) -> List[dict]:
    normalized: List[dict] = []
    for index, trade in enumerate(strategy_trades or [], start=1):
        pnl_pct = _to_float(trade.get("pnl_pct"))
        if pnl_pct is None:
            pnl_pct = _to_float(trade.get("pnl_5d"))
        if pnl_pct is None:
            pnl_pct = _to_float(trade.get("pnl_3d"))
        if pnl_pct is None:
            pnl_pct = _to_float(trade.get("pnl_4d"))

        normalized.append(
            {
                "idx": index,
                "entry_date": trade.get("entry_date"),
                "exit_date": trade.get("exit_date"),
                "exit_reason": trade.get("exit_reason"),
                "pnl_pct": pnl_pct,
                "pnl_3d": trade.get("pnl_3d"),
                "pnl_4d": trade.get("pnl_4d"),
                "pnl_5d": trade.get("pnl_5d"),
            }
        )
    return normalized


def render_chart_html(
    code: str,
    records: List[dict],
    strategy_points: List[dict],
    output_path: Path,
    title: str = "",
    strategy_report_text: str = "",
    strategy_trades: List[dict] = None,
) -> Path:
    dates = [_split_day(row["day"]) for row in records]
    kline_data = [[row["open"], row["close"], row["low"], row["high"]] for row in records]
    ma5 = [row.get("ma5") for row in records]
    ma10 = [row.get("ma10") for row in records]
    ma20 = [row.get("ma20") for row in records]
    dif = [row.get("dif") for row in records]
    dea = [row.get("dea") for row in records]

    volume_data = []
    macd_data = []
    for row in records:
        is_up = float(row["close"]) >= float(row["open"])
        volume_data.append({"value": row["volume"], "itemStyle": {"color": "#ef232a" if is_up else "#14b143"}})
        macd_value = row.get("macd") or 0.0
        macd_data.append({"value": macd_value, "itemStyle": {"color": "#ef232a" if macd_value >= 0 else "#14b143"}})

    mark_point_data = _build_mark_points(strategy_points)
    trades_data = _normalize_trades(strategy_trades or [])
    chart_title = title or f"{code} 日K图"
    escaped_report = html.escape(strategy_report_text or "暂无策略回测结果。")

    html_text = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{chart_title}</title>
  <script src="https://cdn.jsdelivr.net/npm/echarts@5/dist/echarts.min.js"></script>
  <style>
    html, body {{
      margin: 0;
      height: 100%;
      background: linear-gradient(180deg, #f8fafc, #eef2ff);
      font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
      color: #0f172a;
    }}
    .page {{
      height: 100%;
      display: flex;
      flex-direction: column;
      gap: 12px;
      padding: 12px;
      box-sizing: border-box;
    }}
    .card {{
      background: rgba(255,255,255,0.92);
      border: 1px solid #dbe5ff;
      border-radius: 12px;
      padding: 12px 14px;
    }}
    .report {{
      white-space: pre-wrap;
      line-height: 1.55;
      font-size: 13px;
      max-height: 34vh;
      overflow: auto;
    }}
    .toolbar {{
      display: flex;
      align-items: center;
      gap: 8px;
      margin-bottom: 10px;
      flex-wrap: wrap;
    }}
    .btn {{
      border: 1px solid #cbd5e1;
      border-radius: 8px;
      background: #ffffff;
      color: #0f172a;
      padding: 6px 12px;
      font-size: 12px;
      cursor: pointer;
    }}
    .btn.active {{
      background: #1d4ed8;
      color: #ffffff;
      border-color: #1d4ed8;
    }}
    .stats {{
      font-size: 12px;
      color: #334155;
      margin-left: auto;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 12px;
    }}
    th, td {{
      border-bottom: 1px solid #e2e8f0;
      text-align: left;
      padding: 6px 4px;
      white-space: nowrap;
    }}
    .win {{ color: #16a34a; font-weight: 600; }}
    .loss {{ color: #dc2626; font-weight: 600; }}
    #tradeBody {{
      max-height: 260px;
      overflow: auto;
      display: block;
    }}
    #tradeTable thead, #tradeTable tbody tr {{
      display: table;
      width: 100%;
      table-layout: fixed;
    }}
    #chart {{
      flex: 1;
      min-height: 620px;
      border-radius: 12px;
      overflow: hidden;
      background: #ffffff;
      border: 1px solid #dbe5ff;
    }}
  </style>
</head>
<body>
  <div class="page">
    <div class="card report">{escaped_report}</div>
    <div class="card">
      <div class="toolbar">
        <strong>交易筛选：</strong>
        <button class="btn active" data-filter="all">全部</button>
        <button class="btn" data-filter="win">只看胜利</button>
        <button class="btn" data-filter="loss">只看亏损</button>
        <span class="stats" id="tradeStats"></span>
      </div>
      <table id="tradeTable">
        <thead>
          <tr>
            <th>序号</th>
            <th>入场</th>
            <th>离场</th>
            <th>离场原因</th>
            <th>离场盈亏%</th>
            <th>3天%</th>
            <th>4天%</th>
            <th>5天%</th>
          </tr>
        </thead>
        <tbody id="tradeBody"></tbody>
      </table>
    </div>
    <div id="chart"></div>
  </div>
  <script>
    const dates = {json.dumps(dates, ensure_ascii=False)};
    const klineData = {json.dumps(kline_data, ensure_ascii=False)};
    const ma5 = {json.dumps(ma5, ensure_ascii=False)};
    const ma10 = {json.dumps(ma10, ensure_ascii=False)};
    const ma20 = {json.dumps(ma20, ensure_ascii=False)};
    const volumeData = {json.dumps(volume_data, ensure_ascii=False)};
    const difData = {json.dumps(dif, ensure_ascii=False)};
    const deaData = {json.dumps(dea, ensure_ascii=False)};
    const macdData = {json.dumps(macd_data, ensure_ascii=False)};
    const markPoints = {json.dumps(mark_point_data, ensure_ascii=False)};
    const trades = {json.dumps(trades_data, ensure_ascii=False)};

    const chart = echarts.init(document.getElementById("chart"));
    const option = {{
      animation: false,
      title: {{
        text: "{chart_title}",
        left: 24,
        top: 16,
        textStyle: {{ fontSize: 18, fontWeight: "bold", color: "#0f172a" }}
      }},
      legend: {{
        top: 52,
        data: ["日K", "MA5", "MA10", "MA20", "成交量", "MACD", "DIF", "DEA"]
      }},
      tooltip: {{ trigger: "axis", axisPointer: {{ type: "cross" }} }},
      axisPointer: {{ link: [{{ xAxisIndex: [0, 1, 2] }}] }},
      grid: [
        {{ left: "8%", right: "4%", top: 90, height: "42%" }},
        {{ left: "8%", right: "4%", top: "57%", height: "12%" }},
        {{ left: "8%", right: "4%", top: "73%", height: "17%" }}
      ],
      xAxis: [
        {{ type: "category", data: dates, boundaryGap: false, axisLine: {{ onZero: false }}, min: "dataMin", max: "dataMax" }},
        {{ type: "category", gridIndex: 1, data: dates, boundaryGap: false, axisLabel: {{ show: false }}, axisTick: {{ show: false }}, splitLine: {{ show: false }}, min: "dataMin", max: "dataMax" }},
        {{ type: "category", gridIndex: 2, data: dates, boundaryGap: false, axisTick: {{ show: false }}, splitLine: {{ show: false }}, min: "dataMin", max: "dataMax" }}
      ],
      yAxis: [
        {{ scale: true, splitArea: {{ show: false }} }},
        {{ gridIndex: 1, scale: true, splitNumber: 2 }},
        {{ gridIndex: 2, scale: true, splitNumber: 4 }}
      ],
      dataZoom: [
        {{ type: "inside", xAxisIndex: [0, 1, 2], start: 70, end: 100 }},
        {{ show: true, type: "slider", xAxisIndex: [0, 1, 2], top: "93%", start: 70, end: 100 }}
      ],
      series: [
        {{
          name: "日K",
          type: "candlestick",
          data: klineData,
          itemStyle: {{ color: "#ef232a", color0: "#14b143", borderColor: "#ef232a", borderColor0: "#14b143" }},
          markPoint: markPoints.length ? {{ symbol: "pin", symbolSize: 32, data: markPoints }} : undefined
        }},
        {{ name: "MA5", type: "line", data: ma5, smooth: true, showSymbol: false, lineStyle: {{ width: 1, color: "#f59e0b" }} }},
        {{ name: "MA10", type: "line", data: ma10, smooth: true, showSymbol: false, lineStyle: {{ width: 1, color: "#3b82f6" }} }},
        {{ name: "MA20", type: "line", data: ma20, smooth: true, showSymbol: false, lineStyle: {{ width: 1, color: "#8b5cf6" }} }},
        {{ name: "成交量", type: "bar", xAxisIndex: 1, yAxisIndex: 1, data: volumeData }},
        {{ name: "MACD", type: "bar", xAxisIndex: 2, yAxisIndex: 2, data: macdData }},
        {{ name: "DIF", type: "line", xAxisIndex: 2, yAxisIndex: 2, data: difData, smooth: true, showSymbol: false, lineStyle: {{ width: 1, color: "#e67e22" }} }},
        {{ name: "DEA", type: "line", xAxisIndex: 2, yAxisIndex: 2, data: deaData, smooth: true, showSymbol: false, lineStyle: {{ width: 1, color: "#16a085" }} }}
      ]
    }};
    chart.setOption(option);
    window.addEventListener("resize", () => chart.resize());

    const tradeBody = document.getElementById("tradeBody");
    const tradeStats = document.getElementById("tradeStats");
    const filterButtons = Array.from(document.querySelectorAll(".btn[data-filter]"));

    function isWin(trade) {{
      return typeof trade.pnl_pct === "number" && trade.pnl_pct > 0;
    }}
    function isLoss(trade) {{
      return typeof trade.pnl_pct === "number" && trade.pnl_pct < 0;
    }}
    function fmt(value) {{
      if (value === null || value === undefined || value === "") return "-";
      return String(value);
    }}

    function renderTrades(filterType) {{
      let filtered = trades;
      if (filterType === "win") filtered = trades.filter(isWin);
      if (filterType === "loss") filtered = trades.filter(isLoss);

      tradeBody.innerHTML = filtered.map(t => {{
        let pnlClass = "";
        if (isWin(t)) pnlClass = "win";
        if (isLoss(t)) pnlClass = "loss";
        return `
          <tr>
            <td>${{t.idx}}</td>
            <td>${{fmt(t.entry_date)}}</td>
            <td>${{fmt(t.exit_date)}}</td>
            <td>${{fmt(t.exit_reason)}}</td>
            <td class="${{pnlClass}}">${{fmt(t.pnl_pct)}}</td>
            <td>${{fmt(t.pnl_3d)}}</td>
            <td>${{fmt(t.pnl_4d)}}</td>
            <td>${{fmt(t.pnl_5d)}}</td>
          </tr>`;
      }}).join("");

      const winCount = filtered.filter(isWin).length;
      const lossCount = filtered.filter(isLoss).length;
      tradeStats.textContent = `当前显示 ${{filtered.length}} 笔（胜利 ${{winCount}} / 亏损 ${{lossCount}}）`;
    }}

    filterButtons.forEach(btn => {{
      btn.addEventListener("click", () => {{
        filterButtons.forEach(x => x.classList.remove("active"));
        btn.classList.add("active");
        renderTrades(btn.dataset.filter);
      }});
    }});

    renderTrades("all");
  </script>
</body>
</html>"""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html_text, encoding="utf-8")
    return output_path
