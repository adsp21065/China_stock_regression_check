"""选股流程（filter 版）：快照 -> 过滤 -> 中性化 -> 排序。

保留原 combin/build_value_summary 路径不动，这里是独立的可选管线。
用真实 PB（来自新浪快照）而非自己算的 净资产/价格，避免 F10 残行影响。
"""
import configparser
import csv
import os

from src import sina_snapshot as ss
from src import stock_filter as sf
from src import profit_factor as pf
from src import sentiment_factor as sf2

CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.ini')


def _cfg():
    c = configparser.ConfigParser()
    c.read(CONFIG_PATH, encoding='utf-8-sig')
    return c


def build_screen_with_snapshot(output_csv, top_n=50):
    """build_screen 的超集：一次性拉数据，既落盘选股榜也返回过滤后快照。

    返回给历史落盘的是精简版 {code: {pb, trade, turnoverratio}}；
    内部传给 build_screen 的是完整行（要 name/mktcap/amount 做过滤和中性化）。
    """
    full = _fetch_filtered()
    build_screen(output_csv, top_n, snap=full)
    return {code: {'pb': r.get('pb'), 'trade': r.get('trade'),
                   'turnoverratio': r.get('turnoverratio')}
            for code, r in full.items()}


def _fetch_filtered():
    """拉全市场快照 + 应用 ST/流动性过滤，返回完整行 {code: row}。"""
    cfg = _cfg()
    if cfg.has_section('filter_configure'):
        min_amount = cfg.getfloat('filter_configure', 'MIN_AMOUNT', fallback=5_000_000)
        max_turnover = cfg.getfloat('filter_configure', 'MAX_TURNOVER', fallback=30.0)
        drop_st = cfg.getboolean('filter_configure', 'DROP_ST', fallback=True)
    else:
        min_amount, max_turnover, drop_st = 5_000_000, 30.0, True

    snap = ss.fetch_all()
    rows = list(snap.values())
    if drop_st:
        rows = [r for r in rows if not sf.is_st_or_delisted(r.get('name'))]
    rows = [r for r in rows if sf.passes_liquidity(r, min_amount, max_turnover)]
    return {r['code']: r for r in rows}


