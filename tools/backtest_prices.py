"""回测用历史价格缓存：腾讯前复权日线 -> /tmp/bt_prices/<code>.csv.gz

列：date,close,volume(手)。qfq 保证跨除权连续（回测口径），PB 仍用快照里的
时点值，不受 qfq 影响。
"""
import concurrent.futures as cf
import csv
import gzip
import os
import sys
import time

import requests

OUT = '/tmp/bt_prices'
UA = {'User-Agent': 'Mozilla/5.0', 'Referer': 'https://gu.qq.com/'}
START, END = '2024-11-01', '2026-12-08'


def prefix(code):
    if code.startswith(('6', '9')):
        return 'sh'
    if code.startswith(('0', '3')):
        return 'sz'
    if code.startswith(('4', '8')):
        return 'bj'
    return 'sh'


def one(code):
    path = os.path.join(OUT, f'{code}.csv.gz')
    if os.path.exists(path) and os.path.getsize(path) > 40:
        return code, -1
    sym = prefix(code) + code
    u = ('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get'
         f'?param={sym},day,{START},{END},999,qfq')
    try:
        d = requests.get(u, headers=UA, timeout=20).json()['data'].get(sym) or {}
    except Exception:
        return code, 0
    rows = d.get('qfqday') or d.get('day') or []
    if not rows:
        return code, 0
    with gzip.open(path, 'wt', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['date', 'close', 'volume'])
        for r in rows:
            try:
                w.writerow([r[0], float(r[2]), float(r[5])])
            except (IndexError, ValueError):
                pass
    return code, len(rows)


def main():
    os.makedirs(OUT, exist_ok=True)
    codes = [l.strip() for l in open(sys.argv[1]) if l.strip()]
    print(f'待抓 {len(codes)} 只', flush=True)
    ok = empty = 0
    t0 = time.time()
    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        for i, (c, n) in enumerate(ex.map(one, codes), 1):
            ok += n > 0
            empty += n == 0
            if i % 200 == 0:
                print(f'  [{i}/{len(codes)}] 有数据{ok} 空{empty} '
                      f'{time.time()-t0:.0f}s', flush=True)
    print(f'完成 有数据{ok} 空{empty} 用时{time.time()-t0:.0f}s')


if __name__ == '__main__':
    main()