# 第三方许可与数据来源说明

本项目本身以 MIT 许可发布（见 `LICENSE`）。它依赖的第三方组件、模型与数据均按其各自的
许可使用；下面是清单和出处。**所有许可证以各项目仓库原文为准**，这里只是索引。

## Python 依赖（requirements.txt）

| 包 | 许可 | 用途 |
|---|---|---|
| pandas | BSD-3-Clause | 数据处理 |
| numpy | BSD-3-Clause | 数值 |
| requests | Apache-2.0 | HTTP |
| beautifulsoup4 | MIT | HTML 解析 |
| openpyxl | MIT | 读 xlsx |
| xlrd | BSD-3-Clause | 读 xls |
| matplotlib | PSF-based / Matplotlib License | 画图 |
| schedule | MIT | 定时 |
| chinese-calendar | MIT | 交易日历 |
| tqdm | MPL-2.0 AND MIT | 进度条 |
| rich | MIT | 终端输出 |
| akshare | MIT | 行情/公告/宏观接口 |
| efinance | MIT | 行情备选 |
| jsonpath | MIT | JSON 解析 |
| retry | Apache-2.0 | 重试 |
| colorama | BSD-3-Clause | 终端颜色 |
| Pillow | HPND | 图像 |
| lxml | BSD-3-Clause | XML/HTML 解析（bs4 后端） |

## 模型与推理框架（不随本仓库分发，需自行下载）

| 组件 | 许可 | 说明 |
|---|---|---|
| llama.cpp（`ggml-org/llama.cpp`） | MIT | 本机自编 CUDA（sm_61）/ MUSA（CC 2.1）两份，见 `~/llama.cpp-build` |
| DreamerV3（`danijar/dreamerv3`） | MIT | 世界模型训练，clone 到 `~/dreamerv3`（commit e01491f） |
| Qwen3-4B / Qwen3-14B | Apache-2.0 | 公告打标兜底、变量抽取；ollama 分发为 GGUF，许可随上游 |
| Qwen3.5 系列（`unsloth/*-GGUF`） | Apache-2.0 | README 显存对照表里列的各档；量化由 unsloth 发布 |
| Qwen2-VL-7B-Instruct（`lmstudio-community/...-GGUF`） | Apache-2.0 | 在 MTT S80 上跑的 VLM |
| bge-m3 | MIT | 知识库 embedding（ollama 分发） |
| qwen3-embedding:0.6b | Apache-2.0 | 知识库 embedding（ollama 分发） |
| jax / jax-cuda12-plugin / nvidia-cudnn-cu12 | Apache-2.0 / NVIDIA 许可 | DreamerV3 依赖，装于 `~/venvs/dreamer` |

注意：**Qwen 系列模型本体是 Apache-2.0，但 ollama 上的 tag 可能有自己的打包/命名**；
如果对外分发模型文件，请回 `huggingface.co/Qwen/*` 核对上游许可与 NOTICE。

## 数据来源（版权归原网站，按各站条款使用）

| 来源 | 用途 |
|---|---|
| 新浪财经 `Market_Center` 快照 | 全市场 PB / 市值 / 换手（`data/snapshots/`） |
| 新浪/腾讯行情 | 实时价、指数 |
| 新浪 `stock_zh_a_hist_sina`（akshare） | 日线回测 |
| 百度股市通（经 akshare） | 历史 PB 回填 |
| 搜狐 F10 | 财务字段 |
| 东方财富 公告（经 akshare） | 公告打标（`data/notice_tags/`） |
| akshare 宏观接口 | LPR / 社融 / 汇率 / 利差 |

数据来自公开接口，**按各站使用条款仅供个人研究学习**；本仓库里提交的快照（`data/snapshots/`、
`data/turnover/`、`data/notice_tags/`、`Summary_Data/`）是这些接口的派生结果，任何人再分发请自行
确认来源站点的条款。

## 免责

本项目仅供学习与个人研究，不构成任何交易指导（详见 README 开头）。