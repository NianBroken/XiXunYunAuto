#!/usr/bin/env bash
# Docker 侧垃圾清理脚本（在宿主机上执行，不在容器内执行）。
#
# 用途：容器长期运行 / 反复重建后，Docker 自身会积累三类垃圾：
#   1. 悬空镜像与构建缓存（每次 build 产生新层，旧层不会被自动删除）；
#   2. 已停止的旧容器（尤其是反复 docker run 留下的历史容器）；
#   3. 容器日志（默认 json-file 驱动不限大小，写在 /var/lib/docker 下）。
#
# 安全策略：默认只「预览」，必须显式加 --yes 才会真正删除；
# 不会删除数据卷（docker volume prune 需要你手动执行）。
#
# 用法：
#   bash docker/cleanup.sh              # 预览将清理的内容
#   bash docker/cleanup.sh --yes        # 执行清理
#   bash docker/cleanup.sh --yes --log-mb 50
set -euo pipefail

DO_CLEAN=0
LOG_MB=50
BUILD_CACHE_HOURS=168

while [ "$#" -gt 0 ]; do
    case "$1" in
        --yes|-y) DO_CLEAN=1 ;;
        --log-mb) shift; LOG_MB="${1:-50}" ;;
        --cache-hours) shift; BUILD_CACHE_HOURS="${1:-168}" ;;
        -h|--help)
            sed -n '2,20p' "$0"
            exit 0
            ;;
        *) echo "未知参数: $1" >&2; exit 2 ;;
    esac
    shift
done

command -v docker >/dev/null 2>&1 || { echo "未找到 docker 命令" >&2; exit 1; }

run() {
    # 预览模式只打印命令，不执行。
    if [ "${DO_CLEAN}" -eq 1 ]; then
        "$@"
    else
        printf '  [预览] %s\n' "$*"
    fi
}

echo "=============================================================="
echo "Docker 垃圾清理（模式: $([ "${DO_CLEAN}" -eq 1 ] && echo 执行 || echo 预览)）"
echo "=============================================================="
echo
echo "-- 当前占用 --"
docker system df || true

echo
echo "-- 1. 悬空镜像（无标签的中间层）--"
run docker image prune -f

echo
echo "-- 2. 构建缓存（超过 ${BUILD_CACHE_HOURS} 小时）--"
run docker builder prune -f --filter "until=${BUILD_CACHE_HOURS}h"

echo
echo "-- 3. 已停止且超过 24 小时的容器 --"
run docker container prune -f --filter "until=24h"

echo
echo "-- 4. 容器日志（超过 ${LOG_MB}MB 的 json-file 日志）--"
LOG_DIR="/var/lib/docker/containers"
if [ -d "${LOG_DIR}" ]; then
    found=0
    while IFS= read -r logfile; do
        [ -n "${logfile}" ] || continue
        found=1
        size_mb=$(( $(stat -c%s "${logfile}" 2>/dev/null || echo 0) / 1024 / 1024 ))
        if [ "${DO_CLEAN}" -eq 1 ]; then
            truncate -s 0 "${logfile}" && echo "  已清空 ${logfile}（${size_mb}MB）"
        else
            echo "  [预览] 将清空 ${logfile}（${size_mb}MB）"
        fi
    done < <(find "${LOG_DIR}" -name '*-json.log' -size "+${LOG_MB}M" 2>/dev/null)
    [ "${found}" -eq 1 ] || echo "  没有超过 ${LOG_MB}MB 的容器日志"
else
    echo "  未找到 ${LOG_DIR}（可能不是默认数据目录），跳过"
fi

echo
echo "-- 5. 未使用的数据卷（需手动确认，本脚本不自动删除）--"
docker volume ls -f dangling=true || true
echo "  确认无用后可执行: docker volume prune"

echo
echo "清理后占用："
docker system df || true
[ "${DO_CLEAN}" -eq 1 ] || echo
[ "${DO_CLEAN}" -eq 1 ] || echo "以上为预览结果，加 --yes 才会真正执行清理。"
