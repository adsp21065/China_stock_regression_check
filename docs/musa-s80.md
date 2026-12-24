# MTT S80（摩尔线程）— MUSA 4.3.0 + torch_musa 2.5.0

状态（2026-12-23 实测）：**8/8 验证全过**。来源：`~/musa_test/README.md`，脚本已一并收进
`deploy/musa/`。

| 项 | 值 |
|---|---|
| 卡 | MTT S80，PCI 05:00.0，16GB，CC 2.1（春晓），32 SM，PCIe x4 |
| 内核 | **6.8.0-163-generic**（7.0.0-44 编不过驱动，GRUB_DEFAULT 已钉 6.8） |
| 驱动 | musa 3.3.0-server（/dev/mtgpu.0，mtgpu.ko） |
| SDK | /usr/local/musa → musa-4.3.0 |
| muDNN | 3.1.0（CC2.1）装在 /usr/local/musa/lib |
| MTML | 2.2.0 |
| torch | 2.5.0（cp310，torch_musa 官方 S80 wheel） |
| torch_musa | 2.5.0+0dbf6f1 |
| venv | `~/venvs/musa`（CPython 3.10.22 via uv） |

## 怎么用

```bash
sg render -c '/home/ubuntu/scripts/musa_py.sh your_script.py'
# 或 deploy/musa/musa_py.sh 的副本
```

`musa_py.sh` 会设置 PATH/LD_LIBRARY_PATH、清掉 PYTHONPATH、cd /tmp（torch_musa 要求在
site-packages 之外 import）。**必须 `sg render`**（或重新登录 SSH）：ubuntu 用户已在
render 组但当前 shell 的会话还拿着旧的组身份。

或者新开一个 terminal 直接：

```bash
source ~/.bashrc        # 已含 MUSA_INSTALL_PATH / PATH / LD_LIBRARY_PATH
~/venvs/musa/bin/python /path/to/script.py    # 记得 cd /tmp 且 unset PYTHONPATH
```

## 装的时候踩的 6 个坑（重装照做）

1. **内核 7.0 编译不过**：驱动 3.3.0 的 dkms 在 7.0.0-44 有 111 处 API 不兼容
   （DRM_DEV_DEBUG 移除、atomic_async_check 签名变、mempool_t 冲突…）。
   降到 6.8.0-163 后只剩 2 处（都是 `pci_resize_resource` 多了第 4 个参数）。
   改动：`/usr/src/mtgpu-3.0.0/src/common/os-interface.c` 里那个调用补 `, 0`；
   `/var/lib/dpkg/info/musa.postinst` 开头加 7.0 内核 `exit 0` 跳过（备份 `.bak`）；
   `GRUB_DEFAULT` 钉到 `gnulinux-advanced-…>gnulinux-6.8.0-163-generic-advanced-…`。
2. **`mthreads-gmi` 报 failed to initialize mtml** → 缺 MTML，装 SDK 里的
   `mtml_2.2.0-linux-R_amd64.deb`。
3. **还是这个错** → `strace` 抓到 `/dev/dri/renderD128` EACCES。ubuntu 不在 `render` 组。
   `usermod -aG render,video ubuntu`，然后 `sg render -c ...` 或重新登录。
4. **mcc 编译找不到 musa_runtime.h / 链接缺符号**：
   必须 `mcc -O2 -mtgpu -o out src.cu -L/usr/local/musa/lib -lmusart`
   （`-mtgpu` 才走 MTGPU 工具链；`--offload-arch=musa_21` 会报 unsupported CUDA arch）。
5. **torch_musa 版本选择**：S80 支持线止于 MUSA 4.3.0，所以只能用
   `MooreThreads/torch_musa` **v2.5.0**（2.7+ 要 SDK 4.3.2/5.1/5.2）。
   对应 release 资产 `S80-v2.5.0-4.2.0.tar.gz`（内含 cp310 的 torch + torch_musa 两个 whl）。
   - GitHub 直连 60KB/s，`https://gh-proxy.com/https://github.com/...` 340KB/s
   - **gh-proxy 不支持 -C 续传**（重复追加文件变大），要整包重下并核对字节数 254835380
   - whl 是 cp310，系统 py3.12 → `uv python install 3.10` 建 `~/venvs/musa`
