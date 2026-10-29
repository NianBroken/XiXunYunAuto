#!/usr/bin/env python3
# 运行产物清理工具（保留策略的手动入口）。
#
# 用途：容器或长期运行的服务器上，把历史原始响应、临时文件、超大日志
# 按「数量 / 天数 / 体积」清理掉，并输出清理前后的占用对比。
#
# 用法：
#   python maintenance.py clean                 # 按默认上限清理
#   python maintenance.py clean --dry-run       # 只看会删什么
#   python maintenance.py clean --max-files 20 --max-age-days 3
#   python maintenance.py clean --log /var/log/xixunyun-scheduler.log
#
# 说明：只处理本程序自己的产物目录与明确传入的日志文件，不做全盘扫描。
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from support.retention import (  # noqa: E402
    DEFAULT_MAX_AGE_DAYS,
    DEFAULT_MAX_FILES,
    prune_directory,
    remove_stale_temp_files,
    trim_log_file,
)

# 单文件日志上限：超过后只保留尾部 1MB。
DEFAULT_LOG_MAX_BYTES = 5 * 1024 * 1024


def _dir_size(directory: Path) -> int:
    total = 0
    try:
        for entry in directory.rglob("*"):
            try:
                if entry.is_file() and not entry.is_symlink():
                    total += entry.stat().st_size
            except OSError:
                continue
    except OSError:
        return total
    return total


def _human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"


def _resolve_limits(config_path: str, args: argparse.Namespace) -> tuple[int, int]:
    # 优先使用命令行参数，其次读取配置文件中的 runtime 保留设置，最后用默认值。
    max_files = args.max_files
    max_age_days = args.max_age_days
    if max_files is not None and max_age_days is not None:
        return max_files, max_age_days
    try:
        from config.loader import load_config

        runtime = load_config(config_path, False).runtime
        if max_files is None:
            max_files = runtime.raw_response_max_files
        if max_age_days is None:
            max_age_days = runtime.raw_response_max_age_days
    except Exception:
        pass
    return (
        DEFAULT_MAX_FILES if max_files is None else max_files,
        DEFAULT_MAX_AGE_DAYS if max_age_days is None else max_age_days,
    )


def command_clean(args: argparse.Namespace) -> int:
    root = Path.cwd()
    config_dir = Path(args.config).resolve().parent
    raw_dir = root / "output" / "raw_responses"
    max_files, max_age_days = _resolve_limits(args.config, args)

    print("=" * 60)
    print("习讯云 · 运行产物清理")
    print("=" * 60)
    print(f"原始响应目录 : {raw_dir}")
    print(f"保留上限     : {max_files} 个文件 / {max_age_days} 天")
    print(f"执行模式     : {'仅预览（不删除）' if args.dry_run else '实际删除'}")

    before = _dir_size(raw_dir) if raw_dir.is_dir() else 0

    if args.dry_run:
        # 预览模式只统计会被删除的文件，不真正删除。
        candidates = sorted(
            (p for p in raw_dir.glob("*.txt") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        ) if raw_dir.is_dir() else []
        victims = candidates[max_files:]
        print(f"将删除       : {len(victims)} 个文件")
        for path in victims[:20]:
            print(f"  - {path.name}")
        return 0

    deleted = prune_directory(
        raw_dir,
        pattern="*.txt",
        max_files=max_files,
        max_age_days=max_age_days,
    )
    temps = []
    if raw_dir.is_dir():
        temps += remove_stale_temp_files(raw_dir, (".tmp", ".temp"))
    if config_dir.is_dir():
        temps += remove_stale_temp_files(config_dir, (".saving",))

    # 日志裁剪：只处理显式传入或默认路径存在的日志文件。
    log_paths = [Path(p) for p in (args.log or [])]
    default_log = Path("/var/log/xixunyun-scheduler.log")
    if default_log.exists():
        log_paths.append(default_log)
    trimmed = []
    for path in log_paths:
        if trim_log_file(path, args.log_max_bytes):
            trimmed.append(path)

    after = _dir_size(raw_dir) if raw_dir.is_dir() else 0
    print("-" * 60)
    print(f"删除历史响应 : {len(deleted)} 个")
    print(f"删除临时文件 : {len(temps)} 个")
    print(f"裁剪日志     : {len(trimmed)} 个{('（' + '、'.join(str(p) for p in trimmed) + '）') if trimmed else ''}")
    print(f"目录占用     : {_human(before)} → {_human(after)}（释放 {_human(max(0, before - after))}）")
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="习讯云运行产物清理工具")
    subparsers = parser.add_subparsers(dest="command", required=True)

    clean_parser = subparsers.add_parser("clean", help="按保留策略清理历史产物与超大日志")
    clean_parser.add_argument(
        "--config",
        default=os.getenv("XIXUNYUN_CONFIG_PATH", "config/config.json"),
        help="配置文件路径，用于读取保留上限",
    )
    clean_parser.add_argument("--max-files", type=int, default=None, help="原始响应文件数量上限")
    clean_parser.add_argument("--max-age-days", type=int, default=None, help="原始响应文件保留天数")
    clean_parser.add_argument(
        "--log", action="append", help="需要裁剪的日志文件路径，可重复指定"
    )
    clean_parser.add_argument(
        "--log-max-bytes",
        type=int,
        default=DEFAULT_LOG_MAX_BYTES,
        help="日志文件体积上限，超过则只保留尾部（默认 5MB）",
    )
    clean_parser.add_argument("--dry-run", action="store_true", help="只预览，不删除")
    return parser.parse_args()


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args()
    if args.command == "clean":
        return command_clean(args)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
