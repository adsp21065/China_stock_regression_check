# China_stock_regression_check

A 股低 PB 量化筛选 + 虚拟盘记账 + 公告风险打标 + 世界模型训练的个人工具集。

**定位先说清楚**：输出的是「候选名单 + 风险标记 + 虚拟盘提示」，不是策略。规则未做过完整回测的部分会在下文标注。所有数值都来自接口，不做手工捏造。

## 装什么、跑什么

```shell
pip install -r requirements.txt
# 系统 Python 是 PEP 668 保护的话先建 venv
python3 -m venv .venv && source .venv/bin/activate
bash deploy/install.sh        # 装用户级 systemd（不需要 root）
sudo loginctl enable-linger $USER   # 注销后还要继续跑就加这句
```

## 流水线（每晚交易日）

| 时间 | unit | 干什么 |
|---|---|---|
| 19:30 | `china-stock-screen.service` | F10 抓取 → 过滤 → 中性化 → top 榜 → 决策记账 |
| 19:35 | `china-notice-tag.timer` | 持仓 + 长持观察名单的公告打标（规则 + 本地 LLM） |
| 19:50 | `china-notice-scan.timer` | 全市场公告风险扫描（当天） |
| 20:00 | `china-wm-train.timer` | DreamerV3 世界模型训练（占用 GPU，先停 llama-server） |
| 20:30 | Hermes cron `china-nightly-vars` | `tools/nightly_vars.py --llm` 汇总当晚变量 → `data/nightly_vars/YYYY-MM-DD.json` |

`qwen-llama-server.service` 是常驻的 llama.cpp 服务（127.0.0.1:8089），给 19:35/19:50 两条打标用；20:00 训练前 `tools/wm_nightly.sh` 会自动 stop，训练完 start。

所有 unit 都是**用户级**（`~/.config/systemd/user/`），日志在 `~/.stock_screen/`。

```shell
systemctl --user status  china-stock-screen
systemctl --user list-timers | grep china
journalctl --user -u china-stock-screen -f
python scheduler.py --dry-run     # 今天该不该跑
python scheduler.py --once        # 立刻跑一次
```

## 主流程代码

```
stock_check_main.py        主入口（旧路径，F10 抓取 + combin）
scheduler.py               交易日判断 + 锁 + 定时
config.ini                 全部开关（过滤 / 因子 / 决策 / 行情源）
src/
  check_f10.py             搜狐 F10 抓取与解析（LABEL_PARSE 可回退旧路径）
  sina_snapshot.py         新浪 Market_Center 全市场快照（PB / PE / 市值）
  quote_source.py          行情源：tencent（默认）/ sina / efinance
  screen.py                快照 → 过滤 → 中性化 → 排序（value_screen.csv）
  stock_filter.py          剔除 ST、低成交额、高换手
  profit_factor.py         复合因子 score = (1-w)·z(BP) + w·z(ROE)
  sentiment_factor.py      换手拥挤度惩罚（默认 0 关闭）
  decide.py                规则引擎：买 / 卖 / 止损 8% / 止盈 50%
  risk_flags.py            买入理由里的 ⚠ 标记（EPS 为负、ROE 为负）
  snap_history.py          读自建快照库算自身 PB 分位
  turnover_log.py          换手率日频归档
tools/                     不在主链上的分析/维护脚本（见下）
```

### 选股口径

- 原始分数是 `1/PB`，但**单看 1/PB 会让榜被"越亏越便宜"的票占满**，所以加了 ROE 因子：
  `score = (1-ROE_WEIGHT)·z(BP) + ROE_WEIGHT·z(ROE)`，默认 `ROE_WEIGHT=0.35`，
  BP 与 ROE 各自在「板块 × 市值桶」内做 Z-score 中性化。`ROE_WEIGHT=0` 退化为纯 BP。
- `NEUTRALIZE=true`（默认开）按板块 + 市值分桶中性化，否则榜单被重资产垄断。
- `SENTIMENT_PENALTY`（默认 0 = 关）：换手率自身 250 日分位 >95% 后 20 日收益转负，
  只罚尾部。开启前要先跑 `tools/backfill_turnover.py`。
- F10 是半年报口径，ROE 年化 ×2 后再用。

### 决策规则（`config.ini [decide_configure]`）

| 项 | 默认 | 含义 |
|---|---|---|
| `BUY_TOP_N` | 20 | 进前 20 且未持有、现金够才买 |
| `POSITION_PCT` | 10 | 单票仓位上限 % |
| `SELL_DROP_BELOW` | 50 | 跌出前 50 → 提示（不硬卖） |
| `STOP_LOSS_PCT` | 8 | 浮亏 ≥8% → 硬卖 |
| `TAKE_PROFIT_PCT` | 50 | 浮盈 ≥50% → 硬卖 |
| `MAX_POSITIONS` | 10 | 最多 10 只 |

