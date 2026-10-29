# 这个模块统一管理接口原始响应的格式化、预览和落盘输出。
# 控制台展示和 TXT 文件写入都由运行配置控制，业务流程只负责传入记录内容。
#
# 落盘目录（output/raw_responses）是长期运行中唯一会持续新增文件的位置，
# 因此这里内置三重保护，避免在容器里「莫名长出」大量文件：
#   1. 单文件大小上限：单次运行最多写出 max_bytes_per_file 字节；
#   2. 内存上限：本次运行累计记录超过 max_total_chars 后不再追加，防止内存膨胀；
#   3. 目录保留策略：写出后按数量与天数裁剪历史文件。
from __future__ import annotations

import json
import os
import random
import tempfile
from pathlib import Path
from typing import Any

from support.retention import (
    DEFAULT_MAX_AGE_DAYS,
    DEFAULT_MAX_FILES,
    prune_directory,
)
from support.time_utils import format_datetime, now_in_timezone

# 单个响应块的字符上限：防止异常巨大的响应体把内存和文件同时撑爆。
DEFAULT_MAX_ENTRY_CHARS = 200_000
# 单次运行的记录总字符上限（约 8MB），超过后停止追加并留一条说明。
DEFAULT_MAX_TOTAL_CHARS = 8_000_000
# 请求摘要中需要脱敏的字段名（登录表单、推送参数、令牌）。
SECRET_FIELD_NAMES = {
    "password",
    "device_key",
    "token",
    "access_token",
    "authorization",
    "accesstoken",
}


