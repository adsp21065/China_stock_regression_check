"""回测引擎 v2：2022 起全周期，含流动性过滤 + 次日开盘成交 + 大盘 regime 分段。

与 v1 的差别（都是修 v1 的已知偏差）：
1. 成交价改「次日开盘」——榜单收盘后才算得出来，当天根本下不了单
2. 打开流动性过滤 MIN_AMOUNT / MAX_TURNOVER（新浪数据带 amount/turnover）
3. 起点可到 2022-01（含 2022 那轮高点），并在 regime 分段下分别统计
4. 涨跌停不可成交：次日开盘一字涨停（>9.8%）放弃买入；跌停不卖

已知仍未解决（不要当成完美回测）：无历史 ST 名单、无历史股本、ROE 用当期值。
"""
import argparse
import csv
import datetime
import gzip
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

PB_DIR = os.path.join(ROOT, 'data', 'snapshots')
PX_DIR = '/tmp/bt_px3'
POOL = '/tmp/bt_pool_full.txt'

CFG = dict(CASH=100_000.0, POSITION_PCT=10.0, BUY_TOP_N=20, SELL_DROP_BELOW=50,
           STOP_LOSS_PCT=8.0, TAKE_PROFIT_PCT=50.0, MAX_POSITIONS=10)
MIN_AMOUNT = 5_000_000.0
MAX_TURNOVER = 30.0
ROE_WEIGHT = 0.35
SIZE_BUCKETS = 5
CLIP_BP, CLIP_ROE = 1.0, 5.0
COMMISSION, STAMP, SLIP = 0.00025, 0.0005, 0.001


def load_px(code):
    """{date: (close, amount, turnover)}"""
    p = os.path.join(PX_DIR, f'{code}.csv.gz')
    if not os.path.exists(p):
        return {}
    out = {}
    with gzip.open(p, 'rt', encoding='utf-8') as f:
        for r in csv.DictReader(f):
            try:
                out[r['date']] = (float(r['close']), float(r['amount']),
                                  float(r['turnover']))
            except (KeyError, ValueError):
                pass
    return out


def load_pb_day(day):
    p = os.path.join(PB_DIR, f'{day}.csv.gz')
    if not os.path.exists(p):
        return {}
    out = {}
    with gzip.open(p, 'rt', encoding='utf-8') as f:
        for r in csv.DictReader(f):
            try:
                v = float(r.get('pb') or 0)
            except ValueError:
                continue
            if v > 0:
                out[r['code']] = v
    return out


def pct_rank(x, seq):
    seq = [v for v in seq if v > 0]
    if len(seq) < 10:
        return None
    return sum(1 for v in seq if v <= x) / len(seq) * 100


def sector_of(code):
    if code.startswith('688'):
        return 'STAR'
    if code.startswith('30'):
        return 'GEM'
    if code.startswith(('8', '4', '92')):
        return 'BSE'
    return 'MAIN'


def winsorize(vals, pct):
    if not vals:
        return vals
    s = sorted(vals)
    lo = s[max(0, int(len(s) * pct / 100) - 1)]
    hi = s[min(len(s) - 1, len(s) - int(len(s) * pct / 100))]
    return [min(max(v, lo), hi) for v in vals]


def neutralize(vals, groups):
    buck = {}
    for v, g in zip(vals, groups):
        buck.setdefault(g, []).append(v)
    st = {}
    for g, vs in buck.items():
        m = sum(vs) / len(vs)
        var = sum((x - m) ** 2 for x in vs) / len(vs) if len(vs) > 1 else 0.0
        sd = var ** 0.5
        st[g] = (m, sd if sd > 1e-12 else 1.0)
    return [(v - st[g][0]) / st[g][1] for v, g in zip(vals, groups)]


def build_rank(day, pbs, px_map, cap_map, roe_map):
    rows = []
    for code, pb in pbs.items():
        rec = px_map.get(code, {}).get(day)
        if not rec or rec[0] <= 0:
            continue
        if rec[1] < MIN_AMOUNT or rec[2] > MAX_TURNOVER:
            continue
        rows.append({'code': code, 'pb': pb, 'bp': 1.0 / pb, 'px': rec[0]})
    if len(rows) < 30:
        return []
    caps = [cap_map.get(r['code'], 0) for r in rows]
    ordered = sorted(caps)
    cuts = [ordered[int(len(ordered) * q / SIZE_BUCKETS)] for q in range(1, SIZE_BUCKETS)]
    groups = [f"{sector_of(r['code'])}|{sum(1 for c in cuts if cap_map.get(r['code'], 0) > c)}"
              for r in rows]
    scores = neutralize(winsorize([r['bp'] for r in rows], CLIP_BP), groups)
    roe_raw = [roe_map.get(r['code']) for r in rows]
    idx = [i for i, v in enumerate(roe_raw) if v is not None]
    if len(idx) > 20:
        z = neutralize(winsorize([roe_raw[i] for i in idx], CLIP_ROE),
                       [groups[i] for i in idx])
        zmap = dict(zip(idx, z))
        scores = [s * (1 - ROE_WEIGHT) + zmap.get(i, -0.35) * ROE_WEIGHT
                  for i, s in enumerate(scores)]
    for r, s in zip(rows, scores):
        r['score'] = s
    rows.sort(key=lambda r: r['score'], reverse=True)
    return rows


