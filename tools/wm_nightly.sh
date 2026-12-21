#!/bin/bash
# 夜间 DreamerV3 训练（世界模型，日频指数仓位）。
# 19:35/19:50 的公告打标跑完后启动；4GB 显存与 llama-server 互斥，先停后启。
set -u

LOG=/home/ubuntu/.stock_screen/wm.log
REPO=/home/ubuntu/China_stock_regression_check
PY=/home/ubuntu/venvs/dreamer/bin/python
TRAIN=/home/ubuntu/dreamerv3
STEPS=${WM_STEPS:-30000}
LOGDIR=/home/ubuntu/dwlog/stock_night
MAXMIN=${WM_MAXMIN:-420}   # 单次最长训练分钟数，超时 kill 避免拖到天亮

log() { echo "$(date '+%F %T') $*" >> "$LOG"; }

log "=== 开始"
python3 "$REPO/tools/wm_features.py" >> "$LOG" 2>&1 || { log "特征生成失败，退出"; exit 1; }

systemctl --user stop qwen-llama-server.service
sleep 3
( cd "$TRAIN" && timeout $((MAXMIN * 60)) "$PY" -m dreamerv3.main \
    --configs size1m --task stock_train \
    --logdir "$LOGDIR" \
    --run.steps "$STEPS" --run.envs 4 --run.train_ratio 8 \
    --run.report_every 500 --run.save_every 5000 --run.log_every 500 \
    >> "$LOG" 2>&1 )
rc=$?
log "训练结束 rc=$rc"
systemctl --user start qwen-llama-server.service
log "=== 完成 llama-server 已恢复"
exit 0