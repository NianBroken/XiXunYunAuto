# Web 管理台（webui.py）的登录认证。
#
# 设计目标：
#   1. 默认即安全：不配置任何东西时，访问管理台也需要输入密码（默认 admin）；
#   2. 三种覆盖方式：命令行 --password > 环境变量 XIXUNYUN_WEBUI_PASSWORD >
#      配置文件 webui.password > 默认 admin；
#   3. 无状态会话：Cookie 内容是「过期时间 + HMAC 签名」，签名密钥由密码派生，
#      因此改密码会让所有旧会话立即失效，进程重启也不会踢掉已登录用户；
#   4. 失败限流：同一来源连续失败达到阈值后短暂锁定，避免被暴力猜测。
from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from pathlib import Path
from typing import Any

# 默认密码：未做任何配置时使用，建议首次登录后在配置文件中修改。
DEFAULT_PASSWORD = "admin"
# 登录状态默认有效期（小时）。
DEFAULT_SESSION_HOURS = 12
# 会话 Cookie 名称。
COOKIE_NAME = "xxy_session"
# 同一来源允许的连续失败次数与锁定时长。
DEFAULT_MAX_FAILURES = 5
DEFAULT_LOCK_SECONDS = 300
# 签名密钥的固定前缀，避免与其它用途的派生密钥混用。
_KEY_PREFIX = "xixunyun-webui-session-v1"


class WebUiAuth:
    """管理台认证器：负责密码校验、会话签发与失败限流。"""

    def __init__(
        self,
        password: str = DEFAULT_PASSWORD,
        session_hours: float = DEFAULT_SESSION_HOURS,
        max_failures: int = DEFAULT_MAX_FAILURES,
        lock_seconds: int = DEFAULT_LOCK_SECONDS,
    ) -> None:
        self.password = password or DEFAULT_PASSWORD
        # 会话时长做上下界保护：过短会让用户频繁登录，过长会削弱安全性。
        hours = float(session_hours or DEFAULT_SESSION_HOURS)
        self.session_seconds = int(min(max(hours, 0.1), 24 * 30) * 3600)
        self.max_failures = max(1, int(max_failures))
        self.lock_seconds = max(1, int(lock_seconds))
        # 密钥由密码派生：密码变化即密钥变化，旧会话签名自然失效。
        self._key = hashlib.sha256(
            f"{_KEY_PREFIX}|{self.password}".encode("utf-8")
        ).digest()
        # 失败记录按来源地址聚合，只保留时间戳列表，不保存密码尝试内容。
        self._failures: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # 密码与会话
    # ------------------------------------------------------------------
    def is_default_password(self) -> bool:
        # 用于启动横幅提醒：仍在使用默认密码时给出明确告警。
        return self.password == DEFAULT_PASSWORD

    def verify_password(self, candidate: str) -> bool:
        # 定长时间比较，避免通过响应时间差推断密码。
        return hmac.compare_digest(str(candidate or ""), self.password)

    def issue_token(self) -> str:
        expires_at = int(time.time()) + self.session_seconds
        payload = str(expires_at)
        return f"{payload}.{self._sign(payload)}"

    def verify_token(self, token: str | None) -> bool:
        if not token:
            return False
        payload, _, signature = str(token).partition(".")
        if not payload.isdigit() or not signature:
            return False
        try:
            expires_at = int(payload)
        except ValueError:
            return False
        if expires_at <= int(time.time()):
            return False
        return hmac.compare_digest(self._sign(payload), signature)

    def _sign(self, payload: str) -> str:
        return hmac.new(self._key, payload.encode("utf-8"), hashlib.sha256).hexdigest()

    # ------------------------------------------------------------------
    # 失败限流
    # ------------------------------------------------------------------
    def lock_remaining(self, source: str) -> int:
        """返回该来源剩余的锁定秒数；0 表示当前未锁定。"""
        now = time.time()
        with self._lock:
            attempts = self._failures.get(source, [])
            # 只保留锁定窗口内的失败记录，过期记录自动失效。
            attempts = [t for t in attempts if now - t < self.lock_seconds]
            if attempts:
                self._failures[source] = attempts
            else:
                self._failures.pop(source, None)
            if len(attempts) < self.max_failures:
                return 0
            unlock_at = attempts[-self.max_failures] + self.lock_seconds
            return max(0, int(unlock_at - now))

    def record_failure(self, source: str) -> None:
        with self._lock:
            self._failures.setdefault(source, []).append(time.time())

    def reset_failures(self, source: str) -> None:
        with self._lock:
            self._failures.pop(source, None)


# ----------------------------------------------------------------------
# Cookie 处理
# ----------------------------------------------------------------------
def parse_cookie_header(header: str | None) -> dict[str, str]:
    """解析 Cookie 请求头，返回键值字典（同名只取第一个）。"""
    cookies: dict[str, str] = {}
    if not header:
        return cookies
    for chunk in header.split(";"):
        name, sep, value = chunk.strip().partition("=")
        if not sep:
            continue
        name = name.strip()
        if not name or name in cookies:
            continue
        cookies[name] = value.strip()
    return cookies


def build_session_cookie(token: str, max_age: int) -> str:
    # HttpOnly 阻止脚本读取；SameSite=Lax 阻断跨站 POST 携带 Cookie（CSRF 基础防护）。
    return (
        f"{COOKIE_NAME}={token}; Path=/; Max-Age={max_age}; "
        "HttpOnly; SameSite=Lax"
    )


def build_clear_cookie() -> str:
    return f"{COOKIE_NAME}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"


# ----------------------------------------------------------------------
# 配置解析
# ----------------------------------------------------------------------
def _read_webui_section(config_path: str) -> dict[str, Any]:
    # 只读 webui 区块，解析失败一律按空配置处理（回退到默认密码）。
    try:
        payload = json.loads(Path(config_path).read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return {}
    section = payload.get("webui") if isinstance(payload, dict) else None
    return section if isinstance(section, dict) else {}


def resolve_password(cli_password: str | None, config_path: str, env_password: str | None = None) -> str:
    """按优先级解析管理台密码：命令行 > 环境变量 > 配置文件 > 默认值。"""
    if cli_password is not None and str(cli_password).strip():
        return str(cli_password).strip()
    if env_password is not None and str(env_password).strip():
        return str(env_password).strip()
    configured = _read_webui_section(config_path).get("password")
    if isinstance(configured, str) and configured.strip():
        return configured.strip()
    return DEFAULT_PASSWORD


def resolve_session_hours(cli_hours: float | None, config_path: str) -> float:
    """解析登录有效期：命令行 > 配置文件 > 默认 12 小时。"""
    if cli_hours is not None and cli_hours > 0:
        return float(cli_hours)
    configured = _read_webui_section(config_path).get("session_hours")
    try:
        value = float(configured)
    except (TypeError, ValueError):
        return DEFAULT_SESSION_HOURS
    return value if value > 0 else DEFAULT_SESSION_HOURS
