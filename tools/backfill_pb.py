"""批量下载个股历史市净率（百度股市通，经 akshare），转成本地快照格式。

用法:
    python3 tools/backfill_pb.py --start 2022-01-01   # 补 2022 年至今
    python3 tools/backfill_pb.py --start 2022-01-01 --limit 50   # 只补前 50 只（测试）

输出: data/snapshots/<date>.csv.gz，列 code,pb,trade——与 snap_history.save_snapshot
完全一致，decide.pct_rank 直接可用。trade 留空（历史快照没有价格列，分位只用 pb）。

数据现实: 百度接口对单只返回"全部"周期时是**非均匀间隔**（早年月度、近年日度），
落盘时只保留与目标交易日匹配的行——缺失日自然跳过，pct_rank 对稀疏序列本来就容忍。
"""
import argparse
import datetime
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src import sina_snapshot, snap_history


def fetch_pb_history(code):
    """单只股票全部历史 PB -> [(date_str, pb)]。失败返回 []。"""
    import akshare as ak
    try:
        df = ak.stock_zh_valuation_baidu(symbol=code, period='全部', indicator='市净率')
        # date 列是 datetime.date 对象, value 是 numpy.float64 —— 统一转原生类型
        import datetime as _dt
        out = []
        for d, v in zip(df['date'], df['value']):
            ds = d.isoformat() if isinstance(d, _dt.date) else str(d)[:10]
            try:
                out.append((ds, float(v)))
            except (TypeError, ValueError):
                pass
        return out
    except Exception as e:
        print(f'  [FAIL] {code}: {type(e).__name__}: {str(e)[:50]}')
        return []


def backfill(start_day, codes=None, rate_limit=0.8):
    """把每只股票的 PB 历史按日展开，聚合成"某日全市场快照"后逐日落盘。"""
    if codes is None:
        snapshot = sina_snapshot.fetch_all()
        codes = sorted(snapshot.keys())
    print(f'待补 {len(codes)} 只，起始 {start_day}')

    by_date = {}                      # date_str -> {code: pb}
    t0 = time.time()
    for i, code in enumerate(codes, 1):
        hist = fetch_pb_history(code)
        for d, pb in hist:
            if d >= start_day and pb and float(pb) > 0:
                by_date.setdefault(d, {})[code] = float(pb)
        if i % 50 == 0 or i == len(codes):
            print(f'  [{i}/{len(codes)}] 已聚合 {len(by_date)} 个交易日 '
                  f'({time.time()-t0:.0f}s)', flush=True)
        time.sleep(rate_limit)        # 频控礼貌间隔

    n_files = 0
    for d in sorted(by_date):
        try:
            day = datetime.date.fromisoformat(d)
        except ValueError:
            continue
        snap = {code: {'pb': pb, 'trade': ''} for code, pb in by_date[d].items()}
        snap_history.save_snapshot(snap, day)
        n_files += 1
    print(f'落盘 {n_files} 个交易日快照 -> {snap_history.SNAP_DIR}')
    return n_files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--start', default='2022-01-01', help='起始日（含）')
    ap.add_argument('--limit', type=int, default=0, help='只补前 N 只（0=全部）')
    ap.add_argument('--rate', type=float, default=0.8, help='每只间隔秒')
    args = ap.parse_args()

    codes = None
    if args.limit:
        snapshot = sina_snapshot.fetch_all()
        codes = sorted(snapshot.keys())[:args.limit]
    n = backfill(args.start, codes=codes, rate_limit=args.rate)
    print(f'完成: {n} 个交易日')


if __name__ == '__main__':
    main()
