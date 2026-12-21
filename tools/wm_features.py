# -*- coding: utf-8 -*-
"""从新浪指数日线造 DreamerV3 的日频环境特征表（只用当日及以前的信息）。"""
import akshare as ak
import pandas as pd
import numpy as np
import os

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
df['next_ret'] = df['ret1'].shift(-1)

cols = ['ret1', 'ret1_sz', 'ret5', 'ret20', 'vol20', 'amt_ratio', 'dd', 'up', 'above_ma60']
df = df.dropna(subset=cols + ['next_ret']).reset_index(drop=True)
df[['date'] + cols + ['next_ret', 'close']].to_csv(OUT, index=False)
print('rows', len(df), df['date'].iloc[0], '->', df['date'].iloc[-1])
print(df[cols].describe().round(4).to_string())