# -*- coding: utf-8 -*-
"""全市场情绪读数（只读）。基于最新收盘快照，输出 breadth/涨跌停/ST参与/领涨结构/量能/PB水位。

用法：cd <repo> && .venv/bin/python scripts/market_sentiment.py [--crowd code,code,...]
--crowd 顺带算这些票的换手全市场分位（>P95 打 ⚠拥挤）。

坑已内建：快照键是 code 不是 symbol；index_zh_daily_sina 无 amount 列。
"""
import json
import statistics as st
import sys
from concurrent.futures import ThreadPoolExecutor

import requests

URL = ('https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/'
       'Market_Center.getHQNodeData?page={p}&num=100&sort=symbol&asc=1&node=hs_a')
H = {'User-Agent': ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
                    '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'),
     'Referer': 'https://finance.sina.com.cn'}


def _page(p):
    for _ in range(3):
        try:
            r = requests.get(URL.format(p=p), headers=H, timeout=(8, 20))
            r.raise_for_status()
            return json.loads(r.content.decode('utf-8', 'ignore')) or []
        except Exception:
            pass
    return []


def fetch_all(pages=75):
    rows = []
    with ThreadPoolExecutor(12) as ex:
        for chunk in ex.map(_page, range(1, pages + 1)):
            rows.extend(chunk)
    return rows


def main():
    crowd = []
    if '--crowd' in sys.argv:
        crowd = sys.argv[sys.argv.index('--crowd') + 1].split(',')

    rows = fetch_all()
    ok = [r for r in rows if float(r.get('trade') or 0) > 0]
    print(f'拉到 {len(rows)} 只，有效 {len(ok)} 只，行情时间 {rows[0].get("ticktime") if rows else "-"}')

    chg = [float(r['changepercent']) for r in ok if r.get('changepercent') not in (None, '')]
    up = sum(1 for c in chg if c > 0)
    dn = sum(1 for c in chg if c < 0)
    print(f'[1] breadth 涨{up} 跌{dn} 平{len(chg)-up-dn} | 上涨占比 {up/len(chg)*100:.1f}% | 中位 {st.median(chg):+.2f}%')
    print(f'[2] 涨停(>=9.8) {sum(1 for c in chg if c >= 9.8)} | 跌停(<=-9.8) {sum(1 for c in chg if c <= -9.8)}')

    stk = [r for r in ok if 'ST' in r.get('name', '') or r.get('name', '').endswith('退')]
    if stk:
        sup = sum(1 for r in stk if float(r.get('changepercent') or 0) > 0)
        print(f'[3] ST/退市 {len(stk)} 只，上涨 {sup}（{sup/len(stk)*100:.0f}%，与全市场比：高于=纯投机）')

    top = sorted(((float(r['changepercent']), r['name']) for r in ok), reverse=True)[:12]
    print('[4] 领涨前12:', ', '.join(f'{n}{c:+.1f}' for c, n in top))
    print('    ↑ 全是小盘二十厘米、无权重龙头 = 面宽但不深')

    amt = sum(float(r.get('amount') or 0) for r in ok) / 1e8
    tp = sorted(float(r['turnoverratio']) for r in ok if r.get('turnoverratio'))
    print(f'[5] 成交额 {amt:.0f} 亿 | 换手中位 {st.median(tp):.2f}% P90 {tp[int(len(tp)*.9)]:.2f}% P95 {tp[int(len(tp)*.95)]:.2f}%')
    print('    ↑ 普涨要跟此前大涨日的量比，缩量普涨=弱反弹')

    pbs = sorted(float(r['pb']) for r in ok if float(r.get('pb') or 0) > 0)
    print(f'[7] PB中位 {st.median(pbs):.3f} | IQR {pbs[int(len(pbs)*.75)]-pbs[int(len(pbs)*.25)]:.3f} '
          f'| 破净 {sum(1 for p in pbs if p < 1)/len(pbs)*100:.1f}%')

    if crowd:
        m = {r['code']: r for r in rows}          # 键是 code，不是 symbol
        p95 = tp[int(len(tp) * .95)]
        print('== 指定票换手分位（>P95 拥挤）==')
        for c in crowd:
            r = m.get(c)
            if not r:
                print(c, '未取到')
                continue
            t = float(r.get('turnoverratio') or 0)
            pct = sum(1 for x in tp if x < t) / len(tp) * 100
            flag = '⚠拥挤' if t > p95 else ('甜蜜区' if 50 <= pct <= 80 else '')
            print(f'{c} {r["name"]} 换手{t:.2f}% = {pct:.0f}%分位 {flag} | 昨{float(r["changepercent"]):+.1f}%')


if __name__ == '__main__':
    main()