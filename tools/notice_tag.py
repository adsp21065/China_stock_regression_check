# -*- coding: utf-8 -*-
"""公告事件打标批处理（只读，不改 positions.json / 不写回行情数据）。

两层：
  1) 关键词规则（快、可解释）——命中即定 event，不花算力
  2) 本地 llama-server（qwen3:4b on GPU）——只处理规则判不出 / 归到"其他"的模糊条

用法：
    python3 tools/notice_tag.py --watch            # 持仓 + 长持观察名单
    python3 tools/notice_tag.py --code 600895      # 单只
    python3 tools/notice_tag.py --all 2026-12-18   # 全市场某日
    python3 tools/notice_tag.py --watch --llm      # 打开 LLM 模糊条打标（需 8089 有服务）

输出：data/notice_tags/<scope>.json  +  终端摘要
数据源：akshare stock_individual_notice_report / stock_notice_report（东财）

LLM 侧口径（实测）：
  - qwen3:4b Q4_K_M on GTX 1050 Ti 4GB，-ngl 99，25 tok/s
  - 走 /v1/completions 的 prompt 续写，不走 chat（4B 的思考流太长，60->870 token）
  - 一次请求 70 token，约 0.62s/条
"""
import argparse
import csv
import datetime
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, 'data', 'notice_tags')
LLM_URL = 'http://127.0.0.1:8089/v1/completions'

# event -> 正则（顺序即优先级，先判更重的事件）
# 方向例外：撤销风险警示是利好，别被"风险警示"误标成利空
REVOKE_ST = re.compile(r'撤销.*风险警示|申请撤销')
RULES = [
    ('立案', r'立案|立案告知书'),
    ('债务逾期', r'债务逾期|借款逾期|贷款逾期|票据逾期'),
    ('退市风险', r'退市风险|终止上市|风险警示|暂停上市'),
    ('问询', r'问询函|关注函|监管函'),
    ('诉讼', r'诉讼|仲裁'),
    ('减持', r'减持|权益变动'),
    ('质押', r'质押|冻结'),
    ('担保', r'担保'),
    ('分红', r'分红|派息|利润分配|分配预案'),
    ('增持', r'增持'),
    ('回购', r'回购'),
    ('业绩', r'业绩预告|业绩快报|业绩预亏|预增|预减'),
    ('募集', r'募集|向特定对象|定增|可转债'),
    ('商誉', r'商誉'),
    ('异动', r'异常波动|交易风险提示'),
]
# 事件方向 (sign) 与默认影响档 (lvl)：规则层直接给，LLM 只补 event
SIGN = {'撤ST': 1, '债务逾期': -1, '异动': 0, '立案': -1, '退市风险': -1, '问询': -1, '诉讼': -1, '减持': -1, '质押': -1,
        '担保': 0, '分红': 1, '增持': 1, '回购': 1, '业绩': 0, '募集': 0, '商誉': 0}
LVL = {'撤ST': '低', '债务逾期': '高', '异动': '中', '立案': '高', '退市风险': '高', '问询': '中', '诉讼': '中', '减持': '中', '质押': '中',
       '担保': '低', '分红': '低', '增持': '低', '回购': '低', '业绩': '中', '募集': '低', '商誉': '中'}
# 低信息量公告类型：不送 LLM（纯程序性文件）
NOISE_TYPES = {
    '管理办法/制度', '议事规则/实施细则', '法律意见书', '股东大会资料', '股东大会决议公告',
    '召开股东大会通知', '董事会决议公告', '保荐/核查意见', '公司章程', '公司章程修订',
    '独立董事候选人声明', '专项说明/独立意见', '审计报告', '会计师事务所问询函回复公告',
    '高管人员任职变动', '增加股东大会议案', '公司注册资本变更', '公司关联方基本资料变更',
}
EXAMPLES = [
    ('某公司关于全资子公司部分资产解除抵押的公告', '{"lvl":"低","event":"质押","sign":0}'),
    ('某公司关于股东减持股份计划的公告', '{"lvl":"中","event":"减持","sign":-1}'),
    ('某公司关于收到中国证监会立案告知书的公告', '{"lvl":"高","event":"立案","sign":-1}'),
    ('某公司关于以集中竞价方式回购股份的进展公告', '{"lvl":"低","event":"回购","sign":1}'),
]


