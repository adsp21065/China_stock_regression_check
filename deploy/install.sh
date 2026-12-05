#!/usr/bin/env bash
# 安装并启用交易日晚上定时选股（用户级 systemd，无需 root）
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
LOG_DIR="$HOME/.stock_screen"

echo "仓库: $REPO"
mkdir -p "$UNIT_DIR" "$LOG_DIR"

# 依赖
if [ ! -x "$REPO/.venv/bin/python" ]; then
    echo "创建 venv..."
    python3 -m venv "$REPO/.venv"
fi
"$REPO/.venv/bin/pip" install -q -r "$REPO/requirements.txt"

# 首次运行需要清单
for f in Shenzhen_stock_list.xlsx Shanghai_stock_list.xls; do
    [ -f "$REPO/$f" ] || echo "[WARN] 缺少清单文件 $f，运行前请放入仓库根目录"
done

# 单元文件把 %h 换成真实家目录，systemd 用户实例本身支持 %h，
# 但先展开便于排查
sed "s#%h#$HOME#g" "$REPO/deploy/china-stock-screen.service" \
    > "$UNIT_DIR/china-stock-screen.service"

systemctl --user daemon-reload
systemctl --user enable --now china-stock-screen.service

echo
systemctl --user --no-pager status china-stock-screen.service | head -12
echo
echo "日志: $LOG_DIR/scheduler.log"
echo "常用命令："
echo "  systemctl --user status  china-stock-screen"
echo "  systemctl --user restart china-stock-screen"
echo "  systemctl --user stop    china-stock-screen"
echo "  journalctl --user -u china-stock-screen -f"
echo
echo "保持登录后常驻（否则注销即停）： sudo loginctl enable-linger $USER"