# AI 实习报告（日报/周报/月报）生成与提交工具（本地运行版）。
# 流程参考 Turris-Babel/xixunyunsign 项目的 experimental（自动报告）命令，用 Python 重写：
#   1. 登录习讯云获取 token（也可通过 --token 直接复用已有 token）；
#   2. 上传报告图片附件到 /file/form（multipart 表单：addFile + input_name=addFile + business=report）；
#   3. 生成报告内容：调用 OpenAI 兼容接口（/chat/completions），可对接任意中转/自建服务；
#   4. 提交报告到 /Reports/StudentOperator（business_type / start_date / end_date / content / attachment）。
#
# 本文件同时被 scheduler.py（定时任务）直接调用：run_report_pipeline() 是可复用的执行入口。
#
# 常用示例：
#   python ai_report.py --role "Java 后端开发实习生" --month 2 --theme "物流系统后端开发" \
#     --base-url https://api.openai.com/v1 --api-key $env:OPENAI_API_KEY --model gpt-4o-mini --dry-run
#   python ai_report.py --business-type week --reference-history
from __future__ import annotations

import argparse
import calendar
import json
import os
import secrets
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# 上传接口地址：token 放在查询参数中，同时携带 Authorization 头（对齐参考项目抓包）。
UPLOAD_URL_TEMPLATE = "https://api.xixunyun.com/file/form?token={token}"
# 报告提交接口地址。
REPORT_URL_TEMPLATE = "https://api.xixunyun.com/Reports/StudentOperator?token={token}"
# OpenAI 兼容接口的默认地址（可在配置 report.base_url 中修改）。
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"

# 报告三个固定小节（标题、排序与参考项目保持一致）。
REPORT_SECTIONS = [
    {
        "title": "实习工作具体情况及实习任务完成情况",
        "content": "",
        "require": "1",
        "sort": 1,
    },
    {"title": "主要收获及工作成绩", "content": "", "require": "0", "sort": 2},
    {
        "title": "工作中的问题及需要老师的指导帮助",
        "content": "",
        "require": "0",
        "sort": 3,
    },
]

# 不同报告周期对应的中文名称与描述文本。
REPORT_NAME = {"day": "日报", "week": "周报", "month": "月报"}
PERIOD_TEXT = {"day": "今日", "week": "本周", "month": "本月"}

# 历史报告记录文件名（与配置文件同目录），用于"参考之前报告"功能。
# 每份成功提交的报告都会在这里留档；开启 reference_history 后生成时会引用对应范围的历史内容。
HISTORY_FILE_NAME = "report_history.json"
# 历史记录容量与引用长度限制，避免文件与提示词无限膨胀。
HISTORY_MAX_ENTRIES = 120
REFERENCE_ENTRY_TRIM = 800
REFERENCE_TOTAL_LIMIT = 6000

# 参考项目中网页端接口使用的浏览器风格请求头。
WEB_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "zh-CN,zh;q=0.9",
    "Origin": "https://www.xixunyun.com",
    "Referer": "https://www.xixunyun.com/",
}