持仓账本 `data/positions.json`（code → buy_price/buy_date/shares + history）。
注意：**清仓后立刻再跑 decide 会马上买回**，想真空仓得关 `ENABLED` 或把 `CASH=0`。

## 数据目录

```
data/snapshots/        全市场 PB 快照 1792 个交易日的 csv.gz（2022-01 起，回填）
data/turnover/         逐只股票换手率日频 5324 个 csv.gz（换手因子用）
data/positions.json    虚拟盘持仓 + 成交流水
data/track_manual.json 实盘持仓与人工计划（只读，不参与 decide）
data/long_term_watch.json 长持观察名单 27 只（7 年 ROE、股息率、250 日分位）
data/notice_tags/      公告打标结果 all_YYYYMMDD.json / watch_*.json
data/worldmodel/       daily.csv — 世界模型日频特征表（14 维 + next_ret）
Summary_Data/<date>/   value_summary_*.csv（原始 1/PB）、value_screen.csv（过滤后）
```

## 工具脚本（tools/）

| 脚本 | 用途 |
|---|---|
| `backfill_pb.py` | 回填历史全市场 PB 快照 |
| `backfill_turnover.py` | 回填历史换手率 |
| `backtest.py` | 回测 v1（反例：用收盘价成交，高估约 22 个点） |
| `backtest2.py` | 回测 v2（**正解**：次日开盘成交 + 流动性过滤 + 涨停不追 + regime 分段） |
| `daily_report.py` | 当日榜报（只读，不改 positions.json） |
| `market_sentiment.py` | 市场情绪读数（涨跌家数 / 涨跌停 / 量能 / PB 水位） |
| `regime_probe.py` | 市场水位探针：全市场 PB 中位 + 该中位在自身 250 日分位 |
| `notice_tag.py` | 公告事件打标（规则层 + 本地 LLM 兜底） |
| `wm_features.py` | 生成 `data/worldmodel/daily.csv` |
| `wm_stock_env.py` | DreamerV3 的 StockEnv（14 维 → 仓位 0/半/满） |
| `wm_nightly.sh` | 夜间训练封装（停 llama-server → 训练 → 起 llama-server） |
| `repair_found_cols.py` | 修沪市 F10 整行错位（ROE 恒空的老问题） |
| `nightly_vars.py` | 每晚变量汇总（只读）：水位/指数/涨跌/虚拟盘/公告统计/事件向量/宏观，写 `data/nightly_vars/YYYY-MM-DD.json`；`--llm` 让本地 qwen3:4b 补 watch/note；**数值一律代码算** |

回测口径提醒：`backtest2.py` 才是正解（榜单收盘才算得出来，只能次日开盘下单）。
`PB 250 日分位 <10%` 这一段：60 日均值 +6.62% / 胜率 55%，基准 +1.44%（无回测支撑的部分会另标）。
**单边下跌才致命**：胜率 25% 那套是 17 次止盈对 51 次止损撑起来的。
已知未解决：无历史 ST 名单、无历史股本、ROE 用当期值。

## 装了的模型

### 本地 LLM（本项目实际在用）

| 模型 | 位置 | 用途 / 状态 |
|---|---|---|
| **qwen3:4b** (Q4_K_M, 2.5 GB) | `~/.ollama/models/blobs/` | 公告打标的模糊条兜底，跑在 **llama.cpp 自build `llama-server` 127.0.0.1:8089**。`-ngl 99 -c 8192 -np 4`，-ngl 99 全上 GPU，约 25 tok/s |

为什么不用 ollama 跑：**GTX 1050 Ti 是 sm_61，ollama 自带的 libggml-cuda 只编到 sm_100/sm_120**，所以自己编了 CUDA 版 llama.cpp（`~/llama.cpp-build/llama.cpp-master/build/bin/`，含 `libggml-cuda.so`）。

打标口径（写在 `tools/notice_tag.py` 头注释里）：
- 两层：①关键词规则命中即定 event（19 条规则，快、可解释）；②只把模糊条送 LLM
- 走 `/v1/completions` prompt 续写而不是 chat（qwen3:4b 思考流太长，60 → 870 token）
- 一次请求约 70 token ≈ 0.62 s/条
- `NOISE_TYPES` 里的纯程序性公告（章程、议事规则、审计报告…）不送模型

### ollama 里装了但本项目没在用的

| 模型 | 大小 | 备注 |
|---|---|---|
| qwen3:14b | 9.3 GB | 4 GB 显存装不下，要 CPU 跑；本项目未用 |
| qwen3-embedding:0.6b | 639 MB | 给知识库 MCP 用的 |
| bge-m3 | 1.2 GB | 给知识库 MCP 用的（1024 维） |