def build_screen(output_csv, top_n=50, snap=None, cfg=None):
    cfg = cfg or _cfg()
    if cfg.has_section('filter_configure'):
        min_amount = cfg.getfloat('filter_configure', 'MIN_AMOUNT', fallback=5_000_000)
        max_turnover = cfg.getfloat('filter_configure', 'MAX_TURNOVER', fallback=30.0)
        drop_st = cfg.getboolean('filter_configure', 'DROP_ST', fallback=True)
        neutral = cfg.getboolean('filter_configure', 'NEUTRALIZE', fallback=True)
        size_buckets = cfg.getint('filter_configure', 'SIZE_BUCKETS', fallback=5)
        profit_on = cfg.getboolean('filter_configure', 'PROFIT_FACTOR', fallback=False)
        roe_weight = cfg.getfloat('filter_configure', 'ROE_WEIGHT', fallback=0.35)
        min_roe = cfg.getfloat('filter_configure', 'MIN_ROE', fallback=-999.0)
        clip_pct = cfg.getfloat('filter_configure', 'CLIP_PCT', fallback=1.0)
        clip_roe = cfg.getfloat('filter_configure', 'CLIP_ROE_PCT', fallback=5.0)
        sent_k = cfg.getfloat('filter_configure', 'SENTIMENT_PENALTY', fallback=0.0)
        sent_start = cfg.getfloat('filter_configure', 'SENTIMENT_START_PCT', fallback=80.0)
        clip_bp = clip_pct
    else:
        min_amount, max_turnover, drop_st = 5_000_000, 30.0, True
        neutral, size_buckets = True, 5
        profit_on, roe_weight, min_roe = False, 0.35, -999.0
        clip_pct = 1.0
        clip_roe = 5.0
        clip_bp = clip_pct
        sent_k, sent_start = 0.0, 80.0

    snap = snap or ss.fetch_all()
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

    # --- 盈利能力因子（方案 B，PROFIT_FACTOR=1 才启用；关闭时走原纯 BP 路径）---
    roe_map = {}
    dead_sectors = set()
    miss_per_sector = {}
    if profit_on and rows:
        roe_map = pf.load_roe()
        # 先按板块统计覆盖率：整板无 ROE 的（实测 688 科创板，搜狐无财务页）不算
        # 它盈利差，给保守替身且豁免硬门槛，否则整板被两种方式误伤。
        miss_per_sector, dead_sectors = pf.missing_z_by_sector(rows, roe_map)
        before = len(rows)
        # MIN_ROE 是硬门槛（默认 -999 不过滤）；整板无数据的板块豁免
        rows = [r for r in rows
                if sf.sector_of(r['code']) in dead_sectors
                or roe_map.get(r['code'], -1.0) >= min_roe]
        if min_roe > -999.0:
            print(f'ROE 硬门槛 {min_roe}%: {before} -> {len(rows)}'
                  f'（豁免整板缺失板块 {sorted(dead_sectors)}）')
        missing = sum(1 for r in rows if r['code'] not in roe_map)
        print(f'ROE 覆盖 {len(rows) - missing}/{len(rows)}，缺失 {missing} 只按分板块替身处理')

    if not rows:
        print('[WARN] 过滤后无样本')
        return 0

    # --- 中性化 ---
    if neutral and len(rows) > 20:
        caps = [float(r.get('mktcap') or 0) for r in rows]
        cuts = sf.quantile_cuts(caps, size_buckets)
        groups = [f'{sf.sector_of(r["code"])}|{sf.size_bucket(r.get("mktcap"), cuts)}'
                  for r in rows]
        for r, g in zip(rows, groups):
            r['_sector'] = g.split('|')[0]
        scores = sf.neutralize(pf.winsorize([r['_bp'] for r in rows], clip_bp), groups)
        if profit_on:
            # ROE 在同一组内中性化后再与 BP 加权，缺失样本按分板块替身处理
            roe_raw = [roe_map.get(r['code']) for r in rows]
            have = [v for v in roe_raw if v is not None]
            if len(have) > 20:
                idx = [i for i, v in enumerate(roe_raw) if v is not None]
                z = sf.neutralize(pf.winsorize([roe_raw[i] for i in idx], clip_roe),
                                  [groups[i] for i in idx])
                roe_z = [None] * len(rows)
                for i, zz in zip(idx, z):
                    roe_z[i] = zz
                miss_z = [miss_per_sector.get(r['_sector'], pf.MISSING_Z) for r in rows]
                scores = pf.combine(scores, roe_z, roe_weight, miss_z)
                print(f'复合因子: BP*(1-{roe_weight}) + ROE_z*{roe_weight}，'
                      f'ROE 可用 {len(have)} 只')
            else:
                print(f'[WARN] ROE 可用样本仅 {len(have)} 只(<20)，退回纯 BP')
    else:
        scores = [r['_bp'] for r in rows]

    for r, s in zip(rows, scores):
        r['_score'] = s

    # --- 换手拥挤度惩罚（SENTIMENT_PENALTY>0 才启用；=0 时排序与旧逻辑逐字节相同）---
    if sent_k > 0:
        sf2.apply_penalties(rows, sent_k, sent_start, log=print)

    rows.sort(key=lambda r: r['_score'], reverse=True)
    top = rows[:top_n]

    with open(output_csv, 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['name', 'price', 'pb', 'bp', 'score', 'mktcap_wan',
                    'turnover_pct', 'amount', 'sector', 'roe'])
        for r in top:
            w.writerow([r['code'], r['trade'], r['pb'],
                        f'{r["_bp"]:.4f}', f'{r["_score"]:.4f}',
                        r.get('mktcap'), r.get('turnoverratio'),
                        r.get('amount'), sf.sector_of(r['code']),
                        '' if roe_map.get(r['code']) is None
                        else f'{roe_map[r["code"]]:.2f}'])
    print(f'{output_csv}: 输出 top{len(top)}')
    # ROE 相关的提示（只提示不改分）
    if profit_on:
        for r in top:
            for flag in pf.roe_flags(roe_map.get(r['code'])):
                print(f'  [HINT] {r["code"]} {flag}')
    return len(top)