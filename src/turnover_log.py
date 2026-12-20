"""把当日全市场换手率追加进 data/turnover/ 历史（供 sentiment_factor 算自身分位）。

回填（tools/backfill_turnover.py）只需跑一次；此后每晚由本模块追加一行。
幂等：若文件末行日期 >= 当日则跳过，重复跑不会写重。

只追加、不重写整段历史——单文件 250 行上限，超出从头部丢弃。
"""
import csv
import datetime
import gzip
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TURN_DIR = os.path.join(ROOT, 'data', 'turnover')
MAX_ROWS = 260          # 略大于 lookback 250，留余量


def _read(path):
    rows = []
    with gzip.open(path, 'rt', newline='', encoding='utf-8') as f:
        for row in csv.DictReader(f):
            try:
                rows.append((row['date'], float(row['turnover'])))
            except (KeyError, TypeError, ValueError):
                continue
    return rows


def append_day(day, snapshot, log=print):
    """snapshot: {code: {turnoverratio, ...}}。返回 (追加数, 跳过数)。"""
    iso = day.isoformat() if hasattr(day, 'isoformat') else str(day)
    os.makedirs(TURN_DIR, exist_ok=True)
    added = skipped = 0
    for code, r in snapshot.items():
        try:
            t = float(r.get('turnoverratio'))
        except (TypeError, ValueError):
            skipped += 1
            continue
        if t < 0:
            skipped += 1
            continue
        path = os.path.join(TURN_DIR, str(code).zfill(6)[:6] + '.csv.gz')
        rows = _read(path) if os.path.exists(path) else []
        if rows and rows[-1][0] >= iso:
            skipped += 1
            continue
        rows.append((iso, t))
        rows = rows[-MAX_ROWS:]
        tmp = path + '.tmp'
        with gzip.open(tmp, 'wt', newline='', encoding='utf-8') as f:
            w = csv.writer(f)
            w.writerow(['date', 'turnover'])
            for d, v in rows:
                w.writerow([d, f'{v:.4f}'])
        os.replace(tmp, path)
        added += 1
    if log:
        log(f'[turnover] {iso} 追加 {added} 只，跳过 {skipped} 只')
    return added, skipped