# 环境 / 依赖 / 定时任务的配置说明

本文件把本机的非代码配置都摊开写清楚：为什么这么装、装在哪儿、怎么重建。
**GPU 相关（llama.cpp 的 CUDA/MUSA 两份构建、DreamerV3 的 jax 环境）不在这里，见对应文档：**

- `docs/musa-s80.md` — MTT S80（MUSA 4.3.0 + torch_musa + llama.cpp MUSA 后端），含 6 个坑
- `docs/llama-cuda.md` — GTX 1050 Ti 上自编 llama.cpp（sm_61）
- `docs/worldmodel.md` — DreamerV3 环境（jax 0.4.33 + jax-cuda12-plugin + cudnn）

## 硬件事实（本机）

| 项 | 值 |
|---|---|
| 卡 1 | GTX 1050 Ti，4096 MiB，compute capability 6.1（sm_61） |
| 卡 2 | MTT S80，16384 MiB，CC 2.1（MUSA，见 docs/musa-s80.md） |
| 显存冲突 | 1050 Ti 上 llama-server 常驻 3.6 GB，DreamerV3 训练要 4 GB → **互斥**；`tools/wm_nightly.sh` 训练前 stop llama-server、训练完 start |
| 4 GB 能放什么 | ≤4B 的 Q4 量化。本机用 qwen3:4b（Q4_K_M 2.5 GB） |

## Python 环境

```bash
# 1) 仓库 venv（主流程用）
cd ~/China_stock_regression_check
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
# 注意：akshare 只装在系统 python（1.20.74），仓库 venv 里没装（见 requirements.txt 无 akshare）
python3 -c "import akshare; print(akshare.__version__)"

# 2) 其它 venv（都是独立的，互不共用）
~/venvs/dreamer   python 3.12，jax 0.4.33 + jax-cuda12-plugin 0.4.33 + nvidia-cudnn-cu12（世界模型）
~/venvs/musa      python 3.10（uv），torch 2.5.0 + torch_musa 2.5.0（S80）
~/venvs/comfy     ComfyUI
~/venvs/hf        huggingface-cli（hf）
~/venvs/vjepa     V-JEPA
```

## llama.cpp（CUDA，GTX 1050 Ti）

```bash
# 源码在本机 ~/llama.cpp-build/llama.cpp-master，两份 build 目录并存：
#   build/       CUDA（GGML_CUDA=ON, CMAKE_CUDA_ARCHITECTURES=61, 编译器 /usr/local/cuda-12.8/bin/nvcc）
#   build-musa/  MUSA（GGML_MUSA=ON, MUSA_ARCHITECTURES=21）→ docs/musa-s80.md
cmake -B build -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=61 -DCMAKE_BUILD_TYPE=Release
cmake --build build -j
```

**为什么不用 ollama 跑**：ollama 自带的 libggml-cuda 只编到 sm_100/sm_120，1050 Ti 是 sm_61
用不了 GPU（会纯 CPU）。所以自编。

启动方式（`deploy/qwen-llama-server.service`，用户级常驻）：
```bash
systemctl --user status qwen-llama-server
# ExecStart 直接指向 ollama 的 blob 文件，不经过 ollama 引擎
#   .../build/bin/llama-server -m /usr/share/ollama/.ollama/models/blobs/sha256-3e4cb141... \
#       -ngl 99 -c 8192 -np 4 --jinja --port 8089 --host 127.0.0.1
```
实测约 25 tok/s。`-ngl 99` 全上 GPU；`-c 8192` 上下文；`-np 4` 4 路并行。
关思考流：`--chat-template-kwargs '{"enable_thinking":false}'` + `--reasoning-format none`。

## 定时任务（用户级 systemd）

全部在 `~/.config/systemd/user/`，由 `deploy/install.sh` 安装。**装完要
`sudo loginctl enable-linger $USER`，否则注销后 timer 不跑。**

| 时间 | unit | 脚本 | 需要 GPU |
|---|---|---|---|
| 19:30 | `china-stock-screen.service` | `stock_check_main.py` / `scheduler.py`（F10 → 过滤 → 中性化 → 榜单 → 决策） | 否 |
| 19:35 | `china-notice-tag.timer` → `china-notice-tag.service` | `tools/notice_tag.py`（持仓 + 长持名单） | 是（llama-server :8089） |
| 19:50 | `china-notice-scan.timer` → `china-notice-scan.service` | `tools/notice_tag.py --all`（全市场） | 是 |
| 20:00 | `china-wm-train.timer` → `china-wm-train.service` | `tools/wm_nightly.sh`（先停 llama-server → DreamerV3 训练 → 重启） | 是（独占） |
| 20:30 | Hermes cron `china-nightly-vars`（**不在 systemd 里**） | `~/.hermes/profiles/advisor/scripts/china_nightly_vars.sh` → `tools/nightly_vars.py --llm` | 是（llama-server） |

`china-wm-train.service` 有 `After=china-notice-scan.service`，保证顺序；`TimeoutStartSec=480`
（8 小时）。`wm_nightly.sh` 里 `WM_STEPS`（默认 30000）、`WM_MAXMIN`（默认 420 分钟）可覆盖。

## Hermes cron（20:30 的 nightly_vars）

```bash
hermes gateway install        # 已装: hermes-gateway-advisor.service（systemd --user）
hermes cron status            # 应显示 Gateway is running
hermes cron list              # 0264c2d98c09  china-nightly-vars  30 20 * * 1-5  no_agent
hermes cron run 0264c2d98c09  # 手工跑一次
```

- **no_agent 模式**：脚本 stdout 原样当消息投递，空输出 = 静默
- job 的 script 写裸文件名 `china_nightly_vars.sh`（相对 `~/.hermes/profiles/advisor/scripts/`）
- 定在 20:30：19:30/19:35/19:50 的产物已落盘，20:00 的世界模型训练已结束（训练期间 llama-server 被停）
- 这个 job 的 `deliver` 是 `local`（CLI 会话没投递通道）；要发到 Telegram 得把 deliver 改成平台
- **gateway 必须常驻**，否则 cron 不触发

## 其它

- `~/.bashrc` 尾部有 `MUSA_INSTALL_PATH` / `PATH` / `LD_LIBRARY_PATH` 三行（`deploy/musa/patch_bashrc.py` 打上去的）
- `~/scripts/` 下有 MUSA 相关脚本的原始副本（`deploy/musa/` 是副本，**改了要两边同步**）
- sudo 密码不在仓库里：脚本统一读 `${SUDO_PASS:-}`，没设就交互输入
- 内核钉在 6.8.0-163-generic（GRUB_DEFAULT），驱动 3.3.0 在 7.0 编不过（见 docs/musa-s80.md）
- systemd 日志：`journalctl --user -u <unit> -f`；脚本自己的日志在 `~/.stock_screen/`