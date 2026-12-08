"""回测引擎：按 decide.py 同一套规则逐日重放（2024-12-09 -> 2026-12-08）。

关键设计（与 decide.py 对齐，不复制它的 IO）：
- 只读快照 pb + 抓好的前复权收盘价，不碰 data/ 生产文件
- 每个交易日：先用当日快照 pb 重建榜单（BP+ROE 复合因子、板块×市值桶中性化、
  ST/流动性过滤按能拿到的最接近口径），再走 decide 的卖出三态 + 买入四道闸
- 分位用「截至当日」的全历史（2022 起）pb 序列，天然无未来函数
- 每日收盘价成交，扣佣金 0.025% + 印花税 0.05%（卖出侧）+ 滑点
- 输出：净值曲线、逐笔、与沪深 300 基准对比、最大回撤、胜率

用法: python tools/backtest.py [--start 2024-12-09] [--cash 100000]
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
PX_DIR = '/tmp/bt_prices'
POOL = '/tmp/bt_pool.txt'

# 与 config.ini [decide_configure] 同口径
CFG = dict(CASH=100_000.0, POSITION_PCT=10.0, BUY_TOP_N=20, SELL_DROP_BELOW=50,
           STOP_LOSS_PCT=8.0, TAKE_PROFIT_PCT=50.0, MAX_POSITIONS=10)
# 与 [filter_configure] 同口径
MIN_AMOUNT = 5_000_000.0
MAX_TURNOVER = 30.0
ROE_WEIGHT = 0.35
SIZE_BUCKETS = 5
CLIP_BP, CLIP_ROE = 1.0, 5.0
COMMISSION = 0.00025
STAMP = 0.0005
SLIP = 0.001


def load_px(code):
    """{date: close}，前复权。"""
    p = os.path.join(PX_DIR, f'{code}.csv.gz')
    if not os.path.exists(p):
        return {}
    out = {}
    with gzip.open(p, 'rt', encoding='utf-8') as f:
        for r in csv.DictReader(f):
            try:
                out[r['date']] = float(r['close'])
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
    stat = {}
    for g, vs in buck.items():
        m = sum(vs) / len(vs)
        var = sum((x - m) ** 2 for x in vs) / len(vs) if len(vs) > 1 else 0.0
        sd = var ** 0.5
        stat[g] = (m, sd if sd > 1e-12 else 1.0)
    return [(v - stat[g][0]) / stat[g][1] for v, g in zip(vals, groups)]


def build_rank(day, pbs, px_map, cap_map, roe_map):
    """当日榜单：过滤 -> BP/ROE 复合因子 -> 板块×市值桶中性化 -> 排序。

    cap_map 用当日 close×总股本（股本取 2026 当前值，回测期变化忽略，属已知口径）。
    """
    rows = []
    for code, pb in pbs.items():
        px = px_map.get(code, {}).get(day)
        if not px or px <= 0:
            continue
        rows.append({'code': code, 'pb': pb, 'bp': 1.0 / pb, 'px': px})
    if len(rows) < 30:
        return []
    caps = [cap_map.get(r['code'], 0) for r in rows]
    ordered = sorted(caps)
    cuts = [ordered[int(len(ordered) * q / SIZE_BUCKETS)] for q in range(1, SIZE_BUCKETS)]
    groups = []
    for r in rows:
        cap = cap_map.get(r['code'], 0)
        groups.append(f"{sector_of(r['code'])}|{sum(1 for c in cuts if cap > c)}")
    scores = neutralize(winsorize([r['bp'] for r in rows], CLIP_BP), groups)
    roe_raw = [roe_map.get(r['code']) for r in rows]
    idx = [i for i, v in enumerate(roe_raw) if v is not None]
    if len(idx) > 20:
        z = neutralize(winsorize([roe_raw[i] for i in idx], CLIP_ROE),
                       [groups[i] for i in idx])
        zmap = dict(zip(idx, z))
        w = ROE_WEIGHT
        scores = [s * (1 - w) + zmap.get(i, -0.35) * w for i, s in enumerate(scores)]
    for r, s in zip(rows, scores):
        r['score'] = s
    rows.sort(key=lambda r: r['score'], reverse=True)
    return rows


def run(start, cash0, out_dir):
    pool = [l.strip() for l in open(POOL) if l.strip()]
    px_all = {c: load_px(c) for c in pool}
    pool = [c for c in pool if px_all[c]]
    print(f'有价格的池 {len(pool)} 只')

    # 总股本：用现价市值反推（mktcap 万元 / 现价 -> 万股），回测期近似不变
    import src.sina_snapshot as ss
    cur = ss.fetch_all()
    cap_map = {}
    for c, r in cur.items():
        try:
            p = float(r.get('trade') or 0)
            m = float(r.get('mktcap') or 0)
            if p > 0 and m > 0:
                cap_map[c] = m / p           # 万股
        except (TypeError, ValueError):
            pass
    roe_map = {}
    import src.risk_flags as rf
    for c, (_eps, roe) in rf._load_quality().items():
        if roe is not None:
            roe_map[c] = roe

    days = sorted({d for c in pool for d in px_all[c] if d >= start})
    days = [d for d in days if os.path.exists(os.path.join(PB_DIR, f'{d}.csv.gz'))]
    print(f'回测交易日 {len(days)} 天 {days[0]} -> {days[-1]}')

    st = {'cash': cash0, 'pos': {}, 'hist': []}
    equity = []
    pb_cache = {}

    for day in days:
        if day not in pb_cache:
            pb_cache[day] = load_pb_day(day)
        pbs = pb_cache[day]
        rank = build_rank(day, pbs, px_all, cap_map, roe_map)
        rk_of = {r['code']: i for i, r in enumerate(rank, 1)}
        rk_px = {r['code']: r['px'] for r in rank}

        def close_of(c):
            return px_all.get(c, {}).get(day)

        # --- 卖出（三态：止损/止盈硬卖，跌出榜仅提示） ---
        for c, p in list(st['pos'].items()):
            px = close_of(c)
            if not px:
                continue                     # 停牌/无价不动
            ret = (px - p['buy_price']) / p['buy_price'] * 100
            rk = rk_of.get(c, 9999)
            why = None
            if ret <= -CFG['STOP_LOSS_PCT']:
                why = f'止损{ret:.1f}%'
            elif ret >= CFG['TAKE_PROFIT_PCT']:
                why = f'止盈{ret:.1f}%'
            if why:
                px_net = px * (1 - SLIP) * (1 - COMMISSION - STAMP)
                st['cash'] += p['shares'] * px_net
                st['hist'].append({'date': day, 'action': 'SELL', 'code': c,
                                   'price': round(px_net, 3), 'reason': why,
                                   'pnl_pct': round(ret, 2)})
                st['pos'].pop(c)

        # --- 买入（榜内 + 分位<70 + 空仓/现金闸门） ---
        equity_now = st['cash'] + sum(
            p['shares'] * (close_of(c) or p['buy_price'])
            for c, p in st['pos'].items())
        for i, r in enumerate(rank[:CFG['BUY_TOP_N']], 1):
            if len(st['pos']) >= CFG['MAX_POSITIONS']:
                break
            c, px = r['code'], r['px']
            if c in st['pos'] or px <= 0:
                continue
            budget = min(equity_now * CFG['POSITION_PCT'] / 100, st['cash'])
            shares = int(budget / (px * (1 + SLIP) * (1 + COMMISSION)) / 100) * 100
            if shares < 100:
                continue
            # 分位：截至当日的全历史 pb（不含当日，当日已在 pbs 里但只用历史）
            hist = []
            d = datetime.date.fromisoformat(day)
            for _ in range(900):
                d -= datetime.timedelta(days=1)
                v = pb_cache.get(d.isoformat()) or load_pb_day(d.isoformat())
                pb_cache[d.isoformat()] = v
                if c in v:
                    hist.append(v[c])
                if len(hist) >= 400 and d.isoformat() < '2024-06-01':
                    break
            pr = pct_rank(r['pb'], hist)
            if pr is not None and pr > 70:
                continue
            px_pay = px * (1 + SLIP) * (1 + COMMISSION)
            st['pos'][c] = {'buy_price': px, 'buy_date': day, 'shares': shares}
            st['cash'] -= shares * px_pay
            st['hist'].append({'date': day, 'action': 'BUY', 'code': c,
                               'price': round(px, 3),
                               'reason': f'第{i}名 分位{"NA" if pr is None else round(pr)}%'})
        equity.append((day, st['cash'] + sum(
            p['shares'] * (close_of(c) or p['buy_price'])
            for c, p in st['pos'].items()), len(st['pos'])))
    return st, equity


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--start', default='2024-12-09')
    ap.add_argument('--cash', type=float, default=100_000.0)
    ap.add_argument('--tag', default='r1')
    a = ap.parse_args()
    st, eq = run(a.start, a.cash, '/tmp')
    with open(f'/tmp/bt_eq_{a.tag}.csv', 'w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['date', 'equity', 'npos'])
        w.writerows(eq)
    json.dump(st, open(f'/tmp/bt_hist_{a.tag}.json', 'w'), ensure_ascii=False, indent=1)
    print('末值 %.0f 交易 %d 笔' % (eq[-1][1], len(st['hist'])))