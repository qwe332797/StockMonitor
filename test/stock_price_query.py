import requests
import json
import sys
import os
import time

# 参考项目配置中的常量
SINA_REFERER = "https://finance.sina.com.cn/"
HTTP_TIMEOUT = 8

def search_stock(keyword):
    """
    搜索股票代码和名称
    """
    url = f"https://suggest3.sinajs.cn/suggest/key={keyword}"
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": SINA_REFERER,
    }

    try:
        resp = requests.get(url, headers=headers, timeout=HTTP_TIMEOUT)
        resp.encoding = "gbk"
        text = resp.text
        if '="' not in text:
            return None

        payload = text.split('="', 1)[1].rstrip('";')
        if not payload:
            return None

        first_match = payload.split(";")[0]
        parts = [part.strip() for part in first_match.split(",") if part.strip()]

        if len(parts) < 4:
            return None

        return {
            "name": parts[0],
            "code": parts[3]
        }
    except Exception as e:
        print(f"搜索出错: {e}")
        return None

def get_latest_price(code):
    """
    获取股票最新报价
    """
    url = f"http://hq.sinajs.cn/list={code}"
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": SINA_REFERER,
    }

    try:
        resp = requests.get(url, headers=headers, timeout=HTTP_TIMEOUT)
        resp.encoding = "gbk"
        line = resp.text.strip()

        if '="' not in line:
            return None

        payload = line.split('="', 1)[1].rstrip('";')
        parts = payload.split(",")

        if len(parts) < 10:
            return None

        return {
            "name": parts[0],
            "open": parts[1],
            "prev_close": parts[2],
            "price": parts[3],
            "high": parts[4],
            "low": parts[5],
            "volume": parts[8],
            "date": parts[30],
            "time": parts[31]
        }
    except Exception as e:
        print(f"获取报价出错: {e}")
        return None

def fetch_historical_kline(code, days=720):
    """
    获取历史 K 线数据 (日线)
    """
    # scale=240 表示日线
    url = f"https://quotes.sina.cn/cn/api/jsonp.php/var%20_{code}_240/CN_MarketDataService.getKLineData"
    params = {
        "symbol": code,
        "scale": 240,
        "ma": "no",
        "datalen": days,
    }
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Referer": SINA_REFERER,
    }

    print(f"正在抓取 {code} 最近 {days} 天的历史行情...")

    try:
        resp = requests.get(url, headers=headers, params=params, timeout=HTTP_TIMEOUT)
        text = resp.text

        # 提取 JSON 数组部分
        start = text.find("[")
        end = text.rfind("]")
        if start == -1 or end == -1:
            return []

        payload = text[start : end + 1]
        data = json.loads(payload)
        return data
    except Exception as e:
        print(f"获取历史数据出错: {e}")
        return []

def save_history_to_file(name, code, history_data):
    """
    将历史数据保存到 CSV 文件
    """
    if not history_data:
        print("没有历史数据可保存。")
        return

    filename = f"C:/Users/Admin/Desktop/新建文件夹/StockMonitor/test/{name}_{code}_history.csv"
    try:
        with open(filename, "w", encoding="utf-8") as f:
            f.write("日期,开盘价,最高价,最低价,收盘价,成交量\n")
            for item in history_data:
                # 接口返回的字段: day, open, high, low, close, volume
                line = f"{item['day']},{item['open']},{item['high']},{item['low']},{item['close']},{item['volume']}\n"
                f.write(line)
        print(f"历史数据已成功保存至: {filename} (共 {len(history_data)} 条记录)")
    except Exception as e:
        print(f"保存历史文件失败: {str(e)}")

def query_stock(keyword):
    print(f"\n查询关键字: {keyword}")

    # 1. 搜索
    stock_info = search_stock(keyword)
    if not stock_info:
        print("找不到该股票。")
        return

    name = stock_info['name']
    code = stock_info['code']
    print(f"匹配到股票: {name} ({code})")

    # 2. 实时行情
    price_data = get_latest_price(code)
    if price_data:
        price = float(price_data['price'])
        prev_close = float(price_data['prev_close'])
        change = price - prev_close
        change_pct = (change / prev_close * 100) if prev_close > 0 else 0
        symbol = "+" if change >= 0 else ""

        print("-" * 30)
        print(f"当前价格: {price:.2f} ({symbol}{change:.2f}, {symbol}{change_pct:.2f}%)")
        print(f"更新时间: {price_data['date']} {price_data['time']}")
        print("-" * 30)

    # 3. 询问是否抓取历史数据
    choice = input(f"\n是否抓取 {name} 的历史行情数据? (y/n): ").strip().lower()
    if choice == 'y':
        try:
            days_input = input("请输入需要抓取的天数 (默认 720): ").strip()
            days = int(days_input) if days_input else 720

            history = fetch_historical_kline(code, days)
            if history:
                save_history_to_file(name, code, history)
            else:
                print("未获取到历史数据。")
        except ValueError:
            print("输入的天数格式不正确。")

if __name__ == "__main__":
    if len(sys.argv) > 1:
        query_stock(sys.argv[1])
    else:
        user_input = input("请输入股票名称或代码: ")
        if user_input.strip():
            query_stock(user_input)
