"""新浪历史日线：多进程（akshare 在多线程下会段错误 139）。"""
import csv, gzip, os, sys, time
from concurrent.futures import ProcessPoolExecutor
import akshare as ak

OUT = '/tmp/bt_px3'
os.makedirs(OUT, exist_ok=True)
START = '2021-12-01'


def sym(code):
    return ('sh' if code.startswith(('6', '9')) else 'sz') + code


def one(code):
    path = os.path.join(OUT, f'{code}.csv.gz')
    if os.path.exists(path) and os.path.getsize(path) > 60:
        return code, -1
    try:
        df = ak.stock_zh_a_hist_sina(symbol=sym(code))
    except Exception:
        return code, 0
    if df is None or not len(df):
        return code, 0
    with gzip.open(path, 'wt', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['date', 'close', 'amount', 'turnover'])
        for _, r in df.iterrows():
            d = str(r['date'])[:10]
            if d < START:
                continue
            try:
                w.writerow([d, float(r['close']), float(r['amount']),
                            float(r['turnover'] or 0)])
            except (TypeError, ValueError, KeyError):
                pass
    return code, 1


def main():
    codes = [l.strip() for l in open(sys.argv[1]) if l.strip()]
    print(f'待抓 {len(codes)}', flush=True)
    ok = empty = 0
    t0 = time.time()
    with ProcessPoolExecutor(max_workers=6) as ex:
        for i, (c, n) in enumerate(ex.map(one, codes, chunksize=10), 1):
            ok += n > 0
            empty += n == 0
            if i % 300 == 0:
                print(f'  [{i}/{len(codes)}] 有{ok} 空{empty} {time.time()-t0:.0f}s', flush=True)
    print(f'完成 有{ok} 空{empty} {time.time()-t0:.0f}s')


if __name__ == '__main__':
    main()