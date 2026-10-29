#!/usr/bin/env bash
# ============================================================
# 习讯云自动签到 · Debian 部署脚本
#
# 用法（在项目目录内，或解压分发包后执行）：
#   sudo bash deploy.sh install              安装（venv 依赖 + 自动启用调度服务）
#   sudo bash deploy.sh update               更新（保留 /etc/xixunyun 配置）
#   sudo bash deploy.sh update --sync-config 更新并用包内配置覆盖 /etc 配置（自动备份旧配置）
#   sudo bash deploy.sh uninstall            卸载（保留配置）
#   sudo bash deploy.sh uninstall --purge    卸载并删除配置
#   bash deploy.sh doctor                    一键诊断「为什么没有自动签到」（无需 root）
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
CRON_FILE="/etc/cron.d/xixunyun"
LOG_FILE="/var/log/xixunyun-scheduler.log"
SCHEDULER_UNIT="xixunyun-scheduler.service"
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
    # tzdata 缺失会导致 zoneinfo 无法解析 Asia/Shanghai，调度器会算错/报错。
    dpkg -s tzdata       >/dev/null 2>&1 || missing+=(tzdata)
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
        --exclude='./data' --exclude='./output' \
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

trim_logs() {
    # 日志兜底裁剪：cron 每分钟触发会持续追加，没有 logrotate 时用小脚本控制体积。
    # 超过 5MB 只保留尾部 1MB，避免小磁盘/容器被日志撑满。
    [ -f "${LOG_FILE}" ] || return 0
    local size
    size=$(stat -c%s "${LOG_FILE}" 2>/dev/null || echo 0)
    if [ "${size}" -gt 5242880 ]; then
        if tail -c 1048576 "${LOG_FILE}" > "${LOG_FILE}.trim" 2>/dev/null; then
            mv -f "${LOG_FILE}.trim" "${LOG_FILE}"
            log "已裁剪过大日志 ${LOG_FILE}（原 ${size} 字节）"
        else
            rm -f "${LOG_FILE}.trim"
        fi
    fi
}

write_logrotate() {
    # 有 logrotate 时用标准轮转；没有时依赖 trim_logs 兜底。
    [ -d /etc/logrotate.d ] || return 0
    cat > /etc/logrotate.d/xixunyun <<'ROTATE'
# 由 deploy.sh 生成：限制调度器日志体积，避免长期运行占满磁盘。
/var/log/xixunyun-scheduler.log {
    size 5M
    rotate 3
    compress
    missingok
    notifempty
    copytruncate
}
ROTATE
    chmod 644 /etc/logrotate.d/xixunyun
}

write_wrapper() {
    log "写入命令入口 ${BIN_PATH}"
    cat > "${BIN_PATH}" <<'WRAPPER'
#!/usr/bin/env bash
# 习讯云自动签到命令入口（由 deploy.sh 生成）
set -euo pipefail
APP_DIR="/opt/xixunyun"
export XIXUNYUN_CONFIG_PATH="${XIXUNYUN_CONFIG_PATH:-/etc/xixunyun/config.json}"
# 禁止写 .pyc：容器/只读目录下不产生字节码缓存，也避免每次运行重复编译。
export PYTHONDONTWRITEBYTECODE=1
cd "${APP_DIR}"
PY="${APP_DIR}/venv/bin/python"
case "${1:-help}" in
    sign)      shift; exec "${PY}" main.py "$@" ;;
    status)    shift; exec "${PY}" query_status.py --config "${XIXUNYUN_CONFIG_PATH}" "$@" ;;
    push-test) shift; exec "${PY}" query_status.py --config "${XIXUNYUN_CONFIG_PATH}" --test-push "$@" ;;
    webui)     shift; exec "${PY}" webui.py --config "${XIXUNYUN_CONFIG_PATH}" "$@" ;;
    scheduler) shift; exec "${PY}" scheduler.py --config "${XIXUNYUN_CONFIG_PATH}" "$@" ;;
    report)    shift; exec "${PY}" ai_report.py --config "${XIXUNYUN_CONFIG_PATH}" "$@" ;;
    netcheck)  shift; exec "${PY}" netcheck.py --config "${XIXUNYUN_CONFIG_PATH}" "$@" ;;
    cleanup)   shift; exec "${PY}" maintenance.py clean --config "${XIXUNYUN_CONFIG_PATH}" "$@" ;;
    doctor)    shift; exec bash "${APP_DIR}/deploy.sh" doctor "$@" ;;
    version)   echo "xixunyun @ ${APP_DIR}（配置: ${XIXUNYUN_CONFIG_PATH}）" ;;
    *)
        cat <<'USAGE'
