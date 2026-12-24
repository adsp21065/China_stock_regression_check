#!/bin/bash
# 远程调用 S80 上的 Qwen2-VL-7B 识图服务
# 用法: call_vlm_remote.sh <图片> [问题]
# 依赖: 本机可访问 10.102.12.25:8092 (HTTP, 无鉴权, 仅内网)
IMG="${1:?用法: $0 <图片路径> [问题]}"
PROMPT="${2:-这张图里有什么？请用中文回答。}"
HOST=10.102.12.25:8092

if [[ ! -f "$IMG" ]]; then echo "图片不存在: $IMG" >&2; exit 1; fi

python3 - "$IMG" "$PROMPT" "$HOST" <<'PY'
import base64, json, sys, urllib.request, time
img, prompt, host = sys.argv[1], sys.argv[2], sys.argv[3]
b64 = base64.b64encode(open(img, 'rb').read()).decode()
ext = img.rsplit('.', 1)[-1].lower()
mime = {'jpg': 'jpeg', 'jpeg': 'jpeg', 'png': 'png', 'webp': 'webp'}.get(ext, 'png')
req = {
    'messages': [{'role': 'user', 'content': [
        {'type': 'image_url', 'image_url': {'url': f'data:image/{mime};base64,{b64}'}},
        {'type': 'text', 'text': prompt},
    ]}],
    'max_tokens': 512,
    'temperature': 0.1,
}
t0 = time.time()
r = urllib.request.urlopen(urllib.request.Request(
    f'http://{host}/v1/chat/completions',
    data=json.dumps(req).encode(),
    headers={'Content-Type': 'application/json'}), timeout=900)
d = json.load(r)
print(f'[{time.time()-t0:.1f}s] ' + d['choices'][0]['message']['content'])
PY