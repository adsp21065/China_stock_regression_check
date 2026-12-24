# -*- coding: utf-8 -*-
"""每晚变量汇总（只读）：把当晚所有能取到的数压成一行一变量，给小模型/Hermes 用。

不碰 positions.json、不写 Summary_Data、不调 LLM（公告打标由 19:35/19:50 的
notice_tag.py 用本地 qwen3:4b 做完，这里只读它的 json 做聚合）。

输出：
  data/nightly_vars/<YYYY-MM-DD>.json  —— 结构化变量
  stdout                                —— 人读的紧凑摘要（给 cron no_agent 投递）

跑法（系统 python3，akshare 在系统环境）：
  python3 tools/nightly_vars.py [YYYY-MM-DD]
"""
import csv
import datetime
import glob
import gzip
import json
import os
import statistics as st
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, 'data', 'nightly_vars')
SNAP_DIR = os.path.join(ROOT, 'data', 'snapshots')
TAG_DIR = os.path.join(ROOT, 'data', 'notice_tags')

IDX = {'sh000001': '上证', 'sz399001': '深证', 'sz399006': '创业板',
       'sh000300': '沪深300'}


def _q(codes):
    raw = urllib.request.urlopen(
        'https://qt.gtimg.cn/q=' + ','.join(codes), timeout=10).read().decode('gbk')
    out = {}
    for line in raw.strip().split(';'):
        if '~' not in line:
            continue
        # 返回形如 v_sh000001="1~上证指数~000001~..."，key 取 v_ 后带市场前缀的代码
        head, _, rest = line.partition('=')
        f = rest.strip().strip('"').split('~')
        code = head.strip().split('v_')[-1] or f[2]
        try:
            out[code] = {'name': f[1], 'price': float(f[3]), 'pct': float(f[32]),
                         'pe': f[39] or None, 'pb': f[46] or None}
        except (ValueError, IndexError):
            continue
    return out


def indices():
    q = _q(list(IDX))
    return {IDX[c]: {'price': v['price'], 'pct': v['pct']}
            for c, v in q.items() if c in IDX}


def pb_level(asof):
    """全市场 PB 中位 + 250 日分位（n>=2000 过滤），与 regime_probe 同口径。"""
    hist = []
    for f in sorted(glob.glob(os.path.join(SNAP_DIR, '*.csv.gz'))):
        day = os.path.basename(f)[:10]
        if day > asof:
            continue
        vals = []
        for r in csv.DictReader(gzip.open(f, 'rt')):
            try:
                v = float(r['pb'])
            except (KeyError, TypeError, ValueError):
                continue
            if v > 0:
                vals.append(v)
        if len(vals) >= 2000:
            hist.append((day, st.median(vals), len(vals)))
    if not hist:
        return None
    cur_day, cur, n = hist[-1]
    win = [m for _, m, _ in hist[-250:]]
    return {'asof': cur_day, 'median': round(cur, 3), 'n': n,
            'pct250': round(100 * sum(1 for x in win if x <= cur) / len(win), 1),
            'days': len(win)}


def breadth():
    """全市场涨跌家数（新浪快照, 收盘后有效）。"""
    up = down = flat = 0
    for page in range(1, 60):
        url = ('https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/'
               'Market_Center.getHQNodeData?page=%d&num=100&sort=symbol&asc=1'
               '&node=hs_a' % page)
        try:
            d = json.loads(urllib.request.urlopen(url, timeout=15).read().decode('utf-8', 'replace'))
        except Exception:
            break
        if not d:
            break
        for r in d:
            try:
                ch = float(r.get('changepercent') or 0)
            except ValueError:
                ch = 0
            if ch > 0:
                up += 1
            elif ch < 0:
                down += 1
            else:
                flat += 1
    return {'up': up, 'down': down, 'flat': flat}


