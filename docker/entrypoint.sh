#!/bin/sh
# 容器入口：统一处理配置初始化与子命令分发。
#
# 用法：
#   docker run ... xixunyun webui        # 管理台（默认）
#   docker run ... xixunyun scheduler    # 常驻调度器
#   docker run ... xixunyun sign         # 手动签到一次
#   docker run ... xixunyun cleanup      # 清理历史产物
#
# 说明：配置文件不存在时从模板复制一份到挂载目录，方便首次部署；
# 程序目录保持只读语义，所有运行产物都写在 /data。
set -eu

CONFIG="${XIXUNYUN_CONFIG_PATH:-/data/config.json}"
CONFIG_DIR="$(dirname "$CONFIG")"

# 首次启动自动初始化配置（不覆盖已有文件）。
if [ ! -f "$CONFIG" ]; then
    mkdir -p "$CONFIG_DIR"
    if [ -f /app/config/config.template.json ]; then
        cp /app/config/config.template.json "$CONFIG"
        echo "[init] 已生成初始配置: $CONFIG"
        echo "[init] 请填写 account / notification 等字段后重启容器"
    else
        echo "[init] 未找到配置模板，请手动提供 $CONFIG" >&2
        exit 1
    fi
fi

# 保留策略兜底：容器重启时顺手清理一次，避免长期运行堆积历史产物。
python /app/maintenance.py clean --config "$CONFIG" >/dev/null 2>&1 || true

COMMAND="${1:-webui}"
if [ "$#" -gt 0 ]; then
    shift
fi

case "$COMMAND" in
    webui)
        # 容器内必须监听 0.0.0.0 才能被宿主机访问；密码由环境变量或配置提供。
        exec python /app/webui.py --config "$CONFIG" --host 0.0.0.0 \
            --port "${WEBUI_PORT:-8787}" "$@"
        ;;
    scheduler)
        exec python /app/scheduler.py --config "$CONFIG" daemon "$@"
        ;;
    sign)
        exec python /app/main.py "$@"
        ;;
    status)
        exec python /app/query_status.py --config "$CONFIG" "$@"
        ;;
    report)
        exec python /app/ai_report.py --config "$CONFIG" "$@"
        ;;
    cleanup)
        exec python /app/maintenance.py clean --config "$CONFIG" "$@"
        ;;
    shell)
        exec /bin/sh
        ;;
    *)
        # 其它命令直接执行，方便排查问题（如 python -c ...）。
        exec "$COMMAND" "$@"
        ;;
esac