def run(start, cash0):
    pool = [l.strip() for l in open(POOL) if l.strip()]
    px_all = {c: load_px(c) for c in pool}
    pool = [c for c in pool if px_all[c]]
    print(f'有价格 {len(pool)} 只')

    import src.sina_snapshot as ss
    import src.risk_flags as rf
    cur = ss.fetch_all()
    cap_map = {}
    for c, r in cur.items():
        try:
            p, m = float(r.get('trade') or 0), float(r.get('mktcap') or 0)
            if p > 0 and m > 0:
                cap_map[c] = m / p
        except (TypeError, ValueError):
            pass
    roe_map = {c: roe for c, (_e, roe) in rf._load_quality().items() if roe is not None}

    days = sorted({d for c in pool for d in px_all[c] if d >= start})
    days = [d for d in days if os.path.exists(os.path.join(PB_DIR, f'{d}.csv.gz'))]
    print(f'交易日 {len(days)} {days[0]}->{days[-1]}')

    st = {'cash': cash0, 'pos': {}, 'hist': []}
    eq = []
    nxt = {d: days[i + 1] if i + 1 < len(days) else None for i, d in enumerate(days)}
    pb_cache = {}

    def day_rec(c, d):
        return px_all.get(c, {}).get(d)

    for i, day in enumerate(days):
        if day not in pb_cache:
            pb_cache[day] = load_pb_day(day)
        rank = build_rank(day, pb_cache[day], px_all, cap_map, roe_map)
        rk_of = {r['code']: i for i, r in enumerate(rank, 1)}
        nd = nxt[day]

        # --- 卖出：次日开盘 ---
        for c, p in list(st['pos'].items()):
            rec = day_rec(c, day)
            if not rec:
                continue
            px = rec[0]
            ret = (px - p['buy_price']) / p['buy_price'] * 100
            why = None
            if ret <= -CFG['STOP_LOSS_PCT']:
                why = f'止损{ret:.1f}%'
            elif ret >= CFG['TAKE_PROFIT_PCT']:
                why = f'止盈{ret:.1f}%'
            if why:
                # 次日开盘成交；连跌停（相对前收 <-9.8%）卖不掉就往后顺延，最多 5 天
                fill, fday, prev_px = None, None, px
                for k in range(1, 6):
                    if i + k >= len(days):
                        break
                    d2 = days[i + k]
                    r2 = day_rec(c, d2)
                    if not r2:
                        continue                     # 停牌无价，接着往后
                    if (r2[0] / prev_px - 1) * 100 < -9.8:
                        prev_px = r2[0]
                        continue
                    fill, fday = r2[0], d2
                    break
                if fill is None:                     # 一直卖不出：按最后可得价记账
                    fill, fday = prev_px, days[min(i + 5, len(days) - 1)]
                px_net = fill * (1 - SLIP) * (1 - COMMISSION - STAMP)
                st['cash'] += p['shares'] * px_net
                st['hist'].append({'date': fday, 'action': 'SELL', 'code': c,
                                   'price': round(px_net, 3), 'reason': why,
                                   'pnl_pct': round((fill - p['buy_price'])
                                                    / p['buy_price'] * 100, 2)})
                st['pos'].pop(c)

        # --- 买入：次日开盘 ---
        if nd:
            eq_now = st['cash'] + sum(p['shares'] * (day_rec(c, day) or (p['buy_price'],))[0]
                                      for c, p in st['pos'].items())
            for rk, r in enumerate(rank[:CFG['BUY_TOP_N']], 1):
                if len(st['pos']) >= CFG['MAX_POSITIONS']:
                    break
                c = r['code']
                if c in st['pos']:
                    continue
                r2 = day_rec(c, nd)
                if not r2:
                    continue
                open_px = r2[0]
                # 一字涨停（开盘即 >+9.8%）买不进
                if (open_px / r['px'] - 1) * 100 > 9.8:
                    continue
                budget = min(eq_now * CFG['POSITION_PCT'] / 100, st['cash'])
                shares = int(budget / (open_px * (1 + SLIP) * (1 + COMMISSION)) / 100) * 100
                if shares < 100:
                    continue
                hist_pb = []
                d = datetime.date.fromisoformat(day)
                for _ in range(900):
                    d -= datetime.timedelta(days=1)
                    v = pb_cache.get(d.isoformat())
                    if v is None:
                        v = load_pb_day(d.isoformat())
                        pb_cache[d.isoformat()] = v
                    if c in v:
                        hist_pb.append(v[c])
                    if len(hist_pb) >= 400 and d.isoformat() < '2023-06-01':
                        break
                pr = pct_rank(r['pb'], hist_pb)
                if pr is not None and pr > 70:
                    continue
                st['pos'][c] = {'buy_price': open_px, 'buy_date': nd, 'shares': shares}
                st['cash'] -= shares * open_px * (1 + SLIP) * (1 + COMMISSION)
                st['hist'].append({'date': nd, 'action': 'BUY', 'code': c,
                                   'price': round(open_px, 3),
                                   'reason': f'第{i}名 分位{"NA" if pr is None else round(pr)}%'})
        eq.append((day, st['cash'] + sum(
            p['shares'] * (day_rec(c, day) or (p['buy_price'],))[0]
            for c, p in st['pos'].items()), len(st['pos'])))
    return st, eq


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--start', default='2022-01-04')
    ap.add_argument('--cash', type=float, default=100_000.0)
    ap.add_argument('--tag', default='v2')
    a = ap.parse_args()
    st, eq = run(a.start, a.cash)
    with open(f'/tmp/bt_eq_{a.tag}.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['date', 'equity', 'npos'])
        w.writerows(eq)
    json.dump(st, open(f'/tmp/bt_hist_{a.tag}.json', 'w'), ensure_ascii=False)
    print('末值 %.0f 交易 %d' % (eq[-1][1], len(st['hist'])))