习讯云自动签到 · 命令入口
  xxy sign                手动执行一次签到
  xxy status              查看签到状态（不签到）
  xxy push-test           发送测试推送
  xxy webui [--port N]    启动本地管理界面（默认 8787，默认密码 admin）
  xxy scheduler list      查看时间表（daemon / once / run --task 名称 亦可用）
  xxy report --help       AI 实习报告工具
  xxy netcheck            自检出口 IP 与登录接口地域限制
  xxy cleanup             清理历史产物与超大日志（保留策略）
  xxy doctor              诊断「为什么没有自动签到」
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
# 禁止写 .pyc：避免运行期在程序目录里反复生成字节码缓存。
Environment=PYTHONDONTWRITEBYTECODE=1
Environment=PYTHONUNBUFFERED=1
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
Environment=PYTHONDONTWRITEBYTECODE=1
Environment=PYTHONUNBUFFERED=1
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

has_systemd() {
    command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]
}

enable_auto_run() {
    # 自动签到必须有一个常驻触发者：优先 systemd 常驻调度器，没有 systemd 时退回 cron。
    if has_systemd; then
        log "启用并启动自动签到服务 ${SCHEDULER_UNIT}"
        if systemctl enable --now "${SCHEDULER_UNIT}" >/dev/null 2>&1; then
            sleep 1
            if systemctl is-active --quiet "${SCHEDULER_UNIT}"; then
                log "调度器已在运行（systemd 常驻，进程内自行到点触发）"
            else
                warn "调度器已启用但未运行，请执行: bash deploy.sh doctor"
            fi
        else
            warn "systemd 启用失败，请执行: bash deploy.sh doctor 查看原因"
        fi
        return 0
    fi
    log "未检测到 systemd，改用 cron 每分钟检查（${CRON_FILE}）"
    mkdir -p /etc/cron.d
    cat > "${CRON_FILE}" <<CRON
# 习讯云自动签到：每分钟检查一次时间表，到点自动执行
# 由 deploy.sh 生成；卸载请执行 sudo bash deploy.sh uninstall
SHELL=/bin/sh
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
# 禁止写 .pyc：容器与只读目录下不产生字节码缓存，也避免重复编译。
PYTHONDONTWRITEBYTECODE=1
* * * * * root ${BIN_PATH} scheduler once >> ${LOG_FILE} 2>&1
CRON
    chmod 644 "${CRON_FILE}"
    if ! command -v cron >/dev/null 2>&1 && ! command -v crond >/dev/null 2>&1; then
        warn "未检测到 cron 服务，请安装: apt-get install -y cron && systemctl enable --now cron"
    fi
    log "已写入 cron 任务（日志: ${LOG_FILE}）"
}

disable_auto_run() {
    if has_systemd; then
        systemctl disable --now "${SCHEDULER_UNIT}" >/dev/null 2>&1 || true
    fi
    rm -f "${CRON_FILE}"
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
    write_logrotate
    trim_logs
    restart_if_active
    enable_auto_run
    echo
    log "安装完成"
    cat <<'DONE'
常用操作：
  xxy sign                 手动签到
  xxy status               查看状态（不签到）
  xxy doctor               诊断自动签到是否生效
  xxy push-test            测试推送
  xxy webui                打开管理界面（http://127.0.0.1:8787）
  xxy scheduler list       查看时间表与今日随机时间
自动签到：
  已默认启用（systemd: xixunyun-scheduler.service；无 systemd 时为 /etc/cron.d/xixunyun）
  关闭自动签到：sudo systemctl disable --now xixunyun-scheduler.service
配置文件：/etc/xixunyun/config.json
DONE
}

