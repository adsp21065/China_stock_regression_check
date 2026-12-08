"""买卖决策引擎（A 档，纯规则）。

数据现实：个股历史 PB 免费源不可达，用自建快照库（snap_history）替代。
冷启动初期快照不足 N 天时，分位规则自动降级为"只在/不在榜"判断。

规则（全部可在 config.ini [decide_configure] 调）：
  买入  进 top BUY_TOP_N 且未持有且现金够
  卖出  跌出 top SELL_DROP_BELOW / 浮亏 >= STOP_LOSS_PCT / 浮盈 >= TAKE_PROFIT_PCT
  持仓  data/positions.json（code -> {buy_price, buy_date, shares}）
"""
import csv
import datetime
import json
import os

from src import risk_flags
from src import snap_history

CONFIG_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'config.ini')
POSITIONS_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'positions.json')

DEFAULTS = dict(
    CASH=100_000.0,          # 初始虚拟现金
    POSITION_PCT=10.0,       # 单票仓位上限（% 总资产）
    BUY_TOP_N=20,            # 进前 N 才买
    SELL_DROP_BELOW=50,      # 跌出前 N 卖出
    STOP_LOSS_PCT=8.0,       # 止损线
    TAKE_PROFIT_PCT=50.0,    # 止盈线（低 PB 策略拿得久，设宽）
    MAX_POSITIONS=10,        # 最多同时持有
)


def _cfg():
    import configparser
    c = configparser.ConfigParser()
    c.read(CONFIG_PATH, encoding='utf-8-sig')
    return c


def load_positions():
    if os.path.exists(POSITIONS_PATH):
        try:
            with open(POSITIONS_PATH, encoding='utf-8') as f:
                st = json.load(f)
            if isinstance(st, dict) and isinstance(st.get('positions'), dict):
                return st
        except (json.JSONDecodeError, OSError):
            pass
        print(f'[WARN] {POSITIONS_PATH} 损坏，重建空持仓状态')
    return {'cash': DEFAULTS['CASH'], 'positions': {}, 'history': []}


def save_positions(st):
    os.makedirs(os.path.dirname(POSITIONS_PATH), exist_ok=True)
    with open(POSITIONS_PATH, 'w', encoding='utf-8') as f:
        json.dump(st, f, ensure_ascii=False, indent=2)


def pct_rank(x, seq):
    """x 在序列中的分位（0=最低，100=最高）。序列不足时返回 None。"""
    seq = [v for v in seq if v > 0]
    if len(seq) < 10:      # 样本太少，分位不可信
        return None
    return sum(1 for v in seq if v <= x) / len(seq) * 100


