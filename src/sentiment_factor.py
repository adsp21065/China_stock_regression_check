"""换手拥挤度惩罚因子（默认关闭）。

为什么需要：题材股靠情绪推动，换手率是它最直接的拥挤度量。实测（全市场 184 只、
56 万条日频、滚动 250 日自身分位）换手分位与 20 日后的收益不是单调的：

    换手自身分位   20日后收益   20日胜率
    0-20%          +0.48%      48%
    20-50%         +0.77%      49%
    50-80%         +1.05%      48%   ← 甜蜜区
    80-95%         +0.66%      47%
    95-100%        -0.66%      42%   ← 拥挤，转负

分层验证（PB>2.5 的 85 只 vs PB<1 的 89 只）显示两组在 95% 以上档同样是 -0.32%
/ 胜率 42-43%，说明这是**全市场的拥挤效应**，不是题材股独有，只是题材股更容易
落到那一档（换手率与 PB 的秩相关 rho=0.46，高换手 525 只里 88% 的 PB>2）。

所以本因子做成**单一方向的惩罚**，不做加分：
    score -= k * clip(tpct - START, 0, 100 - START) / (100 - START)
tpct <= START 时罚 0，分毫不影响原排序；tpct 越高罚得越多，到 100 分位罚满 k。

为什么不做加分项：换手率与 BP 相关系数 0.46，做加分与 BP 严重共线，边际信息少。
惩罚只作用在尾部，不吃掉 BP 的主效应——这也让 SENTIMENT_PENALTY=0 时能与旧榜单
逐字节一致。

样本不足降级：自身历史分位需要 >= MIN_DAYS(60) 个换手样本才可信，否则返回 None，
调用方按 0 罚分处理（不做惩罚），并在日志里计数，不静默。
"""
import csv
import datetime
import gzip
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TURN_DIR = os.path.join(ROOT, 'data', 'turnover')

# 自身历史分位至少需要多少个样本才可信（与 decide 的分位下限口径一致）
MIN_DAYS = 60
# 回看的交易日窗口上限（250 约一年）
LOOKBACK = 250

_cache = {}


def _load_series(code):
    """读某只票的历史换手率序列 [(date, turnover)]（旧->新）。文件缺失返回 []。"""
    if code in _cache:
        return _cache[code]
    path = os.path.join(TURN_DIR, code + '.csv.gz')
    out = []
    if os.path.exists(path):
        try:
            with gzip.open(path, 'rt', newline='', encoding='utf-8') as f:
                for row in csv.DictReader(f):
                    try:
                        v = float(row['turnover'])
                    except (KeyError, TypeError, ValueError):
                        continue
                    if v >= 0:
                        out.append((row.get('date', ''), v))
        except OSError:
            out = []
    out = out[-LOOKBACK:]
    _cache[code] = out
    return out


def clear_cache():
    """测试用：清掉进程内序列缓存。"""
    _cache.clear()


def turnover_percentile(code, current_turnover, as_of=None):
    """当前换手在该股自身历史中的分位（0=最低，100=最高）。样本不足返回 None。

    `as_of` 之前的日期才进分母（默认今天）——回填文件本身就含今天这一行，
    不剔除的话当前值永远落在 100 分位，惩罚恒满、完全没区分度（实测踩过）。
    """
    if current_turnover is None:
        return None
    try:
        cur = float(current_turnover)
    except (TypeError, ValueError):
        return None
    if cur < 0:
        return None
    cutoff = as_of or datetime.date.today()
    if hasattr(cutoff, 'isoformat'):
        cutoff = cutoff.isoformat()
    else:
        cutoff = str(cutoff)[:10]
    hist = [v for d, v in _load_series(str(code).strip().zfill(6)[:6]) if d < cutoff]
    if len(hist) < MIN_DAYS:
        return None
    return sum(1 for v in hist if v <= cur) / len(hist) * 100


def penalty(code, current_turnover, k, start_pct=80.0, as_of=None):
    """返回应扣掉的分数（>=0）。k<=0 或样本不足时返回 0。"""
    if not k or k <= 0:
        return 0.0
    tpct = turnover_percentile(code, current_turnover, as_of)
    if tpct is None:
        return 0.0
    if tpct <= start_pct:
        return 0.0
    span = 100.0 - start_pct
    if span <= 0:
        return 0.0
    over = min(tpct - start_pct, span) / span
    return k * over


def apply_penalties(rows, k, start_pct=80.0, log=print, as_of=None):
    """就地给 rows 的 _score 扣分，返回 (缺样本数, 被罚数, 最大罚分)。

    rows 每项需含 code 与 turnoverratio，且已算好 _score。
    """
    missing = hit = 0
    worst = 0.0
    for r in rows:
        tpct = turnover_percentile(r.get('code'), r.get('turnoverratio'), as_of)
        if tpct is None:
            missing += 1
            continue
        p = penalty(r.get('code'), r.get('turnoverratio'), k, start_pct, as_of)
        if p > 0:
            r['_score'] -= p
            r['_sent_penalty'] = p
            hit += 1
            worst = max(worst, p)
    if log:
        log(f'[NOTE] 换手拥挤惩罚 k={k} 起点{start_pct}%: 罚 {hit} 只，最大罚 {worst:.3f}，'
            f'样本不足降级 {missing} 只')
    return missing, hit, worst