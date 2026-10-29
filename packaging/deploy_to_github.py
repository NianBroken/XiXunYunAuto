#!/usr/bin/env python3
# 一键发布到 GitHub（默认私有仓库，仓库内不含任何密钥）。
#
# 做四件事：
#   1. 按白名单/黑名单收集要发布的文件（排除 config.json、HAR、缓存、状态文件等）；
#   2. 发布前安全扫描：把本地 config.json 里的密码/账号/Bark key/设备指纹等在待发布文件中查找，
#      一旦命中直接中止（宁可不发，也不泄露）；
#   3. 在临时目录建立全新仓库并提交为单个干净提交（不带历史，避免历史里的旧信息被带出去）；
#   4. 创建（如不存在）并强制推送 GitHub 仓库；可选把本地配置写入仓库 Secrets。
#
# 用法（Windows / Linux / macOS 均可）：
#   python packaging/deploy_to_github.py                     # 发布代码
#   python packaging/deploy_to_github.py --sync-secrets      # 发布代码 + 同步 Secrets（账号/密码/Bark key 等）
#   python packaging/deploy_to_github.py --public            # 公开仓库（默认私有）
#   python packaging/deploy_to_github.py --repo owner/name   # 指定仓库
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# 发布时需要排除的目录（相对仓库根）。
EXCLUDE_DIRS = {
    ".git",
    ".opencode",
    "artifacts",
    "dist",
    "logs",
    "__pycache__",
    "img",
    ".idea",
    ".vscode",
    # Docker 部署的数据目录（含配置与运行产物），不发布到远端仓库。
    "data",
    "venv",
    ".venv",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    # 本地助手工作目录，与运行无关。
    ".workbuddy-ai",
}
# 需要排除的具体文件（本地凭据与运行状态）。
EXCLUDE_FILES = {
    "config/config.json",
    "config/config.json.bak",
    "config/device_identity.json",
    "config/scheduler_state.json",
    "config/report_history.json",
    "config/holidays.json",
    ".env",
}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".har"}

# 参与泄露扫描的敏感字段（env_name）。
SENSITIVE_ENV_NAMES = {
    "XIXUNYUN_PASSWORD",
    "XIXUNYUN_ACCOUNT",
    "XIXUNYUN_PUSH_DEVICE_KEY",
    "XIXUNYUN_API_UUID",
    "XIXUNYUN_API_REGISTRATION_ID",
}

# 这些字段虽然模板留空，但由工作流按次设置（如上班/下班 remark），不需要写入 Secrets。
SKIP_ENV_NAMES = {
    "XIXUNYUN_SIGN_REMARK",
}


def run(cmd: list[str], cwd: Path | None = None, check: bool = True, stdin: str | None = None) -> subprocess.CompletedProcess:
    result = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        input=stdin,
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"命令执行失败: {' '.join(cmd)}\n{(result.stderr or result.stdout or '').strip()[:500]}"
        )
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="一键发布习讯云自动签到项目到 GitHub（默认私有）")
    parser.add_argument("--repo", default="world28afk/xixunyun-auto", help="目标仓库 owner/name")
    parser.add_argument("--public", action="store_true", help="发布为公开仓库（默认私有）")
    parser.add_argument("--sync-secrets", action="store_true", help="把本地 config.json 的凭据写入仓库 Secrets")
    parser.add_argument("--message", default="chore: 同步最新代码", help="发布提交信息")
    parser.add_argument(
        "--description",
        default="习讯云自动签到（本地 / Debian / GitHub Actions）",
        help="仓库描述",
    )
    return parser.parse_args()


def gh_account() -> str:
    status = run(["gh", "auth", "status"], check=False)
    text = (status.stdout or "") + (status.stderr or "")
    if status.returncode != 0:
        raise RuntimeError("gh 未登录，请先执行: gh auth login")
    for line in text.splitlines():
        if "account" in line:
            parts = line.replace(",", " ").split()
            for index, token in enumerate(parts):
                if token == "account" and index + 1 < len(parts):
                    return parts[index + 1]
    return "github-actions"


def load_local_config() -> dict:
    config_file = REPO_ROOT / "config" / "config.json"
    if not config_file.exists():
        print("提示：本地 config/config.json 不存在，跳过 Secrets 同步与敏感值扫描。")
        return {}
    return json.loads(config_file.read_text(encoding="utf-8-sig"))


def template_env_names_with_values() -> set[str]:
    """模板里已经有非空值的字段：环境变量对它们不生效，无需写入 Secrets。"""
    template_file = REPO_ROOT / "config" / "config.template.json"
    if not template_file.exists():
        return set()
    template = json.loads(template_file.read_text(encoding="utf-8-sig"))
    names: set[str] = set()

    def walk(node: object) -> None:
        if isinstance(node, dict):
            env_name = str(node.get("env_name", "")).strip()
            if env_name and "value" in node:
                value = node.get("value")
                if isinstance(value, bool):
                    text = "true" if value else "false"
                else:
                    text = str(value).strip()
                if text:
                    names.add(env_name)
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(template)
    return names