@dataclass(slots=True)
class ReportOptions:
    # 这个对象描述一次报告生成与提交的全部参数，命令行与调度器共用。
    role: str = ""
    theme: str = ""
    month: int = 1
    business_type: str = "month"
    start_date: str = ""
    end_date: str = ""
    images: list[str] = field(default_factory=list)
    # api_key / base_url / model 描述使用的 OpenAI 兼容接口。
    api_key: str = ""
    base_url: str = ""
    model: str = ""
    content_file: str = ""
    dry_run: bool = False
    timeout: int = 60
    token: str = ""
    # reference_history 为 true 时，生成内容会参考历史报告：
    # 日报参考前几日日报；周报参考本周内日报；月报参考本月内日报+周报。默认关闭。
    reference_history: bool = False


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="习讯云 AI 实习报告（日报/周报/月报）生成与提交工具（本地运行版）",
    )
    parser.add_argument(
        "--config",
        default=os.getenv("XIXUNYUN_CONFIG_PATH", "config/config.json"),
        help="配置文件路径，默认 config/config.json（用于登录与读取 report 默认值）",
    )
    parser.add_argument("--token", default="", help="直接指定已登录的 token，跳过登录流程")
    parser.add_argument("--role", default="", help="实习岗位角色（默认读取配置 report.role）")
    parser.add_argument(
        "--theme",
        default="",
        help="生成主题，例如：物流管理系统后端开发（默认读取配置 report.theme）",
    )
    parser.add_argument(
        "--month", type=int, default=1, help="这是第几个月（用于生成内容时对月份的描述）"
    )
    parser.add_argument(
        "--business-type",
        default="month",
        help="报告类型：day 日报 / week 周报 / month 月报（默认 month）",
    )
    parser.add_argument(
        "--start-date",
        default="",
        help="开始日期，格式 2026/09/01（缺省时按报告类型自动推算）",
    )
    parser.add_argument(
        "--end-date",
        default="",
        help="结束日期，格式 2026/09/30（缺省时按报告类型自动推算）",
    )
    parser.add_argument(
        "--image",
        action="append",
        default=[],
        help="报告图片附件路径，可重复传入多张；不传则附件为空",
    )
    parser.add_argument(
        "--base-url",
        default="",
        help="OpenAI 兼容接口地址（默认读取配置 report.base_url，再默认 https://api.openai.com/v1）",
    )
    parser.add_argument(
        "--api-key",
        default="",
        help="AI 接口 Key；留空时读取配置 report.api_key / 环境变量 OPENAI_API_KEY",
    )
    parser.add_argument(
        "--model",
        default="",
        help="模型名（默认读取配置 report.model，再默认 gpt-4o-mini）",
    )
    parser.add_argument(
        "--content-file",
        default="",
        help="直接读取报告内容文件（JSON 数组，可包含原文的 title/content/require/sort 结构）",
    )
    parser.add_argument(
        "--reference-history",
        action="store_true",
        help="生成时参考历史报告（日报参考前几日日报，周报参考本周日报，月报参考本月日+周报）",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="只执行上传与内容生成，打印提交载荷但不真正提交报告"
    )
    parser.add_argument("--timeout", type=int, default=60, help="单次请求超时秒数，默认 60")
    return parser.parse_args()


def http_request(
    method: str, url: str, headers: dict[str, str], body: bytes | None, timeout: int
) -> tuple[int, str]:
    # 统一的极简 HTTP 调用封装：返回 (状态码, 响应文本)，HTTP 错误也按响应处理。
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def encode_multipart(
    fields: dict[str, str],
    file_field: str,
    filename: str,
    file_bytes: bytes,
    file_content_type: str,
) -> tuple[bytes, str]:
    # 手工构造 multipart 请求体，避免额外依赖并保证与参考项目字段名一致。
    boundary = "----XixunyunFormBoundary" + secrets.token_hex(12)
    chunks: list[bytes] = []
    for name, value in fields.items():
        chunks.append(
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"'
                f"\r\n\r\n{value}\r\n"
            ).encode("utf-8")
        )
    chunks.append(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{file_field}"; '
            f'filename="{filename}"\r\nContent-Type: {file_content_type}\r\n\r\n'
        ).encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def guess_content_type(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".png"}:
        return "image/png"
    if suffix in {".gif"}:
        return "image/gif"
    if suffix in {".webp"}:
        return "image/webp"
    return "image/jpeg"


# ---------------------------------------------------------------------------
# 历史报告记录（供"参考之前报告"功能使用）
# ---------------------------------------------------------------------------

def history_path_for(config_path: str) -> Path:
    return Path(config_path).resolve().parent / HISTORY_FILE_NAME


def load_report_history(config_path: str) -> list[dict]:
    # 历史记录不存在或损坏时按空列表处理，不影响正常生成流程。
    path = history_path_for(config_path)
    if not path.exists():
        return []
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    entries = parsed.get("entries") if isinstance(parsed, dict) else None
    if not isinstance(entries, list):
        return []
    return [item for item in entries if isinstance(item, dict)]


