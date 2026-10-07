# 这个模块负责解析并持久化设备标识（uuid / registration_id）。
# 目标：同一套配置在多次运行中始终使用同一个设备身份，像一个固定设备。
# 优先级：配置文件中的非空值 → 本地状态文件 → 首次生成后立即保存到状态文件。
from __future__ import annotations

import json
import secrets
import uuid as uuid_lib
from pathlib import Path

from core.models import ResolvedConfig


# 设备标识状态文件保存在配置文件同级目录，首次生成后长期复用。
DEVICE_IDENTITY_FILE_NAME = "device_identity.json"


def resolve_device_identity(config: ResolvedConfig) -> tuple[str, str, str]:
    # 返回 (uuid, registration_id, source)。
    # source 取值：json 表示两项都来自配置文件；state 表示来自本地状态文件；
    # generated 表示本次首次生成并已写入状态文件。
    configured_uuid = config.api.uuid.strip()
    configured_registration = config.api.registration_id.strip()
    if configured_uuid and configured_registration:
        # 两项都已在配置中固定填写时，直接使用，不做任何生成和落盘。
        return configured_uuid, configured_registration, "json"

    state_path = (
        Path(config.config_path).resolve().parent / DEVICE_IDENTITY_FILE_NAME
    )
    state = _load_state(state_path)
    state_uuid = str(state.get("uuid", "")).strip()
    state_registration = str(state.get("registration_id", "")).strip()

    generated = False
    resolved_uuid = configured_uuid or state_uuid
    if not resolved_uuid:
        resolved_uuid = str(uuid_lib.uuid4()).upper()
        generated = True

    resolved_registration = configured_registration or state_registration
    if not resolved_registration:
        resolved_registration = secrets.token_hex(10)
        generated = True

    # 只要有一项不是来自配置，就把完整身份写回状态文件，
    # 保证以后配置再次留空时设备标识仍然保持稳定。
    if not (configured_uuid and configured_registration):
        if state_uuid != resolved_uuid or state_registration != resolved_registration:
            _save_state(
                state_path,
                {"uuid": resolved_uuid, "registration_id": resolved_registration},
            )

    if generated:
        return resolved_uuid, resolved_registration, "generated"
    if not configured_uuid and not configured_registration and state_uuid:
        return resolved_uuid, resolved_registration, "state"
    return resolved_uuid, resolved_registration, "state"


def _load_state(state_path: Path) -> dict:
    # 状态文件不存在或内容非法时都按空状态处理，不阻断主流程。
    if not state_path.exists():
        return {}
    try:
        parsed = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _save_state(state_path: Path, state: dict) -> None:
    # 状态文件写入属于尽力而为：目录不可写时静默跳过，不影响签到主流程。
    try:
        state_path.write_text(
            json.dumps(state, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError:
        return
