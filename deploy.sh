#!/usr/bin/env bash
# ============================================================
# 习讯云自动签到 · Debian 部署脚本
#
# 用法（在项目目录内，或解压分发包后执行）：
#   sudo bash deploy.sh install              安装（venv 依赖 + systemd 单元，不自动启用）
#   sudo bash deploy.sh update               更新（保留 /etc/xixunyun 配置）
#   sudo bash deploy.sh update --sync-config 更新并用包内配置覆盖 /etc 配置（自动备份旧配置）
#   sudo bash deploy.sh uninstall            卸载（保留配置）
#   sudo bash deploy.sh uninstall --purge    卸载并删除配置
#   bash deploy.sh status                    查看状态（无需 root）
# ============================================================
set -euo pipefail

APP_NAME="xixunyun"
APP_DIR="/opt/xixunyun"
CONFIG_DIR="/etc/xixunyun"
CONFIG_FILE="${CONFIG_DIR}/config.json"
BIN_PATH="/usr/local/bin/xxy"
UNIT_DIR="/etc/systemd/system"
VENV_DIR="${APP_DIR}/venv"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVICES=("xixunyun-webui.service" "xixunyun-scheduler.service")

log()  { printf '\033[1;34m[部署]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[提示]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[错误]\033[0m %s\n' "$*" >&2; exit 1; }

require_root() { [ "$(id -u)" -eq 0 ] || die "请使用 root 运行：sudo bash deploy.sh $1"; }

check_platform() {
    command -v python3 >/dev/null 2>&1 || die "未找到 python3，请先执行: apt-get install -y python3"
    log "检测到 Python $(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])')"
    python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' \
        || die "Python 版本过低，需要 3.10 及以上"
}

ensure_apt_packages() {
    # 只在缺少必要组件时安装，避免每次部署都跑 apt。
    local missing=()
    dpkg -s python3-venv >/dev/null 2>&1 || missing+=(python3-venv)
    dpkg -s python3-pip  >/dev/null 2>&1 || missing+=(python3-pip)
    if [ "${#missing[@]}" -gt 0 ]; then
        log "安装系统依赖: ${missing[*]}"
        apt-get update -qq
        DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "${missing[@]}"
    fi
}

sync_files() {
    log "同步程序文件到 ${APP_DIR}"
    mkdir -p "${APP_DIR}"
    tar -C "${SRC_DIR}" \
        --exclude='./.git' --exclude='./.github' --exclude='./.opencode' \
        --exclude='./artifacts' --exclude='./dist' --exclude='./logs' \
        --exclude='./__pycache__' --exclude='*/__pycache__' --exclude='*.pyc' \
        --exclude='*.har' --exclude='./img' \
        --exclude='./config/config.json.bak' \
        --exclude='./config/device_identity.json' \
        --exclude='./config/scheduler_state.json' \
        --exclude='./config/report_history.json' \
        -cf - . | tar -C "${APP_DIR}" -xf -
}

setup_venv() {
    if [ ! -x "${VENV_DIR}/bin/python" ]; then
        log "创建 Python 虚拟环境"
        python3 -m venv "${VENV_DIR}"
    fi
    log "安装/更新 Python 依赖（需要网络连接）"
    "${VENV_DIR}/bin/pip" install -q --upgrade pip
    "${VENV_DIR}/bin/pip" install -q -r "${APP_DIR}/requirements.txt"
}

setup_config() {
    mkdir -p "${CONFIG_DIR}"
    if [ -f "${CONFIG_FILE}" ]; then
        log "检测到已有配置，保留: ${CONFIG_FILE}"
    elif [ -f "${APP_DIR}/config/config.json" ]; then
        cp "${APP_DIR}/config/config.json" "${CONFIG_FILE}"
        log "已导入包内配置到: ${CONFIG_FILE}"
    else
        cp "${APP_DIR}/config/config.template.json" "${CONFIG_FILE}"
        log "已生成初始配置: ${CONFIG_FILE}（请填入账号信息）"
    fi
    fix_config_perms
}

fix_config_perms() {
    # 配置目录归属执行 sudo 的用户：既能直接用 xxy webui 编辑，又保持 700/600 权限。
    local owner="${SUDO_USER:-root}"
    chown -R "${owner}:${owner}" "${CONFIG_DIR}" 2>/dev/null || true
    chmod 700 "${CONFIG_DIR}"
    chmod 600 "${CONFIG_FILE}" 2>/dev/null || true
}

write_wrapper() {
    log "写入命令入口 ${BIN_PATH}"
    cat > "${BIN_PATH}" <<'WRAPPER'
#!/usr/bin/env bash
# 习讯云自动签到命令入口（由 deploy.sh 生成）
set -euo pipefail
APP_DIR="/opt/xixunyun"
export XIXUNYUN_CONFIG_PATH="${XIXUNYUN_CONFIG_PATH:-/etc/xixunyun/config.json}"
cd "${APP_DIR}"
PY="${APP_DIR}/venv/bin/python"
case "${1:-help}" in
    sign)      shift; exec "${PY}" main.py "$@" ;;
    status)    shift; exec "${PY}" query_status.py --config "${XIXUNYUN_CONFIG_PATH}" "$@" ;;
    push-test) shift; exec "${PY}" query_status.py --config "${XIXUNYUN_CONFIG_PATH}" --test-push "$@" ;;
    webui)     shift; exec "${PY}" webui.py --config "${XIXUNYUN_CONFIG_PATH}" "$@" ;;
    scheduler) shift; exec "${PY}" scheduler.py --config "${XIXUNYUN_CONFIG_PATH}" "$@" ;;
    report)    shift; exec "${PY}" ai_report.py --config "${XIXUNYUN_CONFIG_PATH}" "$@" ;;
    version)   echo "xixunyun @ ${APP_DIR}（配置: ${XIXUNYUN_CONFIG_PATH}）" ;;
    *)
        cat <<'USAGE'
