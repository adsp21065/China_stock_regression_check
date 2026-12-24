# GTX 1050 Ti（CUDA, sm_61）— 自己编 llama.cpp

**为什么不用 ollama 跑**：ollama 自带的 `libggml-cuda` 只编到 sm_100 / sm_120，1050 Ti 是
**sm_61**，用不了 GPU（会静默掉回 CPU，速度差几倍）。所以自己编。

## 事实

| 项 | 值 |
|---|---|
| 卡 | GTX 1050 Ti，4096 MiB，compute cap 6.1（sm_61），4 GB |
| CUDA | /usr/local/cuda-12.8/bin/nvcc |
| 源码 | `~/llama.cpp-build/llama.cpp-master` |
| 构建目录 | `build/`（CUDA）、`build-musa/`（S80，见 docs/musa-s80.md） |
| 二进制 | `build/bin/llama-server`（含 `libggml-cuda.so`） |

## 构建

```bash
cd ~/llama.cpp-build/llama.cpp-master
cmake -B build -DGGML_CUDA=ON -DCMAKE_CUDA_ARCHITECTURES=61 -DCMAKE_BUILD_TYPE=Release \
      -DCMAKE_CUDA_COMPILER=/usr/local/cuda-12.8/bin/nvcc -DGGML_NATIVE=OFF
cmake --build build -j
```

`GGML_NATIVE=OFF` 是 CMakeCache 里的现状；`CMAKE_BUILD_TYPE=Release`。

## 跑

```bash
build/bin/llama-server \
  -m /usr/share/ollama/.ollama/models/blobs/sha256-3e4cb14174460404e7a233e531675303b2fbf7749c02f91864fe311ab6344e4f \
  -ngl 99 -c 8192 -np 4 --jinja --port 8089 --host 127.0.0.1
```

- `-ngl 99` 全上 GPU；`-c 8192` 上下文；`-np 4` 4 路并行
- 实测 **约 25 tok/s**（qwen3:4b Q4_K_M 2.5 GB，常驻占 3667 MiB）
- `--jinja` 用模型自带 chat template；关思考流要
  `--chat-template-kwargs '{"enable_thinking":false}'` + `--reasoning-format none`
- systemd 单元：`deploy/qwen-llama-server.service`（用户级常驻，Restart=on-failure）

## 4 GB 的容量现实

- 只能放 **≤4B 的 Q4**。本机 qwen3:4b（2.5 GB）刚好；qwen3:14b（9.3 GB）要 CPU 跑。
- 榜单对照表见 README「四张卡能跑什么」。
- 与 DreamerV3 训练**互斥**（训练要 4 GB）：`tools/wm_nightly.sh` 训练前 stop、训练完 start。

## 坑

- ollama CLI 在 1050 Ti 上不能用（libggml-cuda 无 sm_61）；只用它 `pull` 下来的 blob 文件
- `llama-embedding -o` 报 invalid argument
- 4 GB 卡上 `-c 8192 -np 4` 已是上限，开大要 OOM