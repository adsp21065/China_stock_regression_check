# -*- coding: utf-8 -*-
"""每日榜报（只读，不改 positions.json）。

用法：
    .venv/bin/python scripts/daily_report.py            # 今天
    .venv/bin/python scripts/daily_report.py 2026-12-09 # 指定日

依赖：value_screen.csv 里第一列列名是 name 但装的是 6 位代码；
快照在 data/snapshots/<date>.csv.gz（回填历史，做全历史分位）。
库根目录从本文件位置推（scripts/ 的上一级），可在任意 cwd 跑。
"""
import csv
import gzip
import json
import os
import sys
import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src import quote_source  # noqa: E402

TODAY = (sys.argv[1] if len(sys.argv) > 1 else datetime.date.today().isoformat())
SNAP_DIR = os.path.join(ROOT, 'data', 'snapshots')
SCREEN = os.path.join(ROOT, 'Summary_Data', TODAY, 'value_screen.csv')
POS = os.path.join(ROOT, 'data', 'positions.json')


def load_names():
    """代码->名称。沪表列 证券简称、深表列 A股简称；688 两面都没有，靠腾讯兜底。"""
    import pandas as pd
    m = {}
    for fn, col in (('Shanghai_stock_list.xls', '证券简称'),
                    ('Shenzhen_stock_list.xlsx', 'A股简称')):
        p = os.path.join(ROOT, fn)
        if not os.path.exists(p):
            continue
        try:
            df = pd.read_excel(p)
            for c, n in zip(df['A股代码'], df[col]):
                m[str(int(c)).zfill(6)] = str(n)
        except Exception as e:            # 缺列/缺文件都不该打断报告
            print(f'[WARN] 名称源 {fn}: {type(e).__name__}')
    return m


def fill_names_from_tencent(codes, names):
    """批量补名称，一次请求。解析 body 的第 2 个 ~ 字段。"""
    miss = [c for c in codes if c not in names]
    if not miss:
        return
    try:
        text = quote_source._get('https://qt.gtimg.cn/q=' +
                                 ','.join(quote_source._market_prefix(c) for c in miss))
    except Exception as e:
        print(f'[WARN] 名称兜底失败 {len(miss)} 只: {type(e).__name__}')
        return
    for line in text.split(';'):
        if '="' not in line:
            continue
        f = line.split('="', 1)[1].split('~')
        if len(f) > 2:
            names[f[2].strip().zfill(6)] = f[1]


def load_hist():
    h = {}
    for fn in sorted(os.listdir(SNAP_DIR)):
        if not fn.endswith('.csv.gz'):
            continue
        with gzip.open(os.path.join(SNAP_DIR, fn), 'rt') as f:
            for r in csv.DictReader(f):
                try:
                    v = float(r['pb'])
                except (TypeError, ValueError):
                    continue
                if v > 0:
                    h.setdefault(r['code'], []).append(v)
    return h


def main():
    with open(SCREEN, encoding='utf-8-sig') as f:
        rows = [r for r in csv.DictReader(f) if r.get('pb')]
    print(f'{TODAY} 榜单 {len(rows)} 条（top{len(rows)}）')

    codes = [r['name'] for r in rows]          # 首列列名叫 name，值是代码
    names = load_names()
    fill_names_from_tencent(codes, names)

    px = quote_source.get_prices(codes)
    miss = [c for c in codes if c not in px]
    if miss:
        px.update(quote_source.get_prices(miss, source='sina'))

    hist = load_hist()
    pos = json.load(open(POS))

    print(f'\n{"名次":>3} {"代码":<7}{"名称":<9}{"现价":>7}{"PB":>7}{"分位":>9}{"n":>6}  标记')
    for i, r in enumerate(rows, 1):
        code, spb, roe = r['name'], float(r['pb']), (r.get('roe') or '')
        p = px.get(code)
        hp = hist.get(code, [])
        if p and spb > 0:
            livepb = spb * p / float(r['price'])   # 用实时价重算 PB
        else:
            livepb = spb
        pr = (sum(1 for v in hp if v <= livepb) / len(hp) * 100) if len(hp) >= 10 else None
        flags = []
        if livepb < 0.3:
            flags.append(f'深破净PB{livepb:.2f}')
        if roe and float(roe) < 0:
            flags.append(f'ROE负{roe}')
        if r.get('sector') == 'STAR':
            flags.append('科创无ROE数据')
        print(f'{i:>3} {code:<7}{names.get(code, "?"):<9}'
              f'{(f"{p:.2f}" if p else "停牌"):>7}{livepb:>7.3f}'
              f'{(f"{pr:.1f}%" if pr is not None else "降级"):>9}{len(hp):>6}  '
              f'{" / ".join(flags)}{" [持有]" if code in pos["positions"] else ""}')

    print('\n== 持仓三态 ==')
    for c, pp in pos['positions'].items():
        p = px.get(c) or quote_source.get_prices([c]).get(c)
        bp = pp['buy_price']
        if not p:
            print(f'{c} 无价(停牌?) 买{bp} 不动')
            continue
        pnl = (p - bp) / bp * 100
        inseat = c in [r['name'] for r in rows]
        state = ('硬卖-止损' if pnl <= -8 else '硬卖-止盈' if pnl >= 50
                 else '提示-跌出榜单' if not inseat else '持有')
        print(f'{c} {names.get(c, "?")} 买{bp} 现{p} 浮动{pnl:+.2f}%  {state}')

    pxs = {c: px.get(c) or pp['buy_price'] for c, pp in pos['positions'].items()}
    tot = pos['cash'] + sum(pp['shares'] * pxs[c] for c, pp in pos['positions'].items())
    print(f'现金 {pos["cash"]:.0f}（{pos["cash"] / tot * 100:.1f}%）持仓 '
          f'{len(pos["positions"])} 只 总资产 {tot:.0f}')


if __name__ == '__main__':
    main()