def save_report_history_entry(config_path: str, entry: dict) -> None:
    # 每份成功提交的报告都会留档，超出容量上限时丢弃最旧的记录。
    entries = load_report_history(config_path)
    entries.append(entry)
    entries = entries[-HISTORY_MAX_ENTRIES:]
    try:
        history_path_for(config_path).write_text(
            json.dumps({"entries": entries}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError as exc:
        print(f"[历史记录] 保存失败: {exc}")


def _parse_history_date(value: object) -> date | None:
    text = str(value or "").strip()
    if not text:
        return None
    # 历史记录里的日期是 ISO 格式，报告周期参数是 2026/10/05 形式，这里统一归一化。
    normalized = text[:10].replace("/", "-").replace(".", "-")
    try:
        return date.fromisoformat(normalized)
    except ValueError:
        return None


def collect_reference_context(
    config_path: str, business_type: str, start_date: str, end_date: str
) -> str:
    # 按报告类型收集需要参考的历史内容：
    #   day   日报：今天之前的最近 3 份日报；
    #   week  周报：报告周期内的日报；
    #   month 月报：报告周期内的日报与周报。
    entries = load_report_history(config_path)
    if not entries:
        return ""
    range_start = _parse_history_date(start_date)
    range_end = _parse_history_date(end_date)
    today = date.today()
    wanted_types = {"day": {"day"}, "week": {"day"}, "month": {"day", "week"}}.get(
        business_type, {"day"}
    )

    selected: list[tuple[date, dict]] = []
    for item in entries:
        item_type = str(item.get("type", "")).strip()
        item_date = _parse_history_date(item.get("date"))
        if item_type not in wanted_types or item_date is None:
            continue
        if business_type == "day":
            # 日报只参考今天之前的内容，避免引用当天已生成过的报告。
            if item_date >= today:
                continue
        elif range_start and range_end:
            if not (range_start <= item_date <= range_end):
                continue
        selected.append((item_date, item))
    selected.sort(key=lambda pair: pair[0])
    selected = selected[-3:] if business_type == "day" else selected[-15:]

    parts: list[str] = []
    total_length = 0
    for item_date, item in selected:
        content = str(item.get("content", "")).strip()
        if not content:
            continue
        if len(content) > REFERENCE_ENTRY_TRIM:
            content = content[:REFERENCE_ENTRY_TRIM] + "……"
        item_name = REPORT_NAME.get(str(item.get("type", "")), "报告")
        block = f"【{item_date.isoformat()} {item_name}】\n{content}"
        if total_length + len(block) > REFERENCE_TOTAL_LIMIT:
            break
        parts.append(block)
        total_length += len(block)
    return "\n\n".join(parts)


def upload_image(token: str, path: Path, timeout: int) -> str:
    # 上传单张图片，成功时返回服务端返回的 uri 字符串。
    file_bytes = path.read_bytes()
    body, content_type = encode_multipart(
        fields={"input_name": "addFile", "business": "report"},
        file_field="addFile",
        filename=f"img_{date.today().strftime('%Y%m%d')}_{secrets.token_hex(4)}{path.suffix or '.jpg'}",
        file_bytes=file_bytes,
        file_content_type=guess_content_type(path),
    )
    headers = {
        **WEB_HEADERS,
        "Content-Type": content_type,
        "Authorization": token,
    }
    # 上传同样必须使用浏览器 TLS 指纹，否则服务端会在握手阶段断开。
    from curl_cffi import requests as curl_requests

    try:
        response = curl_requests.post(
            UPLOAD_URL_TEMPLATE.format(token=token),
            data=body,
            headers=headers,
            timeout=timeout,
            impersonate="safari_ios",
        )
        status, text = response.status_code, response.text
    except Exception as exc:  # noqa: BLE001
        print(f"[上传附件] 请求失败: {exc}")
        return ""
    print(f"[上传附件] {path.name} -> HTTP {status}")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        print(f"[上传附件] 响应不是合法 JSON: {text[:300]}")
        return ""
    uri = str((payload.get("data") or {}).get("uri", "")).strip()
    if payload.get("code") != 20000 or not uri:
        print(f"[上传附件] 上传失败: code={payload.get('code')} message={payload.get('message')}")
        return ""
    return uri


def generate_content_ai(
    base_url: str,
    api_key: str,
    model: str,
    role: str,
    theme: str,
    month: int,
    business_type: str,
    timeout: int,
    reference_text: str = "",
    identity: str = "",
    period_label: str = "",
) -> str:
    # 调用 OpenAI 兼容的 Chat Completions 接口生成报告内容。
    # 可对接 OpenAI / DeepSeek / OneAPI / 各类中转服务，只需 base_url + api_key + model。
    report_name = REPORT_NAME.get(business_type, "月报")
    if business_type == "month":
        # 月报直接用「2026年11月」这样的报告周期描述，避免依赖「第几个月」这类容易填错的参数。
        if period_label.strip():
            intro = f"我是{role}。现在要求我回答作为{period_label.strip()}实习{report_name}的回复。"
        else:
            intro = f"我是{role}。现在要求我回答作为第{month}个月实习{report_name}的回复。"
    else:
        intro = f"我是{role}。现在要求我回答作为{PERIOD_TEXT.get(business_type, '本月')}实习{report_name}的回复。"
    # 身份提示词优先注入，让模型始终按用户设定的身份与主题写作。
    if identity.strip():
        intro = f"我的身份设定：{identity.strip()}\n{intro}"
    if theme.strip():
        intro += f"我实习负责的主题是：{theme.strip()}。"
    if reference_text.strip():
        intro += "请参考提供的之前报告内容，保持工作脉络的连续性，但不要与之前完全重复。"

    system_prompt = "你是一名实习报告写作助手，只输出要求的 JSON 内容，不输出任何其他文字。"
    if identity.strip():
        system_prompt += (
            "写作时必须严格代入给定的身份设定与报告主题，保持第一人称和岗位视角一致，"
            "不要写成与身份无关的通用套话。"
        )
    user_prompt = (
        intro
        + "请以 JSON 数组形式返回替换 content 后的完整结果，不要 markdown 代码块，不要多余文字。"
    )
    if reference_text.strip():
        user_prompt += "\n\n以下是我之前的报告内容（供参考，避免重复）：\n" + reference_text.strip()
    user_prompt += (
        "\n\n模板（保持结构与字段不变，填充各段 content 内容）：\n"
        + json.dumps(REPORT_SECTIONS, ensure_ascii=False)
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.8,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    url = base_url.rstrip("/") + "/chat/completions"
    status, text = http_request("POST", url, headers, body, timeout)
    if status != 200:
        raise RuntimeError(f"AI 接口调用失败: HTTP {status} {text[:300]}")
    parsed = json.loads(text)
    choices = parsed.get("choices") or []
    if not choices:
        raise RuntimeError(f"AI 接口响应缺少 choices: {text[:300]}")
    content = str((choices[0].get("message") or {}).get("content", "")).strip()
    if not content:
        raise RuntimeError(f"AI 接口响应内容为空: {text[:300]}")
    # 容忍模型偶尔用 markdown 代码块包裹 JSON 的情况。
    if content.startswith("```"):
        content = content.strip("`").strip()
        if content.lower().startswith("json"):
            content = content[4:].strip()
    return content


def resolve_date_range(
    business_type: str, start_date: str, end_date: str
) -> tuple[str, str]:
    # 参考项目使用 20xx/xx/xx 格式；未提供日期时按报告类型自动推算。
    def normalize(value: str) -> str:
        return value.strip().replace("-", "/").replace(".", "/")

    if start_date and end_date:
        return normalize(start_date), normalize(end_date)

    today = date.today()
    if business_type == "day":
        start = today
        end = today
    elif business_type == "week":
        start = today - timedelta(days=today.weekday())
        end = start + timedelta(days=6)
    else:
        start = today.replace(day=1)
        last_day = calendar.monthrange(today.year, today.month)[1]
        end = today.replace(day=last_day)
    return (
        normalize(start_date) or start.strftime("%Y/%m/%d"),
        normalize(end_date) or end.strftime("%Y/%m/%d"),
    )


def submit_report(token: str, data: dict[str, str], timeout: int) -> tuple[int, str]:
    # 提交报告：表单编码与客户端一致。
    # 注意：必须使用 curl_cffi 的浏览器 TLS 指纹，默认 urllib 指纹会被服务端直接断连。
    from curl_cffi import requests as curl_requests

    headers = {
        **WEB_HEADERS,
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "authorization": token,
    }
    try:
        response = curl_requests.post(
            REPORT_URL_TEMPLATE.format(token=token),
            data=data,
            headers=headers,
            timeout=timeout,
            impersonate="safari_ios",
        )
        return response.status_code, response.text
    except Exception as exc:  # noqa: BLE001
        return 0, str(exc)


def login_with_config(config, timeout: int) -> str:  # type: ignore[no-untyped-def]
    # 复用主程序的登录链路获取 token（与正式签到完全同源，避免重复维护两套登录逻辑）。
    import main as app
    from api.client import ApiClient
    from api.endpoints import build_app_headers
    from core.retry import RetryManager
    from support.logging_utils import RunLogger
    from support.response_recorder import ResponseRecorder

    logger = RunLogger(config.runtime.timezone_name, config.runtime.time_format)
    recorder = ResponseRecorder(
        timezone_name=config.runtime.timezone_name,
        time_format=config.runtime.time_format,
        console_enabled=False,
        file_enabled=False,
        console_truncate=1200,
    )
    client = ApiClient(timeout, recorder, config.api.tls_impersonate)
    retry_manager = RetryManager(
        config.runtime.retry_attempts,
        config.runtime.retry_interval_seconds,
        logger,
        rate_limit_attempts=config.runtime.rate_limit_attempts,
        max_interval_seconds=config.runtime.rate_limit_max_interval_seconds,
    )
    snapshot = app.ExecutionSnapshot(environment_label="AI 报告")
    try:
        app_version = app.resolve_app_version(config)
        device_uuid, registration_id, _identity_source = app.resolve_device_identity(config)
        app_headers = build_app_headers(
            app_version,
            config.api.system_version,
            user_agent=config.api.user_agent,
        )
        school_id = app.resolve_school_id(
            config, client, retry_manager, logger, snapshot, app_headers
        )
        login_result = app.login_account(
            config,
            school_id,
            client,
            retry_manager,
            logger,
            snapshot,
            app_version,
            device_uuid,
            registration_id,
            app_headers,
        )
        app.apply_login_snapshot(login_result, snapshot)
        if not snapshot.token:
            raise RuntimeError("登录成功但未取到 token")
        # 共享会话：写入配置目录，后续报告接口直接复用，减少重复登录。
        try:
            from support.session_store import save_token

            save_token(config.config_path, snapshot.token)
        except Exception:  # noqa: BLE001
            pass
        return snapshot.token
    finally:
        client.close()


def sections_from_ai_content(content: str, setting: list[dict]) -> list[dict]:
    # AI 返回的正文是 JSON 数组字符串；这里按学校配置（Reports/Setting）的段落顺序重新拼装，
    # 避免学校调整段落标题后 AI 返回的标题对不上导致提交内容为空。
    try:
        parsed = json.loads(content)
    except (json.JSONDecodeError, TypeError):
        parsed = None
    items = (
        [item for item in parsed if isinstance(item, dict)]
        if isinstance(parsed, list)
        else []
    )

    if not setting:
        by_title = {str(item.get("title", "")).strip(): item for item in items}
        sections: list[dict] = []
        for index, template in enumerate(REPORT_SECTIONS):
            source = by_title.get(template["title"]) or (
                items[index] if index < len(items) else {}
            )
            sections.append({**template, "content": str(source.get("content", "")).strip()})
        return sections

    by_title = {str(item.get("title", "")).strip(): item for item in items}
    sections = []
    for index, config in enumerate(setting):
        title = str(config.get("title") or "").strip()
        source = by_title.get(title)
        if source is None and index < len(items):
            source = items[index]
        sections.append(
            {
                "title": title,
                "content": str((source or {}).get("content", "")).strip(),
                "require": str(config.get("require", "0")),
                "sort": str(config.get("sort", index + 1)),
                "word_count": str(config.get("word_count", "0")),
            }
        )
    return sections


def generate_identity_prompt(
    base_url: str,
    api_key: str,
    model: str,
    role: str,
    theme: str,
    timeout: int,
) -> str:
    # 调用 AI 生成「自我身份提示词」：只输出一段第一人称身份设定，供用户确认后使用。
    role_text = role.strip() or DEFAULT_REPORT_ROLE
    theme_text = theme.strip()
    system_prompt = (
        "你是实习报告写作助手。只输出一段自我身份提示词正文，"
        "不要标题、不要引号、不要 markdown、不要任何解释。"
    )
    user_prompt = (
        f"我的实习岗位角色是：{role_text}。\n"
        + (f"我的实习主题是：{theme_text}。\n" if theme_text else "")
        + "请以第一人称「我」写一段 120~200 字的自我身份提示词，包含：\n"
        "1. 我的岗位身份与实习场景；\n"
        "2. 我负责的具体工作和关注重点；\n"
        "3. 对撰写实习报告的要求（保持该身份与主题、写具体工作细节、避免通用套话）。\n"
        "直接输出提示词正文。"
    )
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.7,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }
    url = base_url.rstrip("/") + "/chat/completions"
    status, text = http_request("POST", url, headers, body, timeout)
    if status != 200:
        raise RuntimeError(f"AI 接口调用失败: HTTP {status} {text[:300]}")
    parsed = json.loads(text)
    choices = parsed.get("choices") or []
    if not choices:
        raise RuntimeError(f"AI 接口响应缺少 choices: {text[:300]}")
    content = str((choices[0].get("message") or {}).get("content", "")).strip()
    if not content:
        raise RuntimeError(f"AI 接口响应内容为空: {text[:300]}")
    # 容忍模型加引号或代码块。
    if content.startswith("```"):
        content = content.strip("`").strip()
        if content.lower().startswith("text"):
            content = content[4:].strip()
    return content.strip().strip('"').strip("“”").strip()


def resolve_effective_theme(config, business_type: str, theme: str, start_date: str) -> str:
    # 周末日报：开启「周末不上班 + 周末生成日报」时，周末日期改用周末主题。
    if (
        business_type == "day"
        and config.report.skip_weekend
        and config.report.weekend_report
        and config.report.weekend_theme.strip()
    ):
        try:
            if datetime.strptime(start_date, "%Y/%m/%d").weekday() >= 5:
                return config.report.weekend_theme.strip()
        except ValueError:
            pass
    return theme


def period_already_submitted(
    config,  # type: ignore[no-untyped-def]
    token: str,
    business_type: str,
    start_date: str,
    end_date: str,
) -> bool:
    # 检查该周期是否已有报告：日报按天、周报按自然周、月报按自然月。
    # 只对创建时间接近该周期的报告取详情，避免每次都全量拉取。
    from report_api import ReportApi, week_range

    try:
        target_start = datetime.strptime(start_date, "%Y/%m/%d").date()
    except ValueError:
        return False
    since_ts = int(
        datetime(
            target_start.year, target_start.month, target_start.day
        ).timestamp()
    ) - 7 * 86400

    api = ReportApi(config, token=token)
    try:
        page_no = 1
        while page_no <= 10:
            items, total = api.search_page(business_type, page_no=page_no)
            if not items:
                break
            oldest = None
            for item in items:
                try:
                    created = int(str(item.get("create_time") or 0))
                except (TypeError, ValueError):
                    created = 0
                if created and (oldest is None or created < oldest):
                    oldest = created
                if created and created < since_ts:
                    continue
                report_id = str(item.get("id") or "").strip()
                if not report_id:
                    continue
                try:
                    detail = api.detail(report_id)
                except Exception:  # noqa: BLE001
                    continue
                if detail.start_date is None:
                    continue
                if business_type == "day" and detail.start_date == target_start:
                    return True
                if (
                    business_type == "week"
                    and week_range(detail.start_date)[0]
                    == week_range(target_start)[0]
                ):
                    return True
                if (
                    business_type == "month"
                    and (detail.start_date.year, detail.start_date.month)
                    == (target_start.year, target_start.month)
                ):
                    return True
            if oldest is not None and oldest < since_ts:
                break
            if page_no * 50 >= total:
                break
            page_no += 1
        return False
    finally:
        api.close()


def run_report_pipeline(options: ReportOptions, config_path: str) -> int:
    # 报告生成与提交的完整执行入口：命令行与调度器共用同一份实现。
    import main as app

    # 1) 加载配置并合并默认参数（命令行/任务参数优先，其次配置 report 区块）。
    try:
        environment = app.build_environment()
        config = app.load_config(config_path, environment.is_github_actions)
    except Exception as exc:  # noqa: BLE001
        print(f"[报告] 配置加载失败: {exc}")
        return 1

    role = options.role.strip() or config.report.role
    # 身份提示词：由「岗位角色」在 Web 端自动生成、用户可修改，这里直接注入 AI 提示词。
    identity = config.report.identity.strip()
    # 主题优先级：任务/命令行单独指定的 theme > 配置中对应报告类型的主题 > 报告总主题。
    theme_by_type = {
        "day": config.report.theme_day,
        "week": config.report.theme_week,
        "month": config.report.theme_month,
    }
    theme = (
        options.theme.strip()
        or theme_by_type.get(options.business_type, "").strip()
        or config.report.theme.strip()
    )
    api_key = (
        options.api_key.strip()
        or config.report.api_key.strip()
        or os.getenv("OPENAI_API_KEY", "").strip()
    )
    base_url = (
        options.base_url.strip()
        or config.report.base_url.strip()
        or DEFAULT_OPENAI_BASE_URL
    )
    model = options.model.strip() or config.report.model

    # 报告周期先解析出来，供历史参考范围过滤和后续提交共用。
    start_date, end_date = resolve_date_range(
        options.business_type, options.start_date, options.end_date
    )

    # 周末日报：开启「周末不上班 + 周末生成日报」时，周末日期改用周末主题。
    theme = resolve_effective_theme(
        config, options.business_type, theme, start_date
    )

    # 月报用实际报告周期描述（如 2026年11月），不再依赖「第几个月」。
    period_label = ""
    if options.business_type == "month":
        try:
            period_day = datetime.strptime(start_date, "%Y/%m/%d").date()
            period_label = f"{period_day.year}年{period_day.month}月"
        except ValueError:
            period_label = ""

    # 推送里展示的报告周期：日报显示单日，周报/月报显示区间。
    notify_period = (
        start_date
        if options.business_type == "day"
        else f"{start_date} ~ {end_date}"
    )

    from messaging.report_notifier import notify_report

    # 2) 先获取 token：后面的重复检查需要调用报告列表接口。
    #    优先复用保存的登录会话，避免每次执行都重新登录把手机端挤下线。
    from support.session_store import load_token

    token = options.token.strip()
    if token:
        print("[登录] 已使用提供的 token")
    else:
        token = load_token(config.config_path)
        if token:
            print("[登录] 已复用保存的登录会话")
        else:
            print("[登录] 正在登录习讯云获取 token……")
            try:
                token = login_with_config(config, options.timeout)
            except Exception as exc:  # noqa: BLE001
                print(f"[登录] 失败: {exc}")
                notify_report(
                    config, options.business_type, notify_period, False, f"登录失败: {exc}"
                )
                return 1
            print("[登录] 成功")

    # 3) 重复检查：同一周期已有报告时直接跳过，避免重启/重试导致重复提交。
    if not options.dry_run:
        try:
            if period_already_submitted(
                config, token, options.business_type, start_date, end_date
            ):
                print(
                    f"[提交] {REPORT_NAME.get(options.business_type, '报告')}"
                    f" {notify_period} 已存在，跳过本次提交"
                )
                return 0
        except Exception as exc:  # noqa: BLE001
            print(f"[重复检查] 检查失败，继续正常流程: {exc}")

    # 检查过程可能刷新过会话，提交前重新读取一次磁盘 token。
    fresh_token = load_token(config.config_path)
    if fresh_token:
        token = fresh_token

    # 4) 按需收集历史报告作为生成参考（默认关闭，任务里可单独开启）。
    reference_text = ""
    if options.reference_history:
        reference_text = collect_reference_context(
            config_path, options.business_type, start_date, end_date
        )
        if reference_text:
            print(
                f"[历史参考] 已收集历史报告内容 {len(reference_text)} 字符"
                f"（{REPORT_NAME.get(options.business_type, '报告')}参考规则）"
            )
        else:
            print("[历史参考] 暂无可参考的历史报告，按全新内容生成")

    # 3) 生成内容（仅 AI 生成；如需完全自定义内容可改用 content_file）。
    if options.content_file:
        content = Path(options.content_file).read_text(encoding="utf-8").strip()
        print(f"[报告内容] 已从文件读取，共 {len(content)} 字符")
    else:
        if not api_key:
            print(
                "[报告内容] 未配置 AI 接口 api_key"
                "（可在配置 report.api_key 或环境变量 OPENAI_API_KEY 中填写）"
            )
            notify_report(
                config, options.business_type, notify_period, False, "未配置 AI 接口 Key"
            )
            return 1
        if not model:
            print("[报告内容] 未配置模型名称（report.model）")
            notify_report(
                config, options.business_type, notify_period, False, "未配置模型名称"
            )
            return 1
        print(f"[报告内容] 调用 AI 生成（{base_url} · {model}）……")
        try:
            content = generate_content_ai(
                base_url,
                api_key,
                model,
                role,
                theme,
                options.month,
                options.business_type,
                options.timeout,
                reference_text,
                identity,
                period_label,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[报告内容] AI 生成失败: {exc}")
            notify_report(
                config, options.business_type, notify_period, False, f"AI 生成失败: {exc}"
            )
            return 1
        print("[报告内容] AI 生成完成")

    if not content:
        print("[报告内容] 生成结果为空，终止")
        notify_report(config, options.business_type, notify_period, False, "生成结果为空")
        return 1

    # 5) 上传附件（可选，多张图片的 uri 用逗号拼接）。
    attachment_uris: list[str] = []
    for image_path in options.images:
        path = Path(image_path)
        if not path.exists():
            print(f"[上传附件] 文件不存在: {path}")
            return 1
        uri = upload_image(token, path, options.timeout)
        if not uri:
            return 1
        attachment_uris.append(uri)
        print(f"[上传附件] uri = {uri}")

    # 6) 提交报告（走报告接口封装：优先 Reports/Setting 的段落定义，并做提交后校验）。
    from report_api import ReportApi, build_sections, build_submit_payload

    try:
        start_day = datetime.strptime(start_date, "%Y/%m/%d").date()
        end_day = datetime.strptime(end_date, "%Y/%m/%d").date()
    except ValueError:
        print(f"[提交] 日期格式不正确: {start_date} ~ {end_date}")
        return 1

    api = ReportApi(config, token=token)
    try:
        try:
            setting = api.setting(options.business_type)
        except Exception as exc:  # noqa: BLE001
            print(f"[报告配置] 读取失败，使用内置段落结构: {exc}")
            setting = []

        sections = sections_from_ai_content(content, setting)
        submit_data = build_submit_payload(
            options.business_type,
            start_day,
            end_day,
            sections,
            attachment=",".join(attachment_uris),
            address=config.account.address,
        )
        print("—" * 60)
        print(
            f"报告类型: {options.business_type} | 起止日期: {start_date} ~ {end_date}"
            f" | 岗位: {role} | 主题: {theme or '未指定'}"
            f" | 身份提示词: {'已启用' if identity else '未设置'}"
        )
        print(f"段落数量: {len(sections)} | 附件数量: {len(attachment_uris)}")
        print(f"正文预览: {sections[0]['content'][:200] if sections else content[:200]}")

        if options.dry_run:
            print("[提交] dry-run 已启用，打印提交载荷后结束（未真正提交）")
            print(json.dumps(submit_data, ensure_ascii=False)[:2000])
            return 0

        result = api.submit(submit_data)
        print(f"[提交] HTTP {result.http_status} code={result.code}")
        print(f"[提交] 响应: {(result.raw_text or '')[:500]}")
        if result.code != 20000:
            print("[提交] 报告提交失败，请根据响应信息检查参数或稍后重试")
            notify_report(
                config,
                options.business_type,
                notify_period,
                False,
                str(result.message or (result.raw_text or "")[:200] or result.code),
            )
            return 1

        print("[提交] 报告提交成功")
        notify_report(
            config,
            options.business_type,
            notify_period,
            True,
            f"业务码 {result.code}",
        )
        # 提交后回查列表，确认报告确实落库（服务端成功时 data 为空，无法直接拿到 id）。
        try:
            items, _ = api.search_page(options.business_type, page_no=1)
            print(f"[提交] 报告列表已刷新，当前该类型共 {len(items)} 条（首页）")
        except Exception as exc:  # noqa: BLE001
            print(f"[提交] 列表回查失败（不影响提交结果）: {exc}")

        # 成功提交后写入本地历史记录，供后续"参考之前报告"使用。
        save_report_history_entry(
            config_path,
            {
                "type": options.business_type,
                "date": date.today().isoformat(),
                "start_date": start_date,
                "end_date": end_date,
                "role": role,
                "theme": theme,
                "content": content,
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            },
        )
        print("[历史记录] 已保存本次报告内容")
        return 0
    finally:
        api.close()


def main() -> int:
    # Windows 控制台默认 GBK 编码时，保证中文和 JSON 内容可以正常打印。
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args()
    options = ReportOptions(
        role=args.role,
        theme=args.theme,
        month=args.month,
        business_type=args.business_type,
        start_date=args.start_date,
        end_date=args.end_date,
        images=list(args.image),
        api_key=args.api_key,
        base_url=args.base_url,
        model=args.model,
        content_file=args.content_file,
        dry_run=args.dry_run,
        timeout=args.timeout,
        token=args.token,
        reference_history=args.reference_history,
    )
    return run_report_pipeline(options, args.config)


if __name__ == "__main__":
    raise SystemExit(main())
