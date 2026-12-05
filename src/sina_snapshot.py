"""新浪全市场快照：一次拿到价格、PB、市值、换手率、名称。

比逐只取价信息量大得多，且不依赖不通的 push2.eastmoney.com。
pb/mktcap/nmc/turnoverratio 是东财 F10 之外能拿到的现成估值与流动性指标。
"""
import json
import time
from concurrent.futures import ThreadPoolExecutor

import requests

URL = ('https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/'
       'Market_Center.getHQNodeData?page={page}&num=100&sort=symbol&asc=1&node=hs_a')

HEADERS = {
    'User-Agent': ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                   '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'),
    'Referer': 'https://finance.sina.com.cn',
}

# 字段说明：
#   trade          现价（停牌为 0）
#   pb             市净率
#   mktcap         总市值（万元）
#   nmc            流通市值（万元）
#   turnoverratio  换手率（%）
#   amount         成交额（元）
FIELDS = ('code', 'name', 'trade', 'pb', 'mktcap', 'nmc', 'turnoverratio', 'amount')


def _fetch_page(page, retries=3):
    last = None
    for _ in range(retries):
        try:
            r = requests.get(URL.format(page=page), headers=HEADERS, timeout=(8, 20))
            r.raise_for_status()
            return json.loads(r.content.decode('utf-8', errors='ignore')) or []
        except Exception as e:
            last = e
            time.sleep(0.5)
    print(f'[WARN] 新浪第 {page} 页失败: {type(last).__name__}')
    return []


def fetch_all(max_pages=70):
    """拉取全市场快照，返回 [{字段: 值}]。按代码去重。"""
    out = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        for rows in ex.map(_fetch_page, range(1, max_pages + 1)):
            for row in rows:
                code = str(row.get('code', '')).strip().zfill(6)[:6]
                if len(code) == 6 and code.isdigit():
                    out[code] = {k: row.get(k) for k in FIELDS}
    print(f'[sina] 拿到 {len(out)} 只全市场快照')
    return out


def to_price_rows(snapshot):
    """转成 price csv 用的 {代码: 价格}，停牌价 0 的沿用最近收盘价。"""
    prices = {}
    stopped = []
    for code, row in snapshot.items():
        try:
            p = float(row.get('trade') or 0)
        except (TypeError, ValueError):
            p = 0.0
        if p > 0:
            prices[code] = p
        else:
            stopped.append(code)
    if stopped:
        print(f'[WARN] {len(stopped)} 只无成交价（停牌/未开盘）')
    return prices, stopped