# -*- coding: utf-8 -*-
"""市场水位探针：全市场 PB 中位 + 该中位在自身 250 日的分位 + 指数位置。只读、不碰 data/positions.json。

用途：每日榜报前先跑一次，给「今天算不算门开」一个可报数。分档与阈值见 references/regime-gate.md：
自身分位 <10% 是唯一正期望档（60日 +6.62%/胜率55%），25-50% 中段 -3.65% 是最差位置。

跑法（必须 .venv，且 cwd 在仓库根）：
    .venv/bin/python <skill>/scripts/regime_probe.py

坑位：
  - 全市场快照函数是 `src.sina_snapshot.fetch_all`，**不是** `src.quote_source`（后者只有 get_prices/
    fill_missing_with_last_close，`quote_source.fetch_all` 直接 AttributeError）。
  - 指数走 akshare `index_zh_daily_sina`，且 akshare 装在**系统 python3**，不在 .venv —— 指数段
    单独用 `python3` 跑，或整体在系统 python3 下跑（快照段不需要 .venv 依赖）。
  - 分位样本取最近 250 个快照文件、要求该日有效 PB 数 >100（回填早期只有几百只，薄样本会污染中位）。
"""
import csv
import glob
import gzip
import os
import statistics as st
import sys

ROOT = os.path.expanduser('~/China_stock_regression_check')
sys.path.insert(0, ROOT)


def market_median_series(days=250, min_n=100):
    """最近 days 个快照的全市场 PB 中位（时间序列，用于算自身分位）。"""
    files = sorted(glob.glob(os.path.join(ROOT, 'data', 'snapshots', '*.csv.gz')))[-days:]
    out = []
    for f in files:
        with gzip.open(f, 'rt') as fh:
            v = sorted(float(r['pb']) for r in csv.DictReader(fh) if r.get('pb') and float(r['pb']) > 0)
        if len(v) > min_n:
            out.append((os.path.basename(f)[:10], st.median(v)))
    return out


def main():
    from src import sina_snapshot            # fetch_all 在这里
    snap = sina_snapshot.fetch_all()
    pbs = sorted(q['pb'] for q in snap.values() if q.get('pb') and q['pb'] > 0)
    n = len(pbs)
    cur = st.median(pbs)
    print(f'universe {n} PB中位 {cur:.3f} '
          f'P10 {pbs[int(n * .1)]:.3f} P90 {pbs[int(n * .9)]:.3f} '
          f'<1占比 {sum(1 for p in pbs if p < 1) / n * 100:.1f}%')

    hist = market_median_series()
    if len(hist) < 10:
        print(f'[降级] 分位样本仅 {len(hist)} 天，不足 10，按纯榜内判断')
        return
    below = sum(1 for _, m in hist if m < cur)
    q = below / len(hist) * 100
    print(f'250日样本 {len(hist)} 更便宜的天数 {below} → 自身分位 {q:.1f}%', end=' ')
    if q < 10:
        print('[门开：最深档]')
    elif q < 25:
        print('[浅砸，中间档]')
    elif q < 50:
        print('[25-50% 最差档，别在中段进]')
    else:
        print('[门关]')
    print('最新5日', hist[-5:], '区间', round(min(m for _, m in hist), 3), '~', round(max(m for _, m in hist), 3))

    # 指数位置（需要系统 python3 的 akshare）
    try:
        import akshare as ak
        for name, code in (('上证', 'sh000001'), ('沪深300', 'sh000300'), ('中证500', 'sh000905')):
            df = ak.index_zh_daily_sina(symbol=code)
            c = df['close'].astype(float)
            last, hi = c.iloc[-1], c.max()
            print(f'{name} {last:.2f} 距历史高 {(last / hi - 1) * 100:.1f}% '
                  f'近20日 {(last / c.iloc[-21] - 1) * 100:+.1f}% {df["date"].iloc[-1]}')
    except ImportError:
        print('[SKIP] 指数段：akshare 不在当前解释器（用系统 python3 跑）')


if __name__ == '__main__':
    main()