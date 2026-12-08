"""盈利能力因子：把 ROE 接进榜单，做成 BP 的复合项（方案 B）。

为什么需要：单看 1/PB 会让榜单被"越亏越便宜"的票霸占。12-07 沪市 top20 里
EPS 为负的有 9 只，且全挤在 PB 最低的榜首段（第 1 名 605081 score 14.55 是亏的）。
PB 低只说明净资产的账面价格，不说这块净资产能不能生钱。

做法：BP 与 ROE 各自在「板块 × 市值桶」内做 Z-score 中性化后加权相加：
    score = (1-w) * z(BP) + w * z(ROE)
两边同权重的线性组合，w=0 时退化回纯 BP（旧口径），可用配置回退。

ROE 口径：F10 是半年报，年化 ×2 后再用，避免把 3% 的半年 ROE 当成年化 3% 看。
亏损股 ROE 为负，z 值自然靠后；是否硬性剔除由 MIN_ROE 单独控制（默认不剔，
因为破净+亏损也可能是反转标的，交给权重去惩罚更符合"提示"定位）。

数据源：found_data_*.csv（沪市旧行的列错位已由 tools/repair_found_cols.py 修好）。
"""
import csv
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 半年报 -> 年化
ANNUALIZE = 2.0

# ROE 缺失时的因子替身（组内 Z 尺度，-0.5 = 偏下半个标准差）。
# 不取 0（中位）：缺失集中在 688/920 次新与概念股，取中位反而让它们比有真实
# 财务的便宜票更占优。
MISSING_Z = -0.5

# 整板无 ROE 数据（搜狐无科创板财务页）的板块，缺失替身取 -0.25：比普通缺失的
# -0.5 宽容半个档（不算它盈利差），但也不给 0——给 0 等于整板免检，实测 top20
# 会挤进 6 只 688，把主板的便宜票全挤掉。
DEAD_SECTOR_Z = -0.25


def _to_float(raw):
    try:
        return float(str(raw).strip().rstrip('%'))
    except (TypeError, ValueError):
        return None


def load_roe():
    """读 F10 落盘数据 -> {code: roe_annualized}。缺失/不可解析的不进字典。"""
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
                    roe = _to_float(row.get('净资产收益率'))
                    if roe is not None:
                        out[code] = roe * ANNUALIZE
        except OSError:
            continue
    return out


def missing_z_by_sector(rows, roe_map, default=None, dead_z=None):
    """按板块算缺失替身：整板都没有 ROE 的板块（实测 688 科创板搜狐无财务页，
    覆盖率 0%）用中性 0，不扣分；其余板块用 default（偏下）。

    否则科创板 606 只整板被统一扣半个标准差，与主板比较时白吃亏——不是它
    盈利差，是数据源没这页。注意本函数在过滤前调用，rows 里还没有 _sector，
    板块一律由代码前缀现算。

    dead_z 可以给中性以外的值：0 会让整板在 ROE 维度上完全免检，配合权重
    反而整体上浮（实测 top20 挤进 6 只 688、MAIN 只剩 1 只）。
    """
    from src import stock_filter as sf
    d = MISSING_Z if default is None else default
    dz = DEAD_SECTOR_Z if dead_z is None else dead_z
    stat = {}
    for r in rows:
        s = sf.sector_of(r['code'])
        tot, got = stat.get(s, (0, 0))
        stat[s] = (tot + 1, got + (1 if r['code'] in roe_map else 0))
    dead = {s for s, (tot, got) in stat.items() if tot and got / tot < 0.10}
    if dead:
        print(f'[INFO] 板块 {sorted(dead)} ROE 覆盖率<10%，该板缺失按 {dz} 处理')
    return {s: (dz if s in dead else d) for s in stat}, dead


def winsorize(values, pct=1.0):
    """按分位截尾，返回等长新列表。pct=1 表示把 1% 以下/99% 以上压到边界。

    ROE 尾巴极长（最小 -24427%，最大 105%），不截尾的话组内 z-score 被单个
    极端值主导。只截因子不截原始数据，展示口径不变。
    """
    if not values:
        return []
    idx = [i for i, v in enumerate(values) if v is not None]
    if len(idx) < 3:
        return list(values)
    vals = sorted(values[i] for i in idx)
    lo = vals[max(0, int(len(vals) * pct / 100.0))]
    hi = vals[min(len(vals) - 1, int(len(vals) * (100 - pct) / 100.0))]
    out = list(values)
    for i in idx:
        out[i] = min(max(values[i], lo), hi)
    return out


def combine(bp_scores, roe_z, weight, miss_z=None):
    """加权合成。bp_scores 与 roe_z 等长且已各自中性化。

    roe_z 里的 None = ROE 缺失。缺失**不按中位（0）处理**——否则越是便宜又查不到
    财务的票越占便宜（缺失里净是次新与概念股）。默认按 MISSING_Z（-0.5，组内偏下
    半个标准差）计，等于"查不到就当它盈利一般"；整板无数据的板块由
    missing_z_by_sector() 传 0 进来。
    """
    w = max(0.0, min(1.0, weight))
    out = []
    for bp, rz, i in zip(bp_scores, roe_z, range(len(roe_z))):
        mz = MISSING_Z if miss_z is None else miss_z[i]
        out.append((1.0 - w) * bp + w * (mz if rz is None else rz))
    return out


def roe_flags(roe):
    """ROE 相关的提示文案（供风险标记）。"""
    flags = []
    if roe is None:
        flags.append('ROE 缺失（搜狐无财务页，多为次新/ST），因子按偏下处理')
    elif roe < 0:
        flags.append(f'ROE 为负({roe / ANNUALIZE:.2f}%半年)，净资产在缩水')
    elif roe < 2.0:
        flags.append(f'ROE 偏低({roe / ANNUALIZE:.2f}%半年/年化{roe:.1f}%)')
    return flags