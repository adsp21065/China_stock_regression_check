# -*- coding: utf-8 -*-
"""从新浪指数日线 + 汇率/中美利差 造 DreamerV3 的日频环境特征表。

只用当日及以前的信息；next_ret 是 T+1 收益（防未来函数）。

特征两组：
  指数 9 维：ret1, ret1_sz, ret5, ret20, vol20, amt_ratio, dd, up, above_ma60
  货币 5 维：fx_level(USDCNY 中间价/100), fx_chg20(20日变动), fx_pct250(250日分位),
            spread_cn_us(中美10年利差), spread_chg20
"""
import os
import numpy as np
import pandas as pd
import akshare as ak

OUT = '/home/ubuntu/China_stock_regression_check/data/worldmodel/daily.csv'
os.makedirs(os.path.dirname(OUT), exist_ok=True)

frames = {}
for sym, name in (('sh000001', 'sh'), ('sz399001', 'sz')):
    df = ak.stock_zh_a_hist_sina(symbol=sym)
    df['date'] = df['date'].astype(str)
    df = df[df['date'] >= '2021-06-01'][['date', 'close', 'high', 'low', 'amount']]
    df = df.sort_values('date').reset_index(drop=True)
    frames[name] = df

df = frames['sh'][['date', 'close', 'high', 'low', 'amount']].copy()
df.columns = ['date', 'close', 'high', 'low', 'amt']
df['sz_close'] = frames['sz']['close'].values[:len(df)]
df['sz_amt'] = frames['sz']['amount'].values[:len(df)]

df['ret1'] = df['close'].pct_change()
df['ret1_sz'] = df['sz_close'].pct_change()
df['ret5'] = df['close'].pct_change(5)
df['ret20'] = df['close'].pct_change(20)
df['vol20'] = df['ret1'].rolling(20).std()
df['amt_tot'] = df['amt'] + df['sz_amt']
df['amt_ma20'] = df['amt_tot'].rolling(20).mean()
df['amt_ratio'] = df['amt_tot'] / df['amt_ma20']
df['hi250'] = df['close'].rolling(250, min_periods=60).max()
df['lo250'] = df['close'].rolling(250, min_periods=60).min()
df['dd'] = df['close'] / df['hi250'] - 1.0
df['up'] = df['close'] / df['lo250'] - 1.0
df['ma60'] = df['close'].rolling(60).mean()
df['above_ma60'] = df['close'] / df['ma60'] - 1.0

# ---------- 货币维度 ----------
fx = ak.fx_central_parity_safe()
fx['date'] = pd.to_datetime(fx['日期']).dt.strftime('%Y-%m-%d')
fx = fx[['date', '美元']].dropna().rename(columns={'美元': 'fx_cny'})
fx['fx_cny'] = fx['fx_cny'].astype(float) / 100.0   # 每美元兑人民币
fx = fx.sort_values('date')

yld = ak.bond_zh_us_yield_em()
yld['date'] = pd.to_datetime(yld['日期']).dt.strftime('%Y-%m-%d')
yld = yld[['date', '中国国债收益率10年', '美国国债收益率10年']].dropna()
yld = yld.rename(columns={'中国国债收益率10年': 'cn10y',
                          '美国国债收益率10年': 'us10y'})
yld['spread_cn_us'] = yld['cn10y'] - yld['us10y']
yld = yld.sort_values('date')

# 只在交易日取值：按 df.date 对齐（asof 向前填，当日已知）
df = df.sort_values('date').reset_index(drop=True)
fx_s = fx.set_index('date')['fx_cny']
df['fx_level'] = pd.Series(df['date'].map(fx_s)).ffill().values
y_s = yld.set_index('date')
df['spread_cn_us'] = pd.Series(df['date'].map(y_s['spread_cn_us'])).ffill().values

df['fx_chg20'] = df['fx_level'] / df['fx_level'].shift(20) - 1.0
df['fx_pct250'] = (df['fx_level'].rolling(250, min_periods=120)
                   .apply(lambda s: (s[:-1] < s[-1]).mean(), raw=True))
df['spread_chg20'] = df['spread_cn_us'] - df['spread_cn_us'].shift(20)

df['next_ret'] = df['ret1'].shift(-1)

cols = ['ret1', 'ret1_sz', 'ret5', 'ret20', 'vol20', 'amt_ratio', 'dd', 'up',
        'above_ma60', 'fx_level', 'fx_chg20', 'fx_pct250', 'spread_cn_us',
        'spread_chg20']
df = df.dropna(subset=cols + ['next_ret']).reset_index(drop=True)
df[['date'] + cols + ['next_ret', 'close']].to_csv(OUT, index=False)
print('rows', len(df), df['date'].iloc[0], '->', df['date'].iloc[-1])
print(df[cols].describe().round(4).to_string())