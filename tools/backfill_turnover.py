"""回填换手率历史（供 sentiment_factor 算自身分位）。

数据源：akshare stock_zh_a_hist_sina —— 唯一能回溯多年的日线源，含 turnover 列。
并发必须用**进程池**：akshare 打 requests，线程池跑几百只必段错误退 139。

只存最近 LOOKBACK+20 行，每只一个 gz 文件，压缩后几 KB。

用法：
    python3 tools/backfill_turnover.py            # 全市场
    python3 tools/backfill_turnover.py --limit 50 # 抽样自检
    python3 tools/backfill_turnover.py --codes 600048,000002
"""
import argparse
import csv
import gzip
import json
import multiprocessing as mp
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TURN_DIR = os.path.join(ROOT, 'data', 'turnover')
LOOKBACK = 270          # 多存一点余量，sentiment_factor 自己只取最后 250


def _sina_symbol(code):
    """新浪符号：北交 8/4/920 -> bj，沪 69 -> sh，其余 -> sz。

    北交所代码段是 8xxxxx/4xxxxx，2026 起新增 920xxx；漏掉 bj 前缀会整段失败
    （实测：920001 必须写 bj920001，写 sz920001/sz 均 InvalidParameterError）。
    **顺序要紧**：920 开头必须先判，否则 '9' 会被沪市的 '69' 规则吃掉。
    """
    if code.startswith('920') or code[0] in '84':
        return 'bj' + code
    if code[0] in '69':
        return 'sh' + code
    return 'sz' + code


def _fetch_one(code):
    """返回 (code, [(date, turnover), ...]) 或 (code, None)。子进程内跑。"""
    import akshare as ak
    for attempt in range(3):
        try:
            df = ak.stock_zh_a_hist_sina(symbol=_sina_symbol(code))
        except Exception:
            time.sleep(1.0 + attempt)
            continue
        if df is None or len(df) == 0:
            return code, None
        try:
            # akshare 的 turnover 是小数（0.0624 = 6.24%），统一存成百分数，
            # 与新浪快照的 turnoverratio 口径一致，否则比较永远全 100 分位。
            rows = [(str(d), float(t) * 100.0) for d, t in
                    zip(df['date'].iloc[-LOOKBACK:], df['turnover'].iloc[-LOOKBACK:])]
        except Exception:
            return code, None
        return code, rows
    return code, None


def _write(code, rows):
    os.makedirs(TURN_DIR, exist_ok=True)
    path = os.path.join(TURN_DIR, code + '.csv.gz')
    tmp = path + '.tmp'
    with gzip.open(tmp, 'wt', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['date', 'turnover'])
        for d, t in rows:
            w.writerow([d, f'{t:.4f}'])
    os.replace(tmp, path)


def universe_codes(limit=None):
    """从最新快照取 PB>0 的代码（这些才是选股 universe）。"""
    snap_dir = os.path.join(ROOT, 'data', 'snapshots')
    files = sorted(os.listdir(snap_dir))
    if not files:
        raise SystemExit('没有快照，先跑一次选股')
    codes = []
    with gzip.open(os.path.join(snap_dir, files[-1]), 'rt') as f:
        for r in csv.DictReader(f):
            try:
                if float(r['pb']) > 0:
                    codes.append(r['code'])
            except (TypeError, ValueError):
                pass
    if limit:
        codes = codes[:limit]
    return codes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--limit', type=int, default=None)
    ap.add_argument('--codes', default=None)
    ap.add_argument('--workers', type=int, default=8)
    ap.add_argument('--skip-existing', action='store_true')
    a = ap.parse_args()

    codes = a.codes.split(',') if a.codes else universe_codes(a.limit)
    codes = [c.strip().zfill(6) for c in codes if c.strip()]
    if a.skip_existing:
        codes = [c for c in codes
                 if not os.path.exists(os.path.join(TURN_DIR, c + '.csv.gz'))]
    print(f'待回填 {len(codes)} 只，{a.workers} 进程')

    ok = fail = 0
    t0 = time.time()
    # maxtasksperchild 让子进程定期重启，避免 akshare 长跑泄漏
    with mp.Pool(a.workers, maxtasksperchild=200) as pool:
        for i, (code, rows) in enumerate(pool.imap_unordered(_fetch_one, codes, chunksize=4), 1):
            if rows:
                _write(code, rows)
                ok += 1
            else:
                fail += 1
            if i % 200 == 0:
                print(f'  {i}/{len(codes)} ok={ok} fail={fail} {time.time()-t0:.0f}s')
    print(f'完成: 成功 {ok} 失败 {fail} 用时 {time.time()-t0:.0f}s')


if __name__ == '__main__':
    sys.path.insert(0, ROOT)
    main()