def collect_secrets(config: dict) -> dict[str, str]:
    """从本地配置里收集需要写入 Secrets 的键值。

    只保留「模板留空（环境变量确实生效）」且非空的字段，避免写入无用 Secret：
    无用 Secret 不仅没效果，还会让 GitHub 在日志里把短值（如 platform=1）到处打码。
    """
    secrets: dict[str, str] = {}
    skip_names = template_env_names_with_values() | SKIP_ENV_NAMES

    def walk(node: object) -> None:
        if isinstance(node, dict):
            env_name = str(node.get("env_name", "")).strip()
            if env_name and "value" in node and env_name not in skip_names:
                value = node.get("value")
                if isinstance(value, bool):
                    value = "true" if value else "false"
                text = str(value).strip()
                if text:
                    secrets[env_name] = text
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(config)
    # 通知开关是纯布尔字段（无 env_name），且环境变量优先级高于 JSON，始终同步。
    notification = config.get("notification", {})
    if isinstance(notification, dict) and "enabled" in notification:
        secrets["XIXUNYUN_NOTIFICATION_ENABLED"] = (
            "true" if notification.get("enabled") else "false"
        )
    return secrets


def collect_sensitive_values(config: dict) -> list[str]:
    """收集绝不能出现在发布内容里的值（密码/账号/推送 Key/设备指纹）。"""
    values: list[str] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            env_name = str(node.get("env_name", "")).strip()
            if env_name in SENSITIVE_ENV_NAMES and "value" in node:
                text = str(node.get("value") or "").strip()
                if len(text) >= 4:
                    values.append(text)
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(config)
    return sorted(set(values), key=len, reverse=True)


def should_exclude(relative: Path) -> bool:
    if any(part in EXCLUDE_DIRS for part in relative.parts):
        return True
    posix = relative.as_posix()
    if posix in EXCLUDE_FILES:
        return True
    if relative.suffix.lower() in EXCLUDE_SUFFIXES:
        return True
    return False


def build_snapshot(target_dir: Path) -> int:
    """把当前工作区中允许发布的文件复制到 target_dir。"""
    count = 0
    for path in sorted(REPO_ROOT.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(REPO_ROOT)
        if should_exclude(relative):
            continue
        destination = target_dir / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, destination)
        count += 1
    return count


def scan_for_leaks(target_dir: Path, sensitive_values: list[str]) -> list[str]:
    """在待发布文件中查找敏感值，返回命中说明列表。"""
    hits: list[str] = []
    for path in target_dir.rglob("*"):
        if not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for value in sensitive_values:
            if value in text:
                hits.append(f"{path.relative_to(target_dir).as_posix()} 命中敏感值（已脱敏显示：{value[:2]}***）")
                break
    return hits


def main() -> int:
    args = parse_args()
    account = gh_account()
    print(f"gh 已登录账号: {account}")
    print(f"目标仓库: {args.repo}（{'公开' if args.public else '私有'}）")

    config = load_local_config()
    sensitive_values = collect_sensitive_values(config) if config else []

    with tempfile.TemporaryDirectory(prefix="xxy_publish_") as temp:
        snapshot = Path(temp)
        file_count = build_snapshot(snapshot)
        print(f"待发布文件: {file_count} 个")

        # 硬性检查：配置文件与抓包文件绝不能出现
        for forbidden in ("config/config.json",):
            if (snapshot / forbidden).exists():
                print(f"中止：待发布内容中包含 {forbidden}")
                return 1
        if list(snapshot.rglob("*.har")):
            print("中止：待发布内容中包含 .har 抓包文件")
            return 1

        # 敏感值扫描
        if sensitive_values:
            hits = scan_for_leaks(snapshot, sensitive_values)
            if hits:
                print("中止：检测到敏感信息，已阻止发布：")
                for hit in hits:
                    print("  -", hit)
                return 1
            print(f"安全扫描通过（已检查 {len(sensitive_values)} 个敏感值，0 命中）")

        # 建立全新单提交仓库（不带历史）
        run(["git", "init", "-b", "main"], cwd=snapshot)
        run(["git", "add", "-A"], cwd=snapshot)
        run(
            [
                "git",
                "-c",
                f"user.name={account}",
                "-c",
                f"user.email={account}@users.noreply.github.com",
                "commit",
                "-m",
                args.message,
            ],
            cwd=snapshot,
        )

        # 创建仓库（不存在时）
        exists = run(["gh", "repo", "view", args.repo], check=False).returncode == 0
        if exists:
            print("仓库已存在，直接推送")
        else:
            visibility = "--public" if args.public else "--private"
            run(["gh", "repo", "create", args.repo, visibility, "--description", args.description])
            print("仓库已创建")

        # 推送（用 gh 配置的 git 凭据，不在命令行暴露 token）
        run(["gh", "auth", "setup-git"], check=False)
        run(
            ["git", "push", "--force", f"https://github.com/{args.repo}.git", "main"],
            cwd=snapshot,
        )
        print(f"已推送: https://github.com/{args.repo}")

    # 可选：同步 Secrets
    if args.sync_secrets:
        secrets = collect_secrets(config) if config else {}
        if not secrets:
            print("没有可同步的 Secrets（本地配置为空）")
        else:
            for name, value in secrets.items():
                run(["gh", "secret", "set", name, "--repo", args.repo], stdin=value)
            print(f"已写入 {len(secrets)} 个 Secrets: {', '.join(sorted(secrets))}")
    else:
        print("提示：加 --sync-secrets 可把本地账号/密码/Bark key 写入仓库 Secrets")

    print()
    print("完成。GitHub 仓库（不含任何密钥）:")
    print(f"  https://github.com/{args.repo}")
    print("Actions 页面（可手动触发一次验证）:")
    print(f"  https://github.com/{args.repo}/actions")
    return 0


if __name__ == "__main__":
    sys.exit(main())