class ResponseRecorder:
    # 这个记录器负责保存整个运行过程中每次接口调用的原始请求摘要和响应内容。
    def __init__(
        self,
        timezone_name: str,
        time_format: str,
        console_enabled: bool,
        file_enabled: bool,
        console_truncate: int,
        max_files: int = DEFAULT_MAX_FILES,
        max_age_days: int = DEFAULT_MAX_AGE_DAYS,
        max_bytes_per_file: int = 2_000_000,
        max_entry_chars: int = DEFAULT_MAX_ENTRY_CHARS,
        max_total_chars: int = DEFAULT_MAX_TOTAL_CHARS,
    ) -> None:
        self.timezone_name = timezone_name
        self.time_format = time_format
        self.console_enabled = console_enabled
        self.file_enabled = file_enabled
        # 控制台截断长度完全遵循配置值，具体合法性由配置加载阶段负责校验。
        self.console_truncate = console_truncate
        # 保留策略参数：数量、天数与单文件字节上限。
        self.max_files = max_files
        self.max_age_days = max_age_days
        self.max_bytes_per_file = max_bytes_per_file
        self.max_entry_chars = max_entry_chars
        self.max_total_chars = max_total_chars
        # entries 顺序保存本次运行产生的全部原始响应块。
        self.entries: list[str] = []
        # _recorded_chars 用于执行内存上限，超出后不再追加内容。
        self._recorded_chars = 0
        self._overflow_noted = False
        # output_path 只在 finalize 成功写出文件后记录最终绝对路径。
        self.output_path = ""

    def _pretty_text(self, payload: Any, fallback_text: str) -> str:
        # 响应正文如果能够按 JSON 格式化，就优先输出格式化后的结构化文本。
        if payload is not None:
            try:
                return json.dumps(payload, ensure_ascii=False, indent=2)
            except Exception:
                pass
        return fallback_text

    def _mask_secrets(self, value: Any) -> Any:
        # 请求摘要里会带上登录表单和推送参数，落盘/打印前统一脱敏，
        # 避免把密码、Bark device_key、token 写进控制台和 TXT 原始响应。
        if isinstance(value, dict):
            masked: dict[str, Any] = {}
            for key, item in value.items():
                if str(key).lower() in SECRET_FIELD_NAMES and isinstance(item, (str, int)):
                    text = str(item)
                    masked[key] = "******" if len(text) <= 4 else f"{text[:2]}******"
                else:
                    masked[key] = self._mask_secrets(item)
            return masked
        if isinstance(value, list):
            return [self._mask_secrets(item) for item in value]
        return value

    def record(
        self,
        stage: str,
        endpoint_name: str,
        request_summary: dict[str, Any],
        response_payload: Any,
        raw_text: str,
        error_text: str,
    ) -> None:
        # 内存上限到达后停止追加，避免长时间运行把整个响应体都留在内存里。
        if self._recorded_chars >= self.max_total_chars:
            if not self._overflow_noted:
                self._overflow_noted = True
                self.entries.append(
                    "=" * 88
                    + "\n记录已达本次运行的容量上限，后续响应不再写入内存与文件。"
                )
            return

        # 每次接口调用都会记录阶段名、接口名、请求摘要、原始响应和异常信息。
        timestamp_text = format_datetime(
            now_in_timezone(self.timezone_name), self.time_format
        )
        formatted_payload = self._pretty_text(response_payload, raw_text)
        if len(formatted_payload) > self.max_entry_chars:
            # 单条响应过长时只保留前段，避免一个异常响应挤占全部配额。
            formatted_payload = (
                formatted_payload[: self.max_entry_chars]
                + f"\n... 响应体超过 {self.max_entry_chars} 字符，已截断 ..."
            )
        block = [
            "=" * 88,
            f"记录时间: {timestamp_text}",
            f"阶段: {stage}",
            f"接口: {endpoint_name}",
            "请求摘要:",
            json.dumps(self._mask_secrets(request_summary), ensure_ascii=False, indent=2),
            "原始响应:",
            formatted_payload or "无响应正文",
        ]
        if error_text:
            block.extend(["异常信息:", error_text])
        block_text = "\n".join(block)
        self.entries.append(block_text)
        self._recorded_chars += len(block_text)

        if self.console_enabled:
            # 控制台预览在内容过长时只展示前半段，完整文本仍然保留在 entries 中。
            console_text = block_text
            if len(console_text) > self.console_truncate:
                console_text = (
                    f"{console_text[: self.console_truncate]}\n"
                    f"... 已截断，完整内容可通过 txt 原始响应输出查看 ..."
                )
            print(console_text)

    def finalize(self) -> str:
        # 当前运行过程只会写出一个 TXT 文件，文件名由时间戳和五位随机数组成。
        if not self.file_enabled or not self.entries:
            return ""

        # 输出目录按需创建，避免在未启用落盘时留下空目录。
        output_dir = Path("output") / "raw_responses"
        output_dir.mkdir(parents=True, exist_ok=True)
        filename = (
            f"{now_in_timezone(self.timezone_name).strftime('%Y%m%d%H%M%S')}_"
            f"{random.randint(10000, 99999)}.txt"
        )
        output_file = output_dir / filename
        text = "\n\n".join(self.entries)
        if len(text.encode("utf-8")) > self.max_bytes_per_file:
            text = _truncate_utf8(text, self.max_bytes_per_file)

        # 先写临时文件再原子替换：容器被强制终止时不会留下半截文件。
        fd, temp_name = tempfile.mkstemp(
            prefix=".raw-", suffix=".tmp", dir=str(output_dir)
        )
        temp_path = Path(temp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
            os.replace(temp_path, output_file)
        except OSError:
            temp_path.unlink(missing_ok=True)
            return ""

        # 写出后立即执行保留策略，保证目录大小有上限。
        prune_directory(
            output_dir,
            pattern="*.txt",
            max_files=self.max_files,
            max_age_days=self.max_age_days,
        )

        self.output_path = str(output_file.resolve())
        return self.output_path


def _truncate_utf8(text: str, max_bytes: int) -> str:
    # 按字节截断时避免把多字节字符切成半个，导致文件出现乱码。
    encoded = text.encode("utf-8")[:max_bytes]
    return encoded.decode("utf-8", errors="ignore") + "\n... 内容超过单文件上限，已截断 ..."
