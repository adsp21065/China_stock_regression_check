"""实时行情抓取：腾讯为主、新浪兜底、efinance 保底。

腾讯/新浪接口支持一次请求多只代码，按 60 只分批并发，速度远快于逐只接口，
且两者都不依赖 push2.eastmoney.com（该域名在部分网络下 TLS 被 reset）。
"""
import time
from concurrent.futures import ThreadPoolExecutor

import requests

BATCH = 60
WORKERS = 4
TIMEOUT = (8, 15)

_UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
       '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36')


def _market_prefix(code):
    """代码 -> 带市场前缀的符号。6/9 开头为沪市，其余为深市。"""
    code = str(code).strip().zfill(6)[:6]
    return ('sh' if code[0] in '69' else 'sz') + code


def _get(url, headers=None):
    h = {
        'User-Agent': _UA,
        # 新浪/腾讯都可能返回 gzip 流，identity 最稳
        'Accept-Encoding': 'identity',
    }
    if headers:
        h.update(headers)
    r = requests.get(url, headers=h, timeout=TIMEOUT)
    r.raise_for_status()
    return r.content.decode('gbk', errors='ignore')


def _parse_tencent(text):
    """解析 v_sh600000="1~名称~代码~现价~..."，现价是第 4 个字段。"""
    out = {}
    for line in text.split(';'):
        line = line.strip()
        if not line.startswith('v_') or '="' not in line:
            continue
        body = line.split('="', 1)[1].rstrip('"')
        f = body.split('~')
        if len(f) < 5:
            continue
        try:
            price = float(f[3])
        except ValueError:
            continue
        if price > 0:
            out[f[2].strip().zfill(6)] = price
    return out


def _parse_sina(text):
    """解析 var hq_str_sh600000="名称,今开,昨收,现价,..."，现价是第 4 个字段。"""
    out = {}
    for line in text.split(';'):
        line = line.strip()
        if 'hq_str_' not in line or '="' not in line:
            continue
        sym = line.split('hq_str_', 1)[1].split('=', 1)[0]
        body = line.split('="', 1)[1].rstrip('"')
        f = body.split(',')
        if len(f) < 4:
            continue
        try:
            price = float(f[3])
        except ValueError:
            continue
        if price > 0:
            out[sym[2:].zfill(6)] = price
    return out


def _fetch_batch_tencent(codes):
    syms = ','.join(_market_prefix(c) for c in codes)
    try:
        return _parse_tencent(_get(f'https://qt.gtimg.cn/q={syms}'))
    except Exception as e:
        print(f'[WARN] 腾讯批次失败({len(codes)}只): {type(e).__name__}')
        return {}


def _fetch_batch_sina(codes):
    syms = ','.join(_market_prefix(c) for c in codes)
    try:
        return _parse_sina(_get(f'https://hq.sinajs.cn/list={syms}',
                                {'Referer': 'https://finance.sina.com.cn'}))
    except Exception as e:
        print(f'[WARN] 新浪批次失败({len(codes)}只): {type(e).__name__}')
        return {}


def _fetch_one_efinance(code):
    try:
        import efinance as ef
        q = ef.stock.get_latest_quote(code)
        v = q['最新价'].tolist()[0]
        return float(v)
    except Exception:
        return None


def get_prices(codes, source='tencent'):
    """返回 {代码: 现价}。缺失的代码不出现，由调用方决定如何处理。

    source: tencent | sina | efinance，前两者自动降级，efinance 逐只保底。
    """
    codes = [str(c).strip().zfill(6)[:6] for c in codes]
    prices = {}

    if source in ('tencent', 'sina'):
        batches = [codes[i:i + BATCH] for i in range(0, len(codes), BATCH)]
        primary = _fetch_batch_tencent if source == 'tencent' else _fetch_batch_sina
        fallback = _fetch_batch_sina if source == 'tencent' else _fetch_batch_tencent

        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            for got in ex.map(primary, batches):
                prices.update(got)
        print(f'[{source}] 取到 {len(prices)}/{len(codes)}')

        missing = [c for c in codes if c not in prices]
        if missing and len(missing) < len(codes):
            print(f'[WARN] {len(missing)} 只主源缺失，走兜底源')
            fb_batches = [missing[i:i + BATCH] for i in range(0, len(missing), BATCH)]
            with ThreadPoolExecutor(max_workers=WORKERS) as ex:
                for got in ex.map(fallback, fb_batches):
                    prices.update(got)
    elif source == 'efinance':
        with ThreadPoolExecutor(max_workers=8) as ex:
            for code, p in zip(codes, ex.map(_fetch_one_efinance, codes)):
                if p:
                    prices[code] = p
        print(f'[efinance] 取到 {len(prices)}/{len(codes)}')
    else:
        raise ValueError(f'未知行情源: {source}')

    # 仍未取到的，用 efinance 逐只补（限流严重时较慢，但只是补齐零星缺失）
    missing = [c for c in codes if c not in prices]
    if missing:
        print(f'[WARN] {len(missing)} 只仍缺失，尝试 efinance 补')
        with ThreadPoolExecutor(max_workers=4) as ex:
            for code, p in zip(missing, ex.map(_fetch_one_efinance, missing)):
                if p:
                    prices[code] = p
        time.sleep(0)
    return prices


def _last_close(code):
    """停牌股的兜底：取日 K 最后一根收盘价（停牌前最后一个交易日的价格）。"""
    sym = _market_prefix(code)
    try:
        txt = _get(f'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get'
                   f'?param={sym},day,,,5,qfq')
        import json
        data = json.loads(txt)['data'][sym]
        rows = data.get('qfqday') or data.get('day') or []
        closes = [float(r[2]) for r in rows if len(r) > 2 and float(r[2]) > 0]
        return closes[-1] if closes else None
    except Exception:
        return None


def fill_missing_with_last_close(prices, codes):
    """把缺失代码用最近收盘价补齐，保证与清单等长（用于停牌股）。"""
    missing = [str(c).strip().zfill(6)[:6] for c in codes if str(c).strip().zfill(6)[:6] not in prices]
    if not missing:
        return prices
    print(f'[WARN] {len(missing)} 只无实时价，尝试最近收盘价兜底')
    with ThreadPoolExecutor(max_workers=4) as ex:
        for code, p in zip(missing, ex.map(_last_close, missing)):
            if p:
                prices[code] = p
                print(f'  兜底 {code} = {p}（停牌/无行情，用最后收盘价）')
    still = [c for c in missing if c not in prices]
    if still:
        print(f'[WARN] {len(still)} 只彻底无价: {still[:20]}')
    return prices