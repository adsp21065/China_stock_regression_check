# DreamerV3 世界模型（决策层）

**它是什么**：DreamerV3（官方 JAX 实现，`danijar/dreamerv3`，MIT）。本仓库在
`embodied/envs/stock.py` 注册了 `task=stock` / `stock_train`，把 A 股指数日频数据变成
RL 环境：动作 = 3 档仓位（0 / 半 / 满），奖励 = 仓位 × 次日收益（百分点）。

## 环境

| 项 | 值 |
|---|---|
| 代码 | `~/dreamerv3`（commit e01491f） |
| venv | `~/venvs/dreamer`，Python 3.12.3 |
| 依赖 | jax 0.4.33、jaxlib 0.4.33、**jax-cuda12-plugin 0.4.33 + jax-cuda12-pjrt**、**nvidia-cudnn-cu12 9.29**、optax 0.2.2 |
| 必须 | 缺 `nvidia-cudnn-cu12` 会报 `DNN init failed`（实际不能只装 jax） |
| 设备 | `jax.devices()` → `[CudaDevice(id=0)]`（1050 Ti） |
| 显存 | 4 GB 卡，训练期间与 llama-server 互斥 |
| 日志 | `~/dwlog/stock_night`（另有 run1..run10、stock_t1/t2/t3、stock_fx1/fx2） |

## 特征（14 维）

`data/worldmodel/daily.csv`，1229 行 × 14 列，2021-11-25 → 2026-12-18。

- 前 9 维指数：`ret1, ret1_sz, ret5, ret20, vol20, amt_ratio, dd, up, above_ma60`
- 后 5 维货币：`fx_level, fx_chg20, fx_pct250, spread_cn_us, spread_chg20`
- 生成：`tools/wm_features.py`（T+1 的 `next_ret` = 次日 `ret1`；fx_level 用当日中间价
  **as-of 对齐**，特征只用当日及以前信息——防未来函数）
- 环境实现：`tools/wm_stock_env.py`（`FEATS` 14 维）

## 跑

```bash
cd ~/dreamerv3 && ~/venvs/dreamer/bin/python -m dreamerv3.main \
  --configs size1m --task stock_train --logdir ~/dwlog/stock_night \
  --run.steps 30000 --run.envs 4 --run.train_ratio 8 \
  --run.report_every 500 --run.save_every 5000 --run.log_every 500
```

或走定时任务：`china-wm-train.timer`（工作日 20:00）→ `tools/wm_nightly.sh`。
`wm_nightly.sh` 会先 `python3 tools/wm_features.py` 重生特征，再 stop llama-server、
`timeout $((WM_MAXMIN*60))` 限时训练（默认 420 分钟）、最后 start llama-server 并验 `/health`。

## 结果（不好看，但要说清楚）

- 30000 步那次：episode 均值 **4.45** vs 「一直满仓」**5.93**；2026 段满仓 -9.35%
- 早前 stock_night（29116 步 / 116 episode）：score 均值 2.96、中位 2.85、p10 -8.19、p90 15.28；
  满仓基线（250 天随机窗 1 万次）均值 4.73、中位 2.74、p10 -10.88、p90 21.96
- 差值 1.8 ≈ 1.5–2 个标准误（SE≈±1.1）→ **统计上分不开**
- 样本只有 1229 天 / 116 局，**未做 2026 样本外**

结论：**目前没有超额收益**；它输出的是**仓位**，不是价格预测（问它"能不能预测美元"=不能）。

## 坑

- jax 必须配 `jax-cuda12-plugin`（官方 CUDA 插件），不是老的 `jaxlib+cuda` 绑法
- 显存：4 GB 卡上训练前必须停 llama-server（`wm_nightly.sh` 已做）
- sm_61 上能跑但慢
- 采样：`--run.envs 4` + `--run.train_ratio 8`；30000 步约 3 分钟（29116 步那次 20:01:39 结束）