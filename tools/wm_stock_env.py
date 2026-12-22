import elements
import embodied
import numpy as np


class StockEnv(embodied.Env):
  """日频指数环境：9 维日线特征 → 仓位动作(0/半/满) → 奖励=仓位×次日收益(百分点)。

  数据文件：/home/ubuntu/China_stock_regression_check/data/worldmodel/daily.csv
  每列：ret1, ret1_sz, ret5, ret20, vol20, amt_ratio, dd, up, above_ma60, next_ret, close, date
  """

  FEATS = ('ret1', 'ret1_sz', 'ret5', 'ret20', 'vol20', 'amt_ratio', 'dd', 'up',
           'above_ma60', 'fx_level', 'fx_chg20', 'fx_pct250', 'spread_cn_us',
           'spread_chg20')

  def __init__(self, task, path=None, length=250, seed=0, **kwargs):
    del task
    import csv
    path = path or (
        '/home/ubuntu/China_stock_regression_check/data/worldmodel/daily.csv')
    rows = list(csv.DictReader(open(path)))
    self.feats = np.array(
        [[float(r[k]) for k in self.FEATS] for r in rows], np.float32)
    self.nextret = np.array([float(r['next_ret']) for r in rows], np.float32)
    self.dates = [r['date'] for r in rows]
    self.length = length
    self.rng = np.random.default_rng(seed)
    self.t = 0
    self.i = 0
    self.done = True

  @property
  def obs_space(self):
    return {
        'vector': elements.Space(np.float32, (len(self.FEATS),)),
        'reward': elements.Space(np.float32),
        'is_first': elements.Space(bool),
        'is_last': elements.Space(bool),
        'is_terminal': elements.Space(bool),
    }

  @property
  def act_space(self):
    return {
        'reset': elements.Space(bool),
        'act_disc': elements.Space(np.int32, (), 0, 3),
    }

  def step(self, action):
    if action['reset'] or self.done:
      self.i = int(self.rng.integers(0, len(self.feats) - self.length - 1))
      self.t = 0
      self.done = False
      return self._obs(0.0, is_first=True)
    pos = float(action['act_disc']) / 2.0
    rew = pos * self.nextret[self.i]
    self.i += 1
    self.t += 1
    self.done = self.t >= self.length or self.i >= len(self.feats) - 1
    return self._obs(rew, is_last=self.done, is_terminal=self.done)

  def _obs(self, reward, is_first=False, is_last=False, is_terminal=False):
    return dict(
        vector=self.feats[self.i].astype(np.float32),
        reward=np.float32(reward * 100.0),
        is_first=is_first,
        is_last=is_last,
        is_terminal=is_terminal,
    )