### 世界模型（DreamerV3）

- 代码在 `~/dreamerv3`（官方 JAX 实现，`embodied/envs/stock.py` 注册了 `task=stock`）
- venv `~/venvs/dreamer`（3.5 GB，jax 0.4.33 + jax-cuda12-plugin 0.4.33 + **nvidia-cudnn-cu12**，缺 cudnn 会报 DNN init failed）
- 环境：`data/worldmodel/daily.csv`，**14 维特征**，前 9 维是指数（ret1、ret1_sz、ret5、ret20、vol20、amt_ratio、dd、up、above_ma60），后 5 维是货币（fx_level、fx_chg20、fx_pct250、spread_cn_us、spread_chg20）；动作是 3 档仓位（0 / 半 / 满）；奖励 = 仓位 × 次日收益（百分点）
- 特征只用当日及以前信息（fx_level 按当日中间价 as-of 对齐，next_ret = 次日 ret1）
- 日志 `~/dwlog/stock_night`，`wm_nightly.sh` 由 `china-wm-train.timer` 每工作日 20:00 触发
- **它现在没有超额收益**：30000 步那次 episode 均值 4.45 vs "一直满仓" 5.93；2026 段满仓 -9.35%。样本只有 1229 天 / 116 局，未做 2026 样本外。
- 没有「预测美元汇率」这种能力——它输出的是仓位，不是价格预测

## Hermes 接入（每晚自动收集 → 小模型抽变量）

```shell
# 1) Hermes gateway（cron 调度器）—— 必须常驻，否则 cron 不会触发
hermes gateway install            # 已装: hermes-gateway-advisor.service，~/.config/systemd/user/
hermes cron status                # 应显示 "Gateway is running"

# 2) 每晚 20:30 的 job（no_agent 模式：脚本 stdout 原样当消息）
hermes cron list
#   0264c2d98c09  china-nightly-vars  30 20 * * 1-5  no-agent  script=china_nightly_vars.sh
hermes cron run 0264c2d98c09      # 手动触发
hermes cron runs 0264c2d98c09     # 看执行记录
```

脚本在 `~/.hermes/profiles/advisor/scripts/china_nightly_vars.sh`，内容就是
`python3 tools/nightly_vars.py "$(date +%F)" --llm`（周末直接 exit 0 静默）。

产出 `data/nightly_vars/YYYY-MM-DD.json`，两个层：

| 字段 | 谁算 | 内容 |
|---|---|---|
| `vars{}` | **Python** | `pb_median` `pb_pct250` `stance` `breadth_up_pct` `portfolio_pnl_pct` `portfolio_worst` `usdcny_mid` `cn10y` `us10y` `spread_cn_us` `notice_high` `notice_mid` `event_bearish` `event_bullish` |
| `llm{}` | **qwen3:4b (8089)** | `watch`（最多 3 条要盯的风险点）+ `note`（一句总结） |

分工原则：**数字必须代码算**（4B 模型实测会串列：把 spread 抄成 cn10y、把 high_risk_notice 抄成股票代码），
模型只做「从摘要里挑风险点 + 写一句人话」。模型不在（8089 挂了 / 正在训练）时 `llm` 为 null，其余照常。

`stance` 是规则不是模型：`pb_pct250<10→1，<30→0.5，其余 0`。
`event_bearish/bullish` 来自 19:35/19:50 那步已经打好的 event/sign 聚合，**不重复调 LLM**。

投递：本机 CLI 会话下 cron 是 local-only（输出存在 `~/.hermes/profiles/advisor/cron/output/<job_id>/`）。
要看推送需要把 job 的 deliver 改成 `telegram` 等已接的网关平台。

## 已知坑（改代码前先看）

- 东财 push2 在部分网络不可达（TLS 到证书即 reset）；新浪快照 HTTP 可用
- 新浪快照 **`trade`/`amount` 在盘前全是 0**，只有 `pb` 盘前有效
- 历史 PB 分位必须**先过滤 n ≥ 2000 再算**（4.4% vs 8.6% 的差别）；样本 <10 个点降级
- 停牌股拿不到价时保守不动，不按虚价卖
- 涨跌停会让回测价格失真；政策一纸文件会重定价
- `chinese_calendar` 只覆盖 2004–2027，2027 之后回退成普通工作日判断
- **`data/notice_tags/` 和 `data/turnover/` 是被改动频繁的目录**，commit 时要留意别把临时 json 一起带上

## 边界

- 不碰：个股基本面深研（读财报原文）、宏观择时、期货外汇
- 建议只当「提示」，不是指令；虚拟盘记账 ≠ 实盘