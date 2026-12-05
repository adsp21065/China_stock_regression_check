"""选股过滤与中性化。

A 档三条：
  1. ST / *ST / 退市 / 停牌 剔除
  2. 流动性下限（成交额、换手率）
  3. 市值中性化（对 log 市值回归取残差）

行业分类拿不到可靠源，改用**市值分层 + 板块**代替行业中性：
A 股行业 PB 差异主要沿"重资产/轻资产"分布，市值分位与板块能吃掉大部分，
比不中性化好得多。真行业分类接上后可替换 sector_of()。
"""
import re

ST_PATTERN = re.compile(r'(^|\*)ST|退$|退市')


def is_st_or_delisted(name):
    """名称判定 ST / *ST / 退市。"""
    if not name:
        return False
    return bool(ST_PATTERN.search(str(name)))


def passes_liquidity(row, min_amount=5_000_000.0, max_turnover=30.0):
    """流动性过滤：成交额下限 + 换手率上限（换手过高多为炒作）。

    row 需含 amount（元）与 turnoverratio（%）。
    """
    try:
        amount = float(row.get('amount') or 0)
        turnover = float(row.get('turnoverratio') or 0)
    except (TypeError, ValueError):
        return False
    if amount < min_amount:
        return False
    if turnover > max_turnover:
        return False
    return True


def sector_of(code):
    """粗分板块。用于分层中性化，不是真行业。"""
    code = str(code)
    if code.startswith('688'):
        return 'STAR'
    if code.startswith('30'):
        return 'GEM'
    if code.startswith('8') or code.startswith('4'):
        return 'BSE'
    return 'MAIN'


def size_bucket(mktcap, quantiles):
    """按总市值分位把样本分桶（quantiles 为分位切点列表）。"""
    try:
        v = float(mktcap or 0)
    except (TypeError, ValueError):
        v = 0.0
    for i, q in enumerate(quantiles):
        if v <= q:
            return i
    return len(quantiles)


def neutralize(values, groups):
    """组内 Z-score 中性化。values/groups 等长，返回残差化后的分数。

    组内减均值除标准差，等价于对组别哑变量回归取残差，消除组间中枢差异。
    """
    buckets = {}
    for v, g in zip(values, groups):
        buckets.setdefault(g, []).append(v)
    stats = {}
    for g, vs in buckets.items():
        n = len(vs)
        mean = sum(vs) / n
        var = sum((x - mean) ** 2 for x in vs) / n if n > 1 else 0.0
        sd = var ** 0.5
        stats[g] = (mean, sd if sd > 1e-12 else 1.0)
    out = []
    for v, g in zip(values, groups):
        mean, sd = stats[g]
        out.append((v - mean) / sd)
    return out


def quantile_cuts(values, n=5):
    """取 n 分位切点（用于市值分层）。"""
    if not values:
        return []
    s = sorted(values)
    return [s[min(len(s) - 1, int(len(s) * (i + 1) / n))] for i in range(n - 1)]