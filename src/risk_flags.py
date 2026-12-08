"""买入提示的风险标记：从 F10 原始数据里挑出"便宜但有坑"的信号。

纯粹给提示用——不改变买不买，只在提醒里加一行警告，让人自己判断。
数据源 found_data_*.csv（每股收益 / 净资产收益率 / 每股净资产）。
"""
import csv
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_quality():
    """读 F10 落盘数据 -> {code: (每股收益, ROE)}。文件缺失返回空。"""
    out = {}
    for name in ('found_data_Shanghai_stock_list.csv',
                 'found_data_Shenzhen_stock_list.csv'):
        path = os.path.join(ROOT, name)
        if not os.path.exists(path):
            continue
        try:
            with open(path, encoding='utf-8-sig') as f:
                for row in csv.DictReader(f):
                    code = (row.get('name') or '').strip().zfill(6)
                    try:
                        eps = float(row['每股收益'])
                    except (KeyError, TypeError, ValueError):
                        eps = None
                    try:
                        roe = float(str(row['净资产收益率']).strip().rstrip('%'))
                    except (KeyError, TypeError, ValueError):
                        roe = None
                    if eps is not None or roe is not None:
                        out[code] = (eps, roe)
        except OSError:
            continue
    return out


def risk_flags(code, pb, quality=None):
    """返回该股的风险标记列表（可能为空）。"""
    q = (quality if quality is not None else _load_quality()).get(code)
    flags = []
    if pb is not None and 0 < pb < 0.3:
        flags.append('PB<0.3 深度破净，多为银行地产钢铁常态，未必是错杀')
    if q:
        eps, roe = q
        if eps is not None and eps < 0:
            flags.append(f'每股收益为负({eps})，亏损中')
        if roe is not None and roe < 0:
            flags.append(f'ROE 为负({roe}%)，净资产在缩水')
    return flags