def decide(screen_csv, today=None, cfg=None, log=print):
    """读榜单 + 持仓，输出今天的买卖动作，并更新 positions.json。

    返回 (buys, sells, holds)：sells 是硬动作，holds 是"跌出榜但未到止损止盈"的观察提示。
    """
    today = today or datetime.date.today()
    cfg = cfg or _cfg()
    sec = 'decide_configure'
    g = lambda k: cfg.get(sec, k, fallback=str(DEFAULTS[k]))
    cash = cfg.getfloat(sec, 'CASH', fallback=DEFAULTS['CASH'])
    pos_pct = cfg.getfloat(sec, 'POSITION_PCT', fallback=DEFAULTS['POSITION_PCT'])
    buy_top = cfg.getint(sec, 'BUY_TOP_N', fallback=DEFAULTS['BUY_TOP_N'])
    sell_below = cfg.getint(sec, 'SELL_DROP_BELOW', fallback=DEFAULTS['SELL_DROP_BELOW'])
    stop_loss = cfg.getfloat(sec, 'STOP_LOSS_PCT', fallback=DEFAULTS['STOP_LOSS_PCT'])
    take_profit = cfg.getfloat(sec, 'TAKE_PROFIT_PCT', fallback=DEFAULTS['TAKE_PROFIT_PCT'])
    max_pos = cfg.getint(sec, 'MAX_POSITIONS', fallback=DEFAULTS['MAX_POSITIONS'])

    st = load_positions()
    if 'cash' not in st:
        st['cash'] = cash
    positions = st['positions']
    _quality = risk_flags._load_quality()

    # --- 读榜单（排名序） ---
    ranked = []
    with open(screen_csv, encoding='utf-8-sig') as f:
        for i, row in enumerate(csv.DictReader(f), 1):
            ranked.append((i, row['name'], float(row['price'])))
    rank_of = {code: i for i, code, _ in ranked}
    price_of = {code: p for _, code, p in ranked}

    buys, sells, holds = [], [], []

    # --- 卖出判断 ---
    # 榜单只含 top50；持仓不在榜时用全市场快照区分"跌出榜"与"停牌"
    from src import sina_snapshot as _ss
    try:
        _full_snap = _ss.fetch_all()
        full_px = {code: float(r.get('trade') or 0) for code, r in _full_snap.items()}
        cur_pbs = {code: float(r.get('pb') or 0) for code, r in _full_snap.items()}
    except Exception:
        full_px, cur_pbs = {}, {}
    for code, pos in list(positions.items()):
        px = price_of.get(code) or full_px.get(code) or 0
        if px <= 0:
            # 快照也拿不到价 = 真停牌，保守不动（不按虚价卖出）
            log(f'[HOLD] {code} 无最新价（停牌），不动')
            continue
        rk = rank_of.get(code, 9999)
        ret = (px - pos['buy_price']) / pos['buy_price'] * 100
        # 止损/止盈是硬动作；跌出榜只提示（A股波动大，一跌出就砍太急）
        if ret <= -stop_loss:
            sells.append((code, px, f'止损 {ret:.1f}%<=-{stop_loss}%'))
        elif ret >= take_profit:
            sells.append((code, px, f'止盈 {ret:.1f}%>={take_profit}%'))
        elif rk > sell_below:
            holds.append((code, px, f'跌出榜(第{rk}名>{sell_below})，收益{ret:+.1f}%'
                                     f'——观察，再看一天'))
            log(f'[HINT] {code} 跌出榜第{rk}名，仅提示不卖')
        else:
            log(f'[HOLD] {code} 排名{rk} 收益{ret:+.1f}%，继续持有')

    for code, px, why in sells:
        pos = positions.pop(code)
        proceeds = pos['shares'] * px
        st['cash'] += proceeds
        st['history'].append({'date': today.isoformat(), 'action': 'SELL',
                              'code': code, 'price': px, 'reason': why,
                              'pnl_pct': round((px-pos['buy_price'])/pos['buy_price']*100, 2)})
        log(f'[SELL] {code} @{px}  {why}')

    # --- 买入判断 ---
    total_assets = st['cash'] + sum(p['shares'] * price_of.get(c, p['buy_price'])
                                    for c, p in positions.items())
    for rk, code, px in ranked:
        if len(positions) >= max_pos:
            log(f'[STOP] 持仓已满 {max_pos} 只，不再买入')
            break
        if code in positions or px is None:
            continue
        budget = total_assets * pos_pct / 100
        if budget > st['cash']:
            log(f'[STOP] 现金不足（预算{budget:.0f} > 现金{st["cash"]:.0f}）')
            break
        # PB 分位确认：x=当前实时 pb，seq=历史落盘日 pb；有历史（>=10 点）才要求低位
        cur_pb = cur_pbs.get(code)
        hist = snap_history.pb_history(code, 60)   # 历史落盘日（不含今天——今晚才落）
        pr = pct_rank(cur_pb, hist) if (cur_pb and len(hist) >= 10) else None
        if pr is not None and pr > 70:
            log(f'[SKIP] {code} PB 分位 {pr:.0f}%（>70，自身偏贵），不买')
            continue
        reason = f'榜内第{rk}名' + (f'，PB分位{pr:.0f}%' if pr is not None else '（冷启动无历史分位）')
        flags = risk_flags.risk_flags(code, cur_pb, _quality)
        if flags:
            reason += ' ⚠ ' + '；'.join(flags)
        shares = int(budget / px / 100) * 100      # A股一手100股
        if shares == 0:
            log(f'[SKIP] {code} 预算{budget:.0f}买不起一手(需{px*100:.0f})')
            continue
        positions[code] = {'buy_price': px, 'buy_date': today.isoformat(), 'shares': shares}
        st['cash'] -= shares * px
        st['history'].append({'date': today.isoformat(), 'action': 'BUY',
                              'code': code, 'price': px, 'reason': reason})
        buys.append((code, px, reason))
        log(f'[BUY]  {code} @{px} x{shares}股  {reason}')

    save_positions(st)
    log(f'[STATE] 现金 {st["cash"]:.0f} | 持仓 {len(positions)} 只 | '
        f'总资产 {st["cash"] + sum(p["shares"]*price_of.get(c, p["buy_price"]) for c,p in positions.items()):.0f}')
    log('[NOTE] 以上按虚拟盘记账，是提示不是指令；A股低PB常是坑，请自行复核基本面')
    return buys, sells, holds
