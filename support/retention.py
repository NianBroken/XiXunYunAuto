# 运行产物保留策略工具。
#
# 这个模块只负责「限量」和「安全写入」两件事：
#   1. 目录按数量 / 天数 / 总字节数裁剪，避免长期运行后无限堆积；
#   2. JSON 与日志文件使用原子写或就地裁剪，避免写坏文件和无限增长。
#
# 设计原则：所有函数只处理调用方明确传入的路径，不做递归全盘扫描，
# 也不删除任何未被显式指定的文件，保证在容器和挂载目录中都不会误伤宿主数据。
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any, Callable, Iterable

# 默认保留上限：50 个文件 / 7 天，覆盖两周的签到记录足够排查问题。
DEFAULT_MAX_FILES = 50
DEFAULT_MAX_AGE_DAYS = 7


def _list_files(directory: Path, pattern: str) -> list[Path]:
    # 只统计普通文件，符号链接与子目录一律跳过，避免顺着链接删到目录外。
    files: list[Path] = []
    try:
        for entry in directory.glob(pattern):
            try:
                if entry.is_symlink() or not entry.is_file():
                    continue
            except OSError:
                continue
            files.append(entry)
    except OSError:
        return []
    return files


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def prune_directory(
    directory: str | Path,
    *,
    pattern: str = "*",
    max_files: int | None = DEFAULT_MAX_FILES,
    max_age_days: int | None = DEFAULT_MAX_AGE_DAYS,
    max_total_bytes: int | None = None,
    keep_newest: int = 1,
    on_delete: Callable[[Path], None] | None = None,
) -> list[Path]:
    """按「天数 → 数量 → 总字节」三重上限裁剪目录，返回被删除的文件列表。

    keep_newest 表示无论其它规则如何都至少保留的最新文件数量，
    避免上限被配置成 0 时把当前这次运行的产物也删掉。
    """
    root = Path(directory)
    if not root.is_dir():
        return []

    files = sorted(_list_files(root, pattern), key=_mtime, reverse=True)
    if not files:
        return []

    protected = set(files[: max(0, keep_newest)])
    to_delete: list[Path] = []

    # 规则一：超过保留天数的文件。
    if max_age_days is not None and max_age_days >= 0:
        import time

        deadline = time.time() - max_age_days * 86400
        for path in files:
            if path in protected:
                continue
            if _mtime(path) < deadline:
                to_delete.append(path)

    # 规则二：超过文件数量上限的部分（按时间从旧到新删）。
    if max_files is not None and max_files >= 0:
        survivors = [p for p in files if p not in to_delete]
        if len(survivors) > max(max_files, keep_newest):
            overflow = len(survivors) - max(max_files, keep_newest)
            to_delete.extend(survivors[-overflow:])

    # 规则三：总占用超过字节上限时继续从最旧的开始删。
    if max_total_bytes is not None and max_total_bytes > 0:
        survivors = [p for p in files if p not in to_delete]
        total = sum(_size(p) for p in survivors)
        for path in reversed(survivors):
            if total <= max_total_bytes or path in protected:
                break
            to_delete.append(path)
            total -= _size(path)

    deleted: list[Path] = []
    for path in dict.fromkeys(to_delete):
        try:
            path.unlink(missing_ok=True)
            deleted.append(path)
            if on_delete:
                on_delete(path)
        except OSError:
            continue
    return deleted


def trim_log_file(path: str | Path, max_bytes: int, keep_ratio: float = 0.5) -> bool:
    """就地裁剪单个日志文件，保留末尾部分内容。

    适用于 cron / 重定向追加写出的日志：文件超过 max_bytes 时，
    只保留尾部 max_bytes * keep_ratio 的内容，避免文件无限增长。
    返回 True 表示执行过裁剪。
    """
    target = Path(path)
    if max_bytes <= 0:
        return False
    try:
        size = target.stat().st_size
    except OSError:
        return False
    if size <= max_bytes:
        return False

    keep_bytes = max(1, int(max_bytes * keep_ratio))
    try:
        with target.open("rb") as handle:
            handle.seek(max(0, size - keep_bytes))
            tail = handle.read()
    except OSError:
        return False
    try:
        with target.open("r+b") as handle:
            handle.seek(0)
            handle.write(tail)
            handle.truncate()
    except OSError:
        return False
    return True


def write_json_atomic(
    path: str | Path,
    payload: Any,
    *,
    indent: int = 2,
    mode: int | None = None,
) -> None:
    """原子写入 JSON：先写同目录临时文件再 os.replace，避免写一半被读到。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=indent) + "\n"

    # 临时文件必须与目标同目录，才能保证 os.replace 在同一文件系统内是原子操作。
    fd, temp_name = tempfile.mkstemp(
        prefix=f".{target.name}.", suffix=".tmp", dir=str(target.parent)
    )
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            try:
                os.chmod(temp_path, mode)
            except OSError:
                pass
        os.replace(temp_path, target)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def remove_stale_temp_files(directory: str | Path, suffixes: Iterable[str]) -> list[Path]:
    """清理指定目录下残留的临时文件（只处理该目录一层，不递归）。"""
    root = Path(directory)
    if not root.is_dir():
        return []
    removed: list[Path] = []
    for suffix in suffixes:
        for entry in _list_files(root, f"*{suffix}"):
            try:
                entry.unlink(missing_ok=True)
                removed.append(entry)
            except OSError:
                continue
    return removed