def portfolio():
    p = os.path.join(ROOT, 'data', 'positions.json')
    if not os.path.exists(p):
        return None
    d = json.load(open(p))
    pos = d.get('positions', {})
    codes = list(pos)
    pref = {c: ('sh' if c[0] == '6' else ('bj' if c[:2] in ('92', '83', '87') else 'sz')) + c
            for c in codes}
    q0 = _q(list(pref.values()))
    q = {c: q0[pref[c]] for c in codes if pref[c] in q0}
    if not q:
        return {'error': '行情抓取失败'}
    mv = sum(pos[c]['shares'] * q[c]['price'] for c in q)
    cost = sum(pos[c]['shares'] * pos[c]['buy_price'] for c in codes)
    cash = d.get('cash', 0)
    worst = min(((q[c]['price'] / pos[c]['buy_price'] - 1) * 100, c)
                for c in codes if c in q)
    hk = os.path.join(ROOT, 'data', 'track_manual.json')
    live = []
    if os.path.exists(hk):
        live = [c for c in json.load(open(hk)).get('positions', [])]
    return {'n': len(pos), 'mv': round(mv), 'cost': round(cost),
            'pnl': round(mv - cost), 'pnl_pct': round((mv / cost - 1) * 100, 2),
            'cash': round(cash), 'total': round(mv + cash),
            'worst': {'code': worst[1], 'pct': round(worst[0], 2)},
            'manual_watch': len(live)}


def notices(date_s):
    f = os.path.join(TAG_DIR, 'all_%s.json' % date_s.replace('-', ''))
    if not os.path.exists(f):
        return {'error': 'all_%s.json 未生成' % date_s.replace('-', '')}
    d = json.load(open(f))
    items = d.get('items', [])
    cnt = {'高': 0, '中': 0, '低': 0}
    by = {}
    high = []
    for x in items:
        lvl = x.get('lvl') or '低'
        cnt[lvl] = cnt.get(lvl, 0) + 1
        by[x.get('by') or '?'] = by.get(x.get('by') or '?', 0) + 1
        if lvl == '高':
            high.append({'code': x.get('code'), 'name': x.get('name'),
                         'event': x.get('event'), 'sign': x.get('sign'),
                         'title': (x.get('title') or '')[:50]})
    return {'total': d.get('total', len(items)), 'lvl': cnt, 'by': by,
            'high': high[:15]}


def event_vector(date_s):
    """日度事件向量：把 19:35/19:50 那步(规则 + 本地 qwen3:4b)打好的
    event/lvl/sign 聚合成可跨日比较的计数，不新增 LLM 调用。

    这是"小模型提取变量"的落地形态：模型只负责把模糊公告归成
    受限枚举（event/sign/lvl），数值变量由聚合得出 —— 每天同结构、
    可直接 diff / 进特征表，避免让 4B 模型自己拍数字。
    """
    f = os.path.join(TAG_DIR, 'all_%s.json' % date_s.replace('-', ''))
    if not os.path.exists(f):
        return {'error': 'all_%s.json 未生成' % date_s.replace('-', '')}
    d = json.load(open(f))
    ev, sg = {}, {}
    for x in d.get('items', []):
        e = x.get('event') or '其他'
        ev[e] = ev.get(e, 0) + 1
        s = x.get('sign')
        if s in (-1, 1):
            sg[e] = sg.get(e, 0) + s
    return {'event_counts': dict(sorted(ev.items(), key=lambda kv: -kv[1])),
            'event_net_sign': dict(sorted(sg.items(), key=lambda kv: kv[1])),
            'bearish_total': sum(v for v in sg.values() if v < 0),
            'bullish_total': sum(v for v in sg.values() if v > 0)}


