# 运行结束后的残留清理与运行产物保留策略。
#
# 历史实现会在每次运行结束时对「当前工作目录」做全树扫描，删除所有
# __pycache__ / *.pyc / *.tmp / *.temp。这在容器里会带来三个问题：
#   1. 每次运行都把字节码缓存删掉，下一次运行又要重新编译，形成持续的
#      CPU 与磁盘写入抖动（看起来就像「莫名其妙在产生垃圾」）；
#   2. 若容器把宿主机目录挂载为工作目录，会连宿主机上其它程序的临时文件
#      一起删掉；
#   3. 全树递归在产物较多时会产生明显的 IO 尖峰。
#
# 现在的策略改为「只处理自己产生的文件」：
#   - output/raw_responses 按数量 / 天数裁剪（真正会无限增长的地方）；
#   - 只清理本程序自己的临时残留（配置保存的 .saving、输出目录的 .tmp）；
#   - 字节码缓存默认保留（可用 XIXUNYUN_CLEAN_BYTECODE=1 显式开启清理）。
from __future__ import annotations

import os
from pathlib import Path

from support.logging_utils import RunLogger
from support.retention import (
    DEFAULT_MAX_AGE_DAYS,
    DEFAULT_MAX_FILES,
    prune_directory,
    remove_stale_temp_files,
)

# 原始响应输出目录：主流程唯一会持续新增文件的位置。
RAW_RESPONSE_DIR_PARTS = ("output", "raw_responses")

# 需要清理的临时后缀（只在这些后缀出现在受控目录内时才删除）。
TEMP_SUFFIXES = (".tmp", ".temp", ".saving")

# 字节码缓存清理的最大递归深度，避免在挂载目录上做深递归。
BYTECODE_MAX_DEPTH = 3

# 全树扫描时必须跳过的目录：版本库元数据、业务产物与依赖目录。
SKIP_DIR_NAMES = {
    ".git",
    ".github",
    ".opencode",
    "output",
    "logs",
    "dist",
    "artifacts",
    "node_modules",
    "venv",
    ".venv",
}


def cleanup_runtime_artifacts(
    project_root: str,
    logger: RunLogger,
    *,
    max_files: int = DEFAULT_MAX_FILES,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    clean_bytecode: bool | None = None,
) -> None:
    """清理本次运行产生的残留，并对运行产物执行保留策略。

    参数保持与旧版本一致（项目根目录 + 日志器），额外参数均有默认值，
    因此调度器与主流程的既有调用方式不需要修改。
    """
    root = Path(project_root)

    if clean_bytecode is None:
        # 默认不清理字节码缓存：保留缓存可以减少重复编译，属于正向优化。
        clean_bytecode = os.getenv("XIXUNYUN_CLEAN_BYTECODE", "").strip() == "1"

    # 1. 原始响应落盘目录：按数量与天数裁剪，防止长期运行无限堆积。
    raw_dir = root.joinpath(*RAW_RESPONSE_DIR_PARTS)
    if raw_dir.is_dir():
        deleted = prune_directory(
            raw_dir,
            pattern="*.txt",
            max_files=max_files,
            max_age_days=max_age_days,
        )
        if deleted:
            logger.info(
                "清理残留",
                f"原始响应目录超出保留上限，已删除 {len(deleted)} 个历史文件"
                f"（上限 {max_files} 个 / {max_age_days} 天）",
            )
        # 输出目录内的临时文件同样只在本次清理，不触碰其它目录。
        remove_stale_temp_files(raw_dir, (".tmp", ".temp"))

    # 2. 配置保存过程中的临时文件：仅在配置目录这一层清理。
    config_dir = root / "config"
    if config_dir.is_dir():
        remove_stale_temp_files(config_dir, (".saving",))

    # 3. 字节码缓存：默认保留，只有显式开启时才做「有限深度」清理。
    if clean_bytecode:
        removed = _remove_bytecode_caches(root)
        if removed:
            logger.info("清理残留", f"已清理 {removed} 个字节码缓存目录")
    else:
        logger.info("清理残留", "已按保留策略检查运行产物（字节码缓存保留）")


def _remove_bytecode_caches(root: Path) -> int:
    """删除项目根目录下有限深度内的 __pycache__ 目录。

    只处理名字精确等于 __pycache__ 的目录，并跳过版本库、产物与虚拟环境目录。
    """
    removed = 0
    stack: list[tuple[Path, int]] = [(root, 0)]
    while stack:
        current, depth = stack.pop()
        if depth >= BYTECODE_MAX_DEPTH:
            continue
        try:
            entries = list(current.iterdir())
        except OSError:
            continue
        for entry in entries:
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir():
                    if entry.name in SKIP_DIR_NAMES:
                        continue
                    if entry.name == "__pycache__":
                        if _remove_tree(entry):
                            removed += 1
                        continue
                    stack.append((entry, depth + 1))
            except OSError:
                continue
    return removed


def _remove_tree(directory: Path) -> bool:
    # 目录内只会有 .pyc，逐层删除即可；任何异常都视为清理失败但不会中断流程。
    try:
        for child in sorted(directory.rglob("*"), reverse=True):
            if child.is_dir():
                child.rmdir()
            else:
                child.unlink(missing_ok=True)
        directory.rmdir()
        return True
    except OSError:
        return False
