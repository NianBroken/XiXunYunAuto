# 登录会话持久化：把 token 存到配置目录，WebUI / 调度器 / 命令行共用。
# 习讯云同一账号重复登录会把之前的会话挤掉（手机端会被踢下线），
# 所以除非 token 确实失效，否则不要重新登录。
from __future__ import annotations

import json
import time
from pathlib import Path

SESSION_FILE_NAME = "session_token.json"


def session_path(config_path: str) -> Path:
    return Path(config_path).resolve().parent / SESSION_FILE_NAME


def load_token(config_path: str) -> str:
    # 读取上次保存的 token；文件不存在或损坏时返回空字符串。
    path = session_path(config_path)
    if not path.exists():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("token") or "").strip()


def save_token(config_path: str, token: str) -> None:
    if not token:
        return
    path = session_path(config_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"token": token, "saved_at": time.time()}
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def clear_token(config_path: str) -> None:
    try:
        session_path(config_path).unlink(missing_ok=True)
    except OSError:
        pass