do_update() {
    local sync_config="${1:-}"
    require_root update
    [ -d "${APP_DIR}" ] || die "尚未安装，请先执行: sudo bash deploy.sh install"
    check_platform
    ensure_apt_packages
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
    write_logrotate
    trim_logs
    restart_if_active
    # 旧版本安装可能没启用自动触发，这里补齐，避免「装了但不签到」。
    if has_systemd && systemctl is-enabled --quiet "${SCHEDULER_UNIT}" 2>/dev/null; then
        systemctl restart "${SCHEDULER_UNIT}" >/dev/null 2>&1 || true
        log "自动签到服务 ${SCHEDULER_UNIT} 已启用"
    elif [ -f "${CRON_FILE}" ]; then
        log "自动签到已由 cron 触发（${CRON_FILE}）"
    else
        enable_auto_run
    fi
    log "更新完成（配置 ${CONFIG_FILE} 未改动）"
}

do_uninstall() {
    local purge="${1:-}"
    require_root uninstall
    disable_auto_run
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
    if [ -f "${CRON_FILE}" ]; then
        echo "cron     : 已配置 ${CRON_FILE}"
    fi
}

do_doctor() {
    echo "=============================================================="
    echo "习讯云自动签到 · 部署诊断"
    echo "=============================================================="
    echo "当前时间   : $(date '+%Y-%m-%d %H:%M:%S %Z')"
    echo "系统时区   : $(cat /etc/timezone 2>/dev/null || echo '未知')"
    echo "程序目录   : $([ -d "${APP_DIR}" ] && echo "${APP_DIR}" || echo '未安装（请先 deploy.sh install）')"
    echo "命令入口   : $([ -x "${BIN_PATH}" ] && echo "${BIN_PATH}" || echo '未安装')"
    echo "配置文件   : $([ -f "${CONFIG_FILE}" ] && echo "${CONFIG_FILE}" || echo '未生成')"
    echo
    echo "-- 1. 有没有「触发者」在跑（最关键）--"
    local triggered=0
    if has_systemd; then
        local enabled_state active_state
        enabled_state="$(systemctl is-enabled "${SCHEDULER_UNIT}" 2>/dev/null || echo '未启用')"
        active_state="$(systemctl is-active "${SCHEDULER_UNIT}" 2>/dev/null || echo '未运行')"
        echo "systemd    : ${SCHEDULER_UNIT} -> ${enabled_state} / ${active_state}"
        if [ "${active_state}" = "active" ]; then triggered=1; fi
        if [ "${active_state}" != "active" ]; then
            echo "             修复: sudo systemctl enable --now ${SCHEDULER_UNIT}"
            echo "             最近日志:"
            journalctl -u "${SCHEDULER_UNIT}" -n 8 --no-pager 2>/dev/null | sed 's/^/               /' || true
        fi
    else
        echo "systemd    : 不可用（容器/无 systemd 环境）"
    fi
    if [ -f "${CRON_FILE}" ]; then
        echo "cron       : 已配置 ${CRON_FILE}"
        triggered=1
        grep -v '^#' "${CRON_FILE}" | grep -v '^$' | sed 's/^/               /' || true
        if [ -f "${LOG_FILE}" ]; then
            echo "cron 日志  : 最近 5 行 ${LOG_FILE}"
            tail -n 5 "${LOG_FILE}" | sed 's/^/               /'
        fi
    else
        echo "cron       : 未配置 ${CRON_FILE}"
    fi
    if [ "${triggered}" -eq 0 ]; then
        echo
        echo ">>> 没有任何自动触发者！这就是「不会自动签到」的原因。"
        echo ">>> 修复: cd ${SRC_DIR} && sudo bash deploy.sh update"
        echo ">>>   或手动: sudo systemctl enable --now ${SCHEDULER_UNIT}"
        echo ">>>   或 cron: echo '* * * * * root ${BIN_PATH} scheduler once >> ${LOG_FILE} 2>&1' | sudo tee ${CRON_FILE}"
    fi
    echo
    echo "-- 2. 配置与时间表 --"
    if [ -x "${VENV_DIR}/bin/python" ] && [ -f "${CONFIG_FILE}" ]; then
        XXY_APP_DIR="${APP_DIR}" XXY_CONFIG_FILE="${CONFIG_FILE}" "${VENV_DIR}/bin/python" - <<'PY'
import json
import os
import sys

sys.path.insert(0, os.environ["XXY_APP_DIR"])
from config.loader import load_config
from support.time_utils import now_in_timezone

config_file = os.environ["XXY_CONFIG_FILE"]
try:
    cfg = load_config(config_file, False)
except Exception as exc:  # noqa: BLE001
    print(f"  配置解析失败: {exc}")
    raise SystemExit(0)

moment = now_in_timezone(cfg.runtime.timezone_name)
today = moment.strftime("%Y-%m-%d")
print(f"  时区       : {cfg.runtime.timezone_name}（当前 {moment.strftime('%Y-%m-%d %H:%M:%S')}）")
print(f"  时间表开关 : {cfg.schedule.enabled}（补跑窗口 {cfg.schedule.catch_up_minutes} 分钟）")
if not cfg.schedule.enabled:
    print("  >>> schedule.enabled=false，调度器会跳过全部任务！")

missing = [
    name
    for name, value in (
        ("account.school_id", cfg.account.school_id),
        ("account.account", cfg.account.account),
        ("account.password", cfg.account.password),
    )
    if not str(value or "").strip()
]
if missing:
    print(f"  账号配置   : 缺失 {', '.join(missing)}（签到会失败，请补全后重试）")
else:
    print("  账号配置   : 已填写")

state_file = os.path.join(os.path.dirname(config_file), "scheduler_state.json")
state = json.load(open(state_file, encoding="utf-8")) if os.path.exists(state_file) else {}
if not state:
    print("  状态文件   : 尚未生成（调度器还没成功跑过一轮）")
done = state.get("done", {})
planned = state.get("planned", {})
last = state.get("last", {})

for task in cfg.schedule.tasks:
    window = (
        f"{task.window_start}-{task.window_end} 随机"
        if task.window_start
        else task.time_text
    )
    print(f"  [{'启用' if task.enabled else '停用'}] {window:<16} {task.action:<7} {task.name}")
    if not task.enabled:
        print("        - 该任务已停用，不会自动执行")
    entry = planned.get(task.name)
    if isinstance(entry, dict) and entry.get("date") == today:
        print(f"        - 今日随机时间: {entry.get('time')}")
    if done.get(task.name) == today:
        print(f"        - 今日已执行: {last.get(task.name, {}).get('time', '')}")
    else:
        print("        - 今日尚未执行")

pending = [t.name for t in cfg.schedule.tasks if t.enabled and done.get(t.name) != today]
print("  今日待执行 :", "、".join(pending) if pending else "（无，今日任务已全部完成）")
PY
    else
        echo "  （venv 或配置缺失，跳过）"
    fi
    echo
    echo "-- 3. 常用排查命令 --"
    echo "  查看时间表 : ${BIN_PATH} scheduler list"
    echo "  立即检查一次: ${BIN_PATH} scheduler once"
    echo "  手动补签一次: ${BIN_PATH} scheduler run --task \"上班签到\""
    echo "  查看签到状态: ${BIN_PATH} status"
}

case "${1:-help}" in
    install)   do_install ;;
    update)    shift || true; do_update "${1:-}" ;;
    uninstall) shift || true; do_uninstall "${1:-}" ;;
    status)    do_status ;;
    doctor)    do_doctor ;;
    *)
        cat <<'USAGE'
习讯云自动签到 · Debian 部署脚本
  sudo bash deploy.sh install              安装（自动启用自动签到）
  sudo bash deploy.sh update               更新（保留配置）
  sudo bash deploy.sh update --sync-config 更新并用包内配置覆盖
  sudo bash deploy.sh uninstall            卸载（保留配置）
  sudo bash deploy.sh uninstall --purge    卸载并删除配置
  bash deploy.sh status                    查看状态
  bash deploy.sh doctor                    诊断「为什么没有自动签到」
USAGE
        ;;
esac
