#!/usr/bin/env python3
# 一键打包脚本：把项目打成一个可传到 Debian 上安装的 tar.gz 分发包。
# 纯标准库实现，Windows / Linux / macOS 均可运行。
#
# 用法：
#   python packaging/build_package.py               # 默认包含 config/config.json（如存在）
#   python packaging/build_package.py --no-config   # 不包含配置（分享给别人时更安全）
#
# 产物：dist/xixunyun-<日期-时间>.tar.gz
#
# 传到 Debian 后：
#   tar xzf xixunyun-*.tar.gz && cd xixunyun-*
#   sudo bash deploy.sh install
from __future__ import annotations

import argparse
import stat
import sys
import tarfile
import zipfile
from datetime import datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# 打包时需要排除的目录 / 文件（相对仓库根目录）。
EXCLUDE_DIRS = {
    ".git",
    ".github",
    ".opencode",
    "artifacts",
    "dist",
    "logs",
    "__pycache__",
    "img",
    ".idea",
    ".vscode",
    # Docker 部署的数据目录（配置、状态与运行产物），不应进入分发包。
    "data",
    "venv",
    ".venv",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    # 本地助手工作目录（项目记忆等），与运行无关。
    ".workbuddy-ai",
    # 逆向样本目录（IPA 体积大，且与运行无关）。
    "app",
    # PyInstaller 构建产物目录。
    "build",
    "dist_app",
}
EXCLUDE_FILE_NAMES = {
    "config/config.json.bak",
    "config/device_identity.json",
    "config/scheduler_state.json",
    "config/report_history.json",
    "config/report_index.json",
    "config/session_token.json",
}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".har"}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="打包习讯云自动签到项目为 Debian 安装包（tar.gz / zip）")
    parser.add_argument(
        "--no-config",
        action="store_true",
        help="不包含 config/config.json（默认包含，包含账号密码，请勿外传分发包）",
    )
    parser.add_argument(
        "--format",
        choices=["tar.gz", "zip", "both"],
        default="both",
        help="产物格式：tar.gz / zip / both（默认两者都生成）",
    )
    parser.add_argument(
        "--output-dir",
        default=str(REPO_ROOT / "dist"),
        help="产物输出目录，默认 dist/",
    )
    return parser.parse_args()


def should_exclude(relative_path: Path, include_config: bool) -> bool:
    parts = relative_path.parts
    if any(part in EXCLUDE_DIRS for part in parts):
        return True
    posix = relative_path.as_posix()
    if posix in EXCLUDE_FILE_NAMES:
        return True
    if not include_config and posix == "config/config.json":
        return True
    if relative_path.suffix.lower() in EXCLUDE_SUFFIXES:
        return True
    return False


def collect_files(include_config: bool) -> list[Path]:
    files: list[Path] = []
    for path in sorted(REPO_ROOT.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(REPO_ROOT)
        if should_exclude(relative, include_config):
            continue
        files.append(relative)
    return files


def build_tar_gz(archive_path: Path, folder_name: str, files: list[Path]) -> None:
    with tarfile.open(archive_path, "w:gz") as archive:
        for relative in files:
            archive.add(REPO_ROOT / relative, arcname=f"{folder_name}/{relative.as_posix()}")


def build_zip(archive_path: Path, folder_name: str, files: list[Path]) -> None:
    # zip 不会保留 Unix 权限位，这里对脚本手动写入 755，解压后即可直接执行。
    executable_suffixes = {".sh", ".bat"}
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for relative in files:
            source = REPO_ROOT / relative
            arcname = f"{folder_name}/{relative.as_posix()}"
            info = zipfile.ZipInfo.from_file(source, arcname)
            if relative.suffix.lower() in executable_suffixes:
                info.external_attr = (stat.S_IFREG | 0o755) << 16
            else:
                info.external_attr = (stat.S_IFREG | 0o644) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, source.read_bytes())


def main() -> int:
    args = parse_args()
    include_config = not args.no_config
    if include_config and (REPO_ROOT / "config" / "config.json").exists():
        print("注意：分发包将包含 config/config.json（内含账号密码），请勿对外分享；")
        print("      如需排除请加参数：--no-config")
    elif not (REPO_ROOT / "config" / "config.json").exists():
        print("提示：未找到 config/config.json，分发包将只带配置模板。")

    files = collect_files(include_config)
    if not files:
        print("没有可打包的文件，终止。")
        return 1

    tag = datetime.now().strftime("%Y%m%d-%H%M")
    folder_name = f"xixunyun-{tag}"
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    artifacts: list[Path] = []
    if args.format in {"tar.gz", "both"}:
        tar_path = output_dir / f"{folder_name}.tar.gz"
        build_tar_gz(tar_path, folder_name, files)
        artifacts.append(tar_path)
    if args.format in {"zip", "both"}:
        zip_path = output_dir / f"{folder_name}.zip"
        build_zip(zip_path, folder_name, files)
        artifacts.append(zip_path)

    print()
    for artifact in artifacts:
        size_mb = artifact.stat().st_size / 1024 / 1024
        print(f"打包完成: {artifact}  （{len(files)} 个文件，{size_mb:.2f} MB）")
    print(f"  是否包含配置: {'是' if include_config else '否'}")
    print()
    print("传到 Debian 服务器后执行（tar.gz 或 zip 任选一种解压）：")
    print(f"  tar xzf {folder_name}.tar.gz")
    print(f"  # 或 zip:  unzip {folder_name}.zip   （Debian 若未装 unzip: apt-get install -y unzip）")
    print(f"  # 或用 Python 解压 zip:  python3 -m zipfile -e {folder_name}.zip .")
    print(f"  cd {folder_name}")
    print("  sudo bash deploy.sh install")
    return 0


if __name__ == "__main__":
    sys.exit(main())