习讯云自动签到 · 命令入口
  xxy sign                手动执行一次签到
  xxy status              查看签到状态（不签到）
  xxy push-test           发送测试推送
  xxy webui [--port N]    启动本地管理界面（默认 8787）
  xxy scheduler list      查看时间表（daemon / once / run --task 名称 亦可用）
  xxy report --help       AI 实习报告工具
  xxy version             显示安装信息
USAGE
        ;;
esac
WRAPPER
    chmod +x "${BIN_PATH}"
}

write_services() {
    log "写入 systemd 单元（默认不启用，按需开启）"
    cat > "${UNIT_DIR}/xixunyun-webui.service" <<'UNIT'
[Unit]
Description=XiXunYun Web Console
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/xixunyun
Environment=XIXUNYUN_CONFIG_PATH=/etc/xixunyun/config.json
ExecStart=/opt/xixunyun/venv/bin/python webui.py --host 127.0.0.1 --port 8787
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
UNIT
    cat > "${UNIT_DIR}/xixunyun-scheduler.service" <<'UNIT'
[Unit]
Description=XiXunYun Daily Scheduler
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=/opt/xixunyun
Environment=XIXUNYUN_CONFIG_PATH=/etc/xixunyun/config.json
ExecStart=/opt/xixunyun/venv/bin/python scheduler.py --config /etc/xixunyun/config.json daemon
Restart=on-failure
RestartSec=10

[Install]
WantedBy=multi-user.target
UNIT
    systemctl daemon-reload
}

restart_if_active() {
    for svc in "${SERVICES[@]}"; do
        if systemctl is-active --quiet "${svc}" 2>/dev/null; then
            log "重启服务 ${svc}"
            systemctl restart "${svc}"
        fi
    done
}

do_install() {
    require_root install
    check_platform
    ensure_apt_packages
    sync_files
    setup_venv
    setup_config
    write_wrapper
    write_services
    restart_if_active
    echo
    log "安装完成"
    cat <<'DONE'
常用操作：
  xxy sign                 手动签到
  xxy status               查看状态（不签到）
  xxy push-test            测试推送
  xxy webui                打开管理界面（http://127.0.0.1:8787）
  xxy scheduler list       查看时间表
启用常驻服务（可选）：
  systemctl enable --now xixunyun-webui.service
  systemctl enable --now xixunyun-scheduler.service
配置文件：/etc/xixunyun/config.json
DONE
}

do_update() {
    local sync_config="${1:-}"
    require_root update
    [ -d "${APP_DIR}" ] || die "尚未安装，请先执行: sudo bash deploy.sh install"
    check_platform
    sync_files
    setup_venv
    if [ "${sync_config}" = "--sync-config" ] && [ -f "${APP_DIR}/config/config.json" ]; then
        cp -f "${CONFIG_FILE}" "${CONFIG_FILE}.bak" 2>/dev/null || true
        cp -f "${APP_DIR}/config/config.json" "${CONFIG_FILE}"
        fix_config_perms
        log "已用包内配置覆盖 ${CONFIG_FILE}（旧配置备份为 config.json.bak）"
    else
        setup_config
    fi
    write_wrapper
    write_services
    restart_if_active
    log "更新完成（配置 ${CONFIG_FILE} 未改动）"
}

do_uninstall() {
    local purge="${1:-}"
    require_root uninstall
    for svc in "${SERVICES[@]}"; do
        systemctl disable --now "${svc}" >/dev/null 2>&1 || true
        rm -f "${UNIT_DIR}/${svc}"
    done
    systemctl daemon-reload 2>/dev/null || true
    rm -rf "${APP_DIR}"
    rm -f "${BIN_PATH}"
    if [ "${purge}" = "--purge" ]; then
        rm -rf "${CONFIG_DIR}"
        log "已卸载并删除配置目录 ${CONFIG_DIR}"
    else
        log "已卸载（配置保留在 ${CONFIG_DIR}；彻底删除请执行: sudo bash deploy.sh uninstall --purge）"
    fi
}

do_status() {
    echo "程序目录 : $([ -d "${APP_DIR}" ] && echo "${APP_DIR}" || echo '未安装')"
    echo "命令入口 : $([ -x "${BIN_PATH}" ] && echo "${BIN_PATH}" || echo '未安装')"
    echo "配置文件 : $([ -f "${CONFIG_FILE}" ] && echo "${CONFIG_FILE}" || echo '未生成')"
    if command -v systemctl >/dev/null 2>&1; then
        for svc in "${SERVICES[@]}"; do
            printf '服务状态 : %s -> %s\n' "${svc}" "$(systemctl is-active "${svc}" 2>/dev/null || echo inactive)"
        done
    fi
}

case "${1:-help}" in
    install)   do_install ;;
    update)    shift || true; do_update "${1:-}" ;;
    uninstall) shift || true; do_uninstall "${1:-}" ;;
    status)    do_status ;;
    *)
        cat <<'USAGE'
习讯云自动签到 · Debian 部署脚本
  sudo bash deploy.sh install              安装
  sudo bash deploy.sh update               更新（保留配置）
  sudo bash deploy.sh update --sync-config 更新并用包内配置覆盖
  sudo bash deploy.sh uninstall            卸载（保留配置）
  sudo bash deploy.sh uninstall --purge    卸载并删除配置
  bash deploy.sh status                    查看状态
USAGE
        ;;
esac
