"""快照历史落盘：每晚把全市场 PB 快照存成一行式 CSV，供决策引擎算分位。

存储格式（紧凑，一年全市场约 5581 只 x 250 天 = 1.4M 行，gzip 后约 15MB）：
    data/snapshots/<date>.csv.gz   每文件一天，列: code,pb,trade
"""
import csv
import gzip
import os

SNAP_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        'data', 'snapshots')


def save_snapshot(snap, day):
    """snap: {code: {pb, trade, ...}}；day: date 对象。返回落盘路径。"""
    os.makedirs(SNAP_DIR, exist_ok=True)
    path = os.path.join(SNAP_DIR, f'{day.isoformat()}.csv.gz')
    with gzip.open(path, 'wt', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(['code', 'pb', 'trade'])
        for code, r in snap.items():
            w.writerow([code, r.get('pb', ''), r.get('trade', '')])
    return path


def load_day(day_iso):
    """读某天快照 -> {code: pb}。文件缺失返回空 dict（调用方自行决定兜底）。"""
    path = os.path.join(SNAP_DIR, f'{day_iso}.csv.gz')
    if not os.path.exists(path):
        return {}
    out = {}
    with gzip.open(path, 'rt', newline='', encoding='utf-8') as f:
        for row in csv.DictReader(f):
            try:
                out[row['code']] = float(row['pb'])
            except (TypeError, ValueError):
                pass
    return out


def pb_history(code, days, floor='2000-01-01'):
    """取某只股票过去 N 个落盘日的 PB 序列（旧->新），缺数据的天自动跳过。"""
    import datetime
    out = []
    d = datetime.date.today()
    floor_d = datetime.date.fromisoformat(floor)
    while len(out) < days and d >= floor_d:
        pb = load_day(d.isoformat()).get(code)
        if pb is not None and pb > 0:
            out.append(pb)
        d -= datetime.timedelta(days=1)
    out.reverse()
    return out
