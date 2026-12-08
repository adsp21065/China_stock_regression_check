"""用 akshare(东财) 抓 2022 起全历史日线，含成交额+换手，供回测做流动性与涨停判定。"""
import concurrent.futures as cf
import csv, gzip, os, sys, time
import akshare as ak

OUT = '/tmp/bt_px2'
os.makedirs(OUT, exist_ok=True)
START, END = '20220101', '20261208'


def one(code):
    path = os.path.join(OUT, f'{code}.csv.gz')
    if os.path.exists(path) and os.path.getsize(path) > 60:
        return code, -1
    df = None
    for attempt in range(3):
        try:
            df = ak.stock_zh_a_hist_em(symbol=code, period='daily',
                                       start_date=START, end_date=END, adjust='qfq')
            break
        except Exception:
            df = None
            time.sleep(1.5 * (attempt + 1))
    if df is None or not len(df):
        return code, 0
    with gzip.open(path, 'wt', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['date', 'close', 'amount', 'turnover', 'pctchg'])
        for _, r in df.iterrows():
            try:
                w.writerow([str(r['日期'])[:10], float(r['收盘']),
                            float(r['成交额']), float(r['换手率']), float(r['涨跌幅'])])
            except (TypeError, ValueError, KeyError):
                pass
    return code, len(df)


def main():
    codes = [l.strip() for l in open(sys.argv[1]) if l.strip()]
    print(f'待抓 {len(codes)} 只', flush=True)
    ok = empty = 0
    t0 = time.time()
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        for i, (c, n) in enumerate(ex.map(one, codes), 1):
            ok += n > 0
            empty += n == 0
            if i % 200 == 0:
                print(f'  [{i}/{len(codes)}] 有{ok} 空{empty} {time.time()-t0:.0f}s', flush=True)
    print(f'完成 有{ok} 空{empty} {time.time()-t0:.0f}s')


if __name__ == '__main__':
    main()