6. **符号 ABI 漂移**（wheel 按 SDK 4.2 编，现装 4.3）：
   - `libmupti.so.0.9` → 软链到 `libmupti.so.1.0`
   - `libmusolver.so.1.3.0` 已被 musolver 4.3 改名：旧名 `musolverSgetrf`（无 `Dn` 中缀）
     缺 20 个符号。解决：生成 `extern "C"` 的 shim（`gen_musolver_shim.py` 从 musolverDn.h
     自动解析签名），编译成 `-Wl,-soname,libmusolver.so.1.3.0` 的 .so 放到
     `/usr/local/musa/lib/libmusolver.so.1.3.0`（替换掉原来的软链）。不再需要 LD_PRELOAD。
   - 还要 `apt install libopenblas0`、venv 里装 `setuptools` 和 `numpy<2`（torch 2.5 要求）。

## 已知短板（CC 2.1）

- **bf16 完全不支持**（muDNN `unary_kern_gen.muh:582 err 98 invalid device function`）。
  LLM 权重里如果混了 bf16，要 `TORCH_USE_MUSA_DOUBLE_CAST` 或统一 fp16/fp32。
- **fp16 conv2d 只在 channels=256 时通过**，其他 channel 数报 `NOT_SUPPORTED`。
  fp32 conv2d 正常。（对 CNN 有影响，对 LLM/transformer 无影响）
- Flash attention 走 fallback（warning: Flash attention only supports mp >= 2.2）
- SDPA fp32/fp16、LayerNorm、softmax、GELU、embedding、index_select、autograd 都正常

## 实测性能（S80）

| 项 | 值 |
|---|---|
| SGEMM 4096³ (muBLAS) | **6.69 TFLOPS** |
| torch fp32 matmul 2048³ | 5.3 TFLOPS |
| 带宽 (kaxpy) | 367 GB/s（理论 448） |
| transformer block fwd (B2 T256 D512 fp16) | 1.45 ms |
| 数值 | fp32 block vs CPU max_abs 1.9e-6 |

## llama.cpp MUSA 后端（已在 S80 上跑通 Qwen2-VL-7B）

```bash
# 构建
cd ~/llama.cpp-build/llama.cpp-master
cmake -B build-musa -DGGML_MUSA=ON -DMUSA_ARCHITECTURES=21 -DCMAKE_BUILD_TYPE=Release
cmake --build build-musa -j
# 验证
build-musa/bin/llama-server --list-devices
#   Available devices:
#     MUSA0: MTT S80 (16297 MiB, 3014 MiB free)
```

`--list-devices` 的 MUSA0 是 16.3 GB（16384 MiB 粒度）；`MUSA_ARCHITECTURES=21` 对应
MTT S70/S80/S3000（`ggml-musa/CMakeLists.txt` 里标注 21 已 deprecated 但可用）。

启动脚本 `deploy/musa/start_vlm_server.sh`，systemd 单元 `deploy/musa/vlm-server.service`
（用户级，需自行拷到 `~/.config/systemd/user/` 并 enable）。

```bash
# 当前在跑：Qwen2-VL-7B-Instruct GGUF（-ngl 99 -t 8 -c 4096，端口 8092）
curl -s http://127.0.0.1:8092/health     # {"status":"ok"}
```

远程调用看 `deploy/musa/call_vlm_remote.sh`（HTTP，无鉴权，仅内网；主机 `10.102.12.25:8092`）。

## 文件位置（本机）

- `~/musa_test/` — `vadd.cu`、`mublas_sgemm.cu`、`torch_sanity.py`、`which_op.py/which_op2.py`、
  `block_test.py`、`verify_torch_musa.py`（8 项验收）、`gen_musolver_shim.py`、`musolver_shim.c`
- `deploy/musa/` — `musa_py.sh`、`musa_env.sh`、`start_vlm_server.sh`、`call_vlm_remote.sh`、
  `postboot_mt_check.sh`、`stop_dm_for_s80.sh`、`persist_no_gdm.sh`、`reload_mtgpu.sh`、
  `patch_bashrc.py`、`vlm-server.service`（**都是本机 `~/scripts/` 的副本，改了请两边同步**）
- `~/musa_sdk_430/` — SDK 解压目录（driver/MTML/muDNN/toolkit）
- `~/torch_musa_dl/` — wheel 下载缓存

## 没做

- **PCIe x4 → x16**（要改 BIOS）。改完 `lspci -vv -s 05:00.0 | grep LnkSta` 确认，
  然后重测带宽（现在 367 GB/s 是 x4 限死的吗？S80 的 448GB/s 是显存带宽不是 PCIe，
  所以只影响 host↔device 拷贝，不影响算力）
- S80 上 llama.cpp 没跑过 token/s 对比；ollama 在 S80 上未验证