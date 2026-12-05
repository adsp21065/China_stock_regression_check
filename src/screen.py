"""选股流程（filter 版）：快照 -> 过滤 -> 中性化 -> 排序。

保留原 combin/build_value_summary 路径不动，这里是独立的可选管线。
用真实 PB（来自新浪快照）而非自己算的 净资产/价格，避免 F10 残行影响。
"""
import configparser
import csv
import os

from src import sina_snapshot as ss
from src import stock_filter as sf

CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.ini')


def _cfg():
    c = configparser.ConfigParser()
    c.read(CONFIG_PATH, encoding='utf-8-sig')
    return c


def build_screen(output_csv, top_n=50):
    cfg = _cfg()
    if cfg.has_section('filter_configure'):
        min_amount = cfg.getfloat('filter_configure', 'MIN_AMOUNT', fallback=5_000_000)
        max_turnover = cfg.getfloat('filter_configure', 'MAX_TURNOVER', fallback=30.0)
        drop_st = cfg.getboolean('filter_configure', 'DROP_ST', fallback=True)
        neutral = cfg.getboolean('filter_configure', 'NEUTRALIZE', fallback=True)
        size_buckets = cfg.getint('filter_configure', 'SIZE_BUCKETS', fallback=5)
    else:
        min_amount, max_turnover, drop_st = 5_000_000, 30.0, True
        neutral, size_buckets = True, 5

    snap = ss.fetch_all()
    rows = list(snap.values())
    total = len(rows)

    # --- 过滤 ---
    if drop_st:
        rows = [r for r in rows if not sf.is_st_or_delisted(r.get('name'))]
    after_st = len(rows)
    rows = [r for r in rows if sf.passes_liquidity(r, min_amount, max_turnover)]
    after_liq = len(rows)

    # 只保留 pb 有效且为正的
    valid = []
    for r in rows:
        try:
            pb = float(r.get('pb') or 0)
        except (TypeError, ValueError):
            pb = 0.0
        if pb > 0:
            r['_bp'] = 1.0 / pb          # BP 因子，越大越便宜
            valid.append(r)
    rows = valid

    print(f'全市场 {total} -> 去 ST/退市 {after_st} -> 流动性过滤 {after_liq} -> PB 有效 {len(rows)}')
    if not rows:
        print('[WARN] 过滤后无样本')
        return 0

    # --- 中性化 ---
    if neutral and len(rows) > 20:
        caps = [float(r.get('mktcap') or 0) for r in rows]
        cuts = sf.quantile_cuts(caps, size_buckets)
        groups = [f'{sf.sector_of(r["code"])}|{sf.size_bucket(r.get("mktcap"), cuts)}'
                  for r in rows]
        scores = sf.neutralize([r['_bp'] for r in rows], groups)
    else:
        scores = [r['_bp'] for r in rows]

    for r, s in zip(rows, scores):
        r['_score'] = s

    rows.sort(key=lambda r: r['_score'], reverse=True)
    top = rows[:top_n]

    with open(output_csv, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['name', 'price', 'pb', 'bp', 'score', 'mktcap_wan',
                    'turnover_pct', 'amount', 'sector'])
        for r in top:
            w.writerow([r['code'], r['trade'], r['pb'],
                        f'{r["_bp"]:.4f}', f'{r["_score"]:.4f}',
                        r.get('mktcap'), r.get('turnoverratio'),
                        r.get('amount'), sf.sector_of(r['code'])])
    print(f'{output_csv}: 输出 top{len(top)}')
    return len(top)