def macro():
    try:
        import akshare as ak
    except ImportError:
        return {'error': 'akshare 不可用'}
    out = {}
    try:
        fx = ak.fx_central_parity_safe()
        s = fx['美元'].dropna().astype(float)
        out['usdcny_mid'] = round(float(s.iloc[-1]) / 100, 4)
        out['usdcny_date'] = str(fx['日期'].iloc[-1])[:10]
    except Exception as e:
        out['fx_err'] = type(e).__name__
    try:
        y = ak.bond_zh_us_yield_em()
        r = y.iloc[-1]
        out['cn10y'] = round(float(r['中国国债收益率10年']), 3)
        out['us10y'] = round(float(r['美国国债收益率10年']), 3)
        out['spread_cn_us'] = round(out['cn10y'] - out['us10y'], 3)
    except Exception as e:
        out['yield_err'] = type(e).__name__
    try:
        lp = ak.interest_rate_lpr_em()
        out['lpr_1y'] = float(lp.iloc[-1].get('LPR1Y', lp.iloc[-1].get('LPR_1Y', 0)) or 0)
    except Exception:
        pass
    return out


LLM_URL = 'http://127.0.0.1:8089/v1/completions'


def llm_extract(summary):
    """用本地 qwen3:4b 只做「定性」一档：给 stance + 要点。

    数字一律由 Python 算出（不信任小模型抄数字，实测它会串列：
    spread 抄成 cn10y、high_risk_notice 抄成股票代码）。
    """
    if not summary:
        return None
    prompt = (
        "下面是一段A股收盘后的数字摘要。把摘要压缩成一行JSON，只写实际内容，照抄示例格式：\n"
        '格式示例（数字是示例，要换成摘要里的）：'
        '{"watch":["最差个股跌3.2%","12条高风险公告"],"note":"缩量普涨，估值分位极低"}'
        "\n现在处理这段摘要：\n" + summary + "\n答案(JSON):"
    )
    req = urllib.request.Request(
        LLM_URL,
        data=json.dumps({'prompt': prompt, 'n_predict': 180, 'temperature': 0.0,
                         'stop': ['\n\n']}).encode(),
        headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            txt = json.loads(r.read())['choices'][0]['text'].strip()
    except Exception:
        return None
    import re as _re
    m = _re.search(r'\{[\s\S]*\}', txt)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except Exception:
        return {'raw': txt[:400]}
    return d


def stance_of(pb_pct250):
    """按估值分位给 3 档仓位（规则，不用模型）。"""
    if pb_pct250 is None:
        return None
    if pb_pct250 < 10:
        return 1
    if pb_pct250 < 30:
        return 0.5
    return 0


def numeric_vars(v):
    """数值变量一律由代码算，不给模型拍数字（4B 实测会抄错列）。

    模型只负责两件它擅长的事：从摘要里挑出要盯的风险点（watch），
    以及给一句 stance 解释。stance 本身也是规则算的（pb_pct250 分档）。
    """
    out = {}
    pb = v.get('pb') or {}
    if pb and 'error' not in pb:
        p = pb['pct250']
        out['pb_median'] = pb['median']
        out['pb_pct250'] = p
        out['stance'] = 1.0 if p < 10 else (0.5 if p < 30 else 0.0)
    b = v.get('breadth') or {}
    if b and 'error' not in b:
        tot = max(1, b['up'] + b['down'] + b['flat'])
        out['breadth_up_pct'] = round(100 * b['up'] / tot, 1)
    pt = v.get('portfolio') or {}
    if pt and 'error' not in pt:
        out['portfolio_pnl_pct'] = pt['pnl_pct']
        out['portfolio_worst'] = pt['worst']
    m = v.get('macro') or {}
    for k in ('usdcny_mid', 'cn10y', 'us10y', 'spread_cn_us'):
        if k in m:
            out[k] = m[k]
    nt = v.get('notices') or {}
    if nt and 'error' not in nt:
        out['notice_high'] = nt['lvl'].get('高', 0)
        out['notice_mid'] = nt['lvl'].get('中', 0)
    ev = v.get('events') or {}
    if isinstance(ev, dict) and 'error' not in ev and ev:
        out['event_bearish'] = ev['bearish_total']
        out['event_bullish'] = ev['bullish_total']
    return out


def main():
    asof = sys.argv[1] if len(sys.argv) > 1 else datetime.date.today().isoformat()
    want_llm = '--llm' in sys.argv
    os.makedirs(OUT_DIR, exist_ok=True)
    v = {'date': asof, 'generated': datetime.datetime.now().isoformat(timespec='seconds')}
    for k, fn in (('indices', indices), ('pb', lambda: pb_level(asof)),
                  ('breadth', breadth), ('portfolio', portfolio),
                  ('notices', lambda: notices(asof)), ('macro', macro),
                  ('events', lambda: event_vector(asof))):
        try:
            v[k] = fn()
        except Exception as e:
            v[k] = {'error': '%s: %s' % (type(e).__name__, str(e)[:80])}
    if 'error' not in v['pb'] and v['pb']:
        v['stance'] = stance_of(v['pb']['pct250'])
    v['vars'] = numeric_vars(v)          # 数值变量：代码算，模型不动
    with open(os.path.join(OUT_DIR, asof + '.json'), 'w') as f:
        json.dump(v, f, ensure_ascii=False, indent=1)

    # ---- 紧凑摘要 ----
    L = ['[%s] 每晚变量' % asof]
    if 'error' not in v['pb'] and v['pb']:
        L.append('水位 PB中位 %.3f / 250日分位 %.1f%%（%d天, n=%d, 截至%s）'
                 % (v['pb']['median'], v['pb']['pct250'], v['pb']['days'], v['pb']['n'],
                    v['pb']['asof']))
    if 'error' not in v['indices']:
        L.append('指数 ' + ' '.join('%s %+.2f%%' % (k, x['pct'])
                                    for k, x in v['indices'].items()))
    if 'error' not in v['breadth']:
        b = v['breadth']
        L.append('涨跌 涨%d 跌%d 平%d（上涨占比 %.1f%%）'
                 % (b['up'], b['down'], b['flat'],
                    100 * b['up'] / max(1, b['up'] + b['down'] + b['flat'])))
    if v['portfolio'] and 'error' not in v['portfolio']:
        p = v['portfolio']
        L.append('虚拟盘 %d只 总资产%.0f 浮%.0f(%+.2f%%) 现金%.0f 最差%s %.2f%%'
                 % (p['n'], p['total'], p['pnl'], p['pnl_pct'], p['cash'],
                    p['worst']['code'], p['worst']['pct']))
    nt = v['notices']
    if 'error' in nt:
        L.append('公告 ' + nt['error'])
    else:
        L.append('公告 %d条 高%d 中%d 低%d（llm判%d 规则%d 跳过%d）'
                 % (nt['total'], nt['lvl']['高'], nt['lvl']['中'], nt['lvl']['低'],
                    nt['by'].get('llm', 0), nt['by'].get('rule', 0),
                    nt['by'].get('skip', 0)))
        for h in nt['high'][:8]:
            L.append('  ⚠%s %s %s sign=%s %s' % (h['code'], h['name'], h['event'],
                                                  h['sign'], h['title']))
    m = v['macro']
    if 'error' not in m:
        L.append('宏观 USDCNY %.4f 中10Y %s 美10Y %s 利差 %s'
                 % (m.get('usdcny_mid', 0), m.get('cn10y', '?'),
                    m.get('us10y', '?'), m.get('spread_cn_us', '?')))
    ev = v.get('events') or {}
    if isinstance(ev, dict) and 'error' not in ev and ev:
        top = list(ev['event_counts'].items())[:5]
        L.append('事件向量 净空%d 净多%d | 前五 %s'
                 % (ev['bearish_total'], ev['bullish_total'],
                    ' '.join('%s:%d' % kv for kv in top)))
    L.append('数据 data/nightly_vars/%s.json' % asof)
    summary = '\n'.join(L)

    if want_llm:
        v['llm'] = llm_extract(summary)
        with open(os.path.join(OUT_DIR, asof + '.json'), 'w') as f:
            json.dump(v, f, ensure_ascii=False, indent=1)
        if v['llm']:
            L.append('模型变量 ' + json.dumps(v['llm'], ensure_ascii=False))

    print('\n'.join(L))


if __name__ == '__main__':
    main()