import json
from pathlib import Path
from typing import List


def _split_day(value: str) -> str:
    return str(value).split(" ")[0]


def render_chart_html(
    code: str,
    records: List[dict],
    strategy_points: List[dict],
    output_path: Path,
    title: str = "",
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
        volume_data.append(
            {
                "value": row["volume"],
                "itemStyle": {"color": "#ef232a" if is_up else "#14b143"},
            }
        )
        macd_val = row.get("macd") or 0.0
        macd_data.append(
            {
                "value": macd_val,
                "itemStyle": {"color": "#ef232a" if macd_val >= 0 else "#14b143"},
            }
        )

    mark_point_data = []
    for point in strategy_points:
        date = point.get("date")
        price = point.get("price")
        label = point.get("label", "SIGNAL")
        if date and price is not None:
            mark_point_data.append(
                {
                    "name": label,
                    "value": label,
                    "coord": [_split_day(date), float(price)],
                }
            )

    chart_title = title or f"{code} 日K图"

    html = f"""<!DOCTYPE html>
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
      background: #f4f6fb;
      font-family: "Microsoft YaHei", "PingFang SC", sans-serif;
    }}
    #chart {{
      width: 100%;
      height: 100%;
      min-height: 700px;
    }}
  </style>
</head>
<body>
  <div id="chart"></div>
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

    const chart = echarts.init(document.getElementById("chart"));

    const option = {{
      animation: false,
      title: {{
        text: "{chart_title}",
        left: 20,
        top: 10,
        textStyle: {{
          fontSize: 16,
          fontWeight: "bold"
        }}
      }},
      legend: {{
        top: 40,
        data: ["日K", "MA5", "MA10", "MA20", "成交量", "MACD", "DIF", "DEA"]
      }},
      tooltip: {{
        trigger: "axis",
        axisPointer: {{
          type: "cross"
        }}
      }},
      axisPointer: {{
        link: [
          {{
            xAxisIndex: [0, 1, 2]
          }}
        ]
      }},
      grid: [
        {{ left: "8%", right: "4%", top: 75, height: "44%" }},
        {{ left: "8%", right: "4%", top: "58%", height: "12%" }},
        {{ left: "8%", right: "4%", top: "74%", height: "16%" }}
      ],
      xAxis: [
        {{
          type: "category",
          data: dates,
          boundaryGap: false,
          axisLine: {{ onZero: false }},
          min: "dataMin",
          max: "dataMax"
        }},
        {{
          type: "category",
          gridIndex: 1,
          data: dates,
          boundaryGap: false,
          axisLabel: {{ show: false }},
          axisTick: {{ show: false }},
          splitLine: {{ show: false }},
          min: "dataMin",
          max: "dataMax"
        }},
        {{
          type: "category",
          gridIndex: 2,
          data: dates,
          boundaryGap: false,
          axisLabel: {{ show: true }},
          axisTick: {{ show: false }},
          splitLine: {{ show: false }},
          min: "dataMin",
          max: "dataMax"
        }}
      ],
      yAxis: [
        {{
          scale: true,
          splitArea: {{ show: false }}
        }},
        {{
          gridIndex: 1,
          scale: true,
          splitNumber: 2
        }},
        {{
          gridIndex: 2,
          scale: true,
          splitNumber: 4
        }}
      ],
      dataZoom: [
        {{
          type: "inside",
          xAxisIndex: [0, 1, 2],
          start: 70,
          end: 100
        }},
        {{
          show: true,
          type: "slider",
          xAxisIndex: [0, 1, 2],
          top: "93%",
          start: 70,
          end: 100
        }}
      ],
      series: [
        {{
          name: "日K",
          type: "candlestick",
          data: klineData,
          itemStyle: {{
            color: "#ef232a",
            color0: "#14b143",
            borderColor: "#ef232a",
            borderColor0: "#14b143"
          }},
          markPoint: markPoints.length
            ? {{
                symbol: "pin",
                symbolSize: 45,
                data: markPoints
              }}
            : undefined
        }},
        {{
          name: "MA5",
          type: "line",
          data: ma5,
          smooth: true,
          showSymbol: false,
          lineStyle: {{ width: 1, color: "#f5a623" }}
        }},
        {{
          name: "MA10",
          type: "line",
          data: ma10,
          smooth: true,
          showSymbol: false,
          lineStyle: {{ width: 1, color: "#4a90e2" }}
        }},
        {{
          name: "MA20",
          type: "line",
          data: ma20,
          smooth: true,
          showSymbol: false,
          lineStyle: {{ width: 1, color: "#7b61ff" }}
        }},
        {{
          name: "成交量",
          type: "bar",
          xAxisIndex: 1,
          yAxisIndex: 1,
          data: volumeData
        }},
        {{
          name: "MACD",
          type: "bar",
          xAxisIndex: 2,
          yAxisIndex: 2,
          data: macdData
        }},
        {{
          name: "DIF",
          type: "line",
          xAxisIndex: 2,
          yAxisIndex: 2,
          data: difData,
          smooth: true,
          showSymbol: false,
          lineStyle: {{ width: 1, color: "#e67e22" }}
        }},
        {{
          name: "DEA",
          type: "line",
          xAxisIndex: 2,
          yAxisIndex: 2,
          data: deaData,
          smooth: true,
          showSymbol: false,
          lineStyle: {{ width: 1, color: "#16a085" }}
        }}
      ]
    }};

    chart.setOption(option);
    window.addEventListener("resize", () => chart.resize());
  </script>
</body>
</html>
"""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8")
    return output_path