def rule_hit(title):
    for ev, pat in RULES:
        if re.search(pat, title):
            if ev == '退市风险' and REVOKE_ST.search(title):
                return '撤ST'
            return ev
    return None


def llm_call(title, timeout=60):
    p = ('把A股公告归为一行JSON。lvl=高/中/低;event=减持/质押/问询/诉讼/立案/退市风险/担保/'
         '回购/增持/分红/业绩/募集/商誉/其他;sign=1利好/-1利空/0中性。\n')
    for t, o in EXAMPLES:
        p += f'公告：{t}\n输出：{o}\n'
    p += f'公告：{title}\n输出：'
    import urllib.request
    req = urllib.request.Request(
        LLM_URL,
        data=json.dumps({'prompt': p, 'n_predict': 70, 'temperature': 0.05,
                         'stop': ['\n', '公告']}).encode(),
        headers={'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            txt = json.loads(r.read())['choices'][0]['text'].strip()
    except Exception as e:
        return None
    m = re.search(r'\{[^{}]*\}', txt)
    if not m:
        return None
    try:
        d = json.loads(m.group(0))
    except Exception:
        return None
    ev = d.get('event')
    if ev not in SIGN and ev != '其他':
        ev = '其他'
    try:
        sg = int(d.get('sign', 0))
    except (TypeError, ValueError):
        sg = 0                  # 模型有时给字符串 "-1"
    return {'event': ev, 'lvl': d.get('lvl') if d.get('lvl') in ('高', '中', '低') else '低',
            'sign': sg if sg in (-1, 0, 1) else 0}


def fetch_notices(code, days=90):
    import akshare as ak
    end = datetime.date.today()
    start = end - datetime.timedelta(days=days)
    for attempt in range(2):
        try:
            df = ak.stock_individual_notice_report(
                symbol=code, indicator='全部',
                start_date=start.strftime('%Y%m%d'), end_date=end.strftime('%Y%m%d'))
            if df is None or len(df) == 0:
                return []          # 窗口内没公告：正常，不是错
            return df.to_dict('records')
        except KeyError as e:
            # 窗口内无公告时 akshare 内部会 KeyError('代码')，等同空
            return []
        except Exception as e:
            print(f'  [WARN] {code} 公告抓取失败 {type(e).__name__}: {str(e)[:80]}')
            time.sleep(2)
    return []


# 例行披露（港股翌日披露报表/月报表/进度公告）——纯程序性，永远 lvl=低
ROUTINE_TITLE = re.compile(r'翌日披露|月报表|股份发行人的证券变动|H股公告|翌日|'
                           r'进度公告|进展公告|业绩说明会|投资者关系活动|调研')

# 只有这些算"高"：其余一律压回"中/低"，避免 4B 模型见啥都喊高
HIGH_EVENTS = {'立案', '退市风险'}
HIGH_TITLE = re.compile(r'立案|退市风险|终止上市|风险警示|预亏|预计亏损|'
                        r'重大诉讼|重大仲裁|债务逾期|违规担保|资金占用|'
                        r'无法表示意见|保留意见|内部控制否定')


def _tighten(ev, lvl, sign, title):
    """把 LLM 给的 lvl 压回合理档：例行披露→低；'高'必须要么硬事件要么标题命中。"""
    if ROUTINE_TITLE.search(title):
        return '低', ev, sign
    if lvl == '高' and ev not in HIGH_EVENTS and not HIGH_TITLE.search(title):
        lvl = '中' if ev in ('减持', '质押', '问询', '诉讼', '商誉', '业绩', '异动', '债务逾期') else '低'
    # "股票交易异常波动/风险提示" 不是硬事件：ST 股留中，其它压到中
    if ev == '退市风险' and ('异常波动' in title or '交易风险提示' in title):
        lvl = '中'
    # 模型把"权益变动报告/提示性公告"归成退市风险：退市字样不在标题里就降
    if ev == '退市风险' and not re.search(r'退市|终止上市|风险警示', title):
        lvl = '中'
    return lvl, ev, sign


def _d(v):
    """公告日期可能是 date/dt/str，统一成 YYYY-MM-DD。"""
    return str(v)[:10] if v is not None else ''


def tag(rows, use_llm=False, workers=4):
    out, need = [], []
    for r in rows:
        title = str(r.get('公告标题') or '')
        ev = rule_hit(title)
        if ev:
            out.append({'title': title, 'type': r.get('公告类型'), 'date': _d(r.get('公告日期')),
                        'event': ev, 'lvl': LVL[ev], 'sign': SIGN[ev], 'by': 'rule'})
        elif use_llm and r.get('公告类型') not in NOISE_TYPES:
            need.append(r)
        else:
            out.append({'title': title, 'type': r.get('公告类型'), 'date': _d(r.get('公告日期')),
                        'event': '其他', 'lvl': '低', 'sign': 0, 'by': 'skip'})

    if need and use_llm:
        def one(r):
            t = str(r.get('公告标题') or '')
            d = llm_call(t)
            if d:
                lvl, ev, sg = _tighten(d['event'], d['lvl'], d['sign'], t)
                return {'title': r.get('公告标题'), 'type': r.get('公告类型'), 'date': _d(r.get('公告日期')),
                        'event': ev, 'lvl': lvl, 'sign': sg, 'by': 'llm'}
            return {'title': r.get('公告标题'), 'type': r.get('公告类型'), 'date': _d(r.get('公告日期')),
                    'event': '其他', 'lvl': '低', 'sign': 0, 'by': 'llm-fail'}
        with ThreadPoolExecutor(workers) as ex:
            out.extend(list(ex.map(one, need)))
    return out


def watch_codes():
    codes = []
    pos = os.path.join(ROOT, 'data', 'positions.json')
    if os.path.exists(pos):
        codes += list(json.load(open(pos)).get('positions', {}).keys())
    lt = os.path.join(ROOT, 'data', 'long_term_watch.json')
    if os.path.exists(lt):
        codes += [r['code'] for r in json.load(open(lt)).get('rows', [])]
    return sorted(set(codes))


def fetch_market_day(date_s):
    """全市场某日公告（不按代码过滤）。date_s = 'YYYYMMDD'。"""
    import akshare as ak
    for attempt in range(2):
        try:
            df = ak.stock_notice_report(symbol='全部', date=date_s)
            if df is None or len(df) == 0:
                return []
            return df.to_dict('records')
        except Exception as e:
            print(f'  [WARN] {date_s} 全市场公告抓取失败 {type(e).__name__}: {str(e)[:80]}')
            time.sleep(2)
    return []


def tag_market(rows, use_llm=False, workers=4):
    """全市场：只保留有信号的那部分，其余丢进 counts。"""
    out, need = [], []
    for r in rows:
        title = str(r.get('公告标题') or '')
        ev = rule_hit(title)
        rec = {'code': str(r.get('代码') or ''), 'name': str(r.get('名称') or ''),
               'title': title, 'type': r.get('公告类型'), 'date': _d(r.get('公告日期')),
               'url': r.get('网址'), 'event': ev, 'lvl': LVL[ev] if ev else '低',
               'sign': SIGN[ev] if ev else 0, 'by': 'rule' if ev else 'skip'}
        if ev:
            out.append(rec)
        elif use_llm and r.get('公告类型') not in NOISE_TYPES:
            need.append((r, rec))
        else:
            out.append(rec)
    if need and use_llm:
        def one(pair):
            r, rec = pair
            d = llm_call(str(r.get('公告标题') or ''))
            if d:
                lvl, ev, sg = _tighten(d['event'], d['lvl'], d['sign'], rec['title'])
                rec.update({'event': ev, 'lvl': lvl, 'sign': sg, 'by': 'llm'})
            else:
                rec['by'] = 'llm-fail'
            return rec
        with ThreadPoolExecutor(workers) as ex:
            out.extend(list(ex.map(one, need)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--code', action='append')
    ap.add_argument('--watch', action='store_true')
    ap.add_argument('--all', action='append', metavar='YYYYMMDD',
                    help='全市场某日（可重复给多天）')
    ap.add_argument('--llm', action='store_true', help='对模糊条调用本地 llama-server')
    ap.add_argument('--days', type=int, default=90)
    ap.add_argument('--workers', type=int, default=4)
    ap.add_argument('--min-lvl', default='中', choices=['高', '中', '低'],
                    help='--all 模式下终端只打印 >= 此档')
    a = ap.parse_args()

    if a.all:
        os.makedirs(OUT_DIR, exist_ok=True)
        lvls = {'高': 0, '中': 1, '低': 2}
        for ds in a.all:
            if ds == 'today':
                ds = datetime.date.today().strftime('%Y%m%d')
            elif ds == 'yesterday':
                ds = (datetime.date.today() - datetime.timedelta(days=1)).strftime('%Y%m%d')
            t0 = time.time()
            rows = fetch_market_day(ds)
            tg = tag_market(rows, use_llm=a.llm, workers=a.workers)
            hot = [x for x in tg if lvls[x['lvl']] <= lvls[a.min_lvl]]
            hot.sort(key=lambda x: (lvls[x['lvl']], x['sign'], x['date'] or ''))
            fn = os.path.join(OUT_DIR, 'all_%s.json' % ds)
            json.dump({'date': ds, 'total': len(rows), 'llm': a.llm, 'items': tg},
                      open(fn, 'w'), ensure_ascii=False, indent=1)
            print(f'== {ds} 全市场公告 {len(rows)} 条，命中 {len(hot)} 条 >= {a.min_lvl}档 '
                  f'（{time.time()-t0:.1f}s）')
            for x in hot[:80]:
                print(f'  [{x["lvl"]}|{x["event"]}|{x["sign"]:+d}] {x["code"]} {x["name"]} '
                      f'{x["date"]} {x["title"][:60]}')
                if x.get('url'):
                    print(f'       {x["url"]}')
            print(f'  落盘 {fn}')
        return

    codes = []
    if a.code:
        codes += a.code
    if a.watch:
        codes += watch_codes()
    codes = sorted(set(codes))
    if not codes:
        print('没有代码可查：给 --code 或 --watch')
        return

    print(f'公告打标 {len(codes)} 只，窗口 {a.days} 天，LLM={a.llm}')
    allout = {}
    t0 = time.time()
    for i, c in enumerate(codes, 1):
        rows = fetch_notices(c, a.days)
        tg = tag(rows, use_llm=a.llm, workers=a.workers)
        allout[c] = tg
        risky = [x for x in tg if x['lvl'] in ('高', '中')] or \
                [x for x in tg if x['sign'] == -1]
        print(f'[{i}/{len(codes)}] {c} 公告{len(rows)}条 命中{len(tg)} '
              f'高/中/风险{len(risky)}')
        for x in risky[:5]:
            print(f'    {x["date"]} [{x["lvl"]}|{x["event"]}|{x["sign"]:+d}] {x["title"][:60]}')
    os.makedirs(OUT_DIR, exist_ok=True)
    fn = os.path.join(OUT_DIR, 'watch_%s_d%d.json' % (datetime.date.today().isoformat(), a.days))
    json.dump({'codes': codes, 'days': a.days, 'llm': a.llm, 'by_code': allout},
              open(fn, 'w'), ensure_ascii=False, indent=1)
    print(f'耗时 {time.time()-t0:.1f}s，落盘 {fn}')


if __name__ == '__main__':
    main()