# AI 实习报告（日报/周报/月报）生成与提交工具（本地运行版）。
# 流程参考 Turris-Babel/xixunyunsign 项目的 experimental（自动报告）命令，用 Python 重写：
#   1. 登录习讯云获取 token（也可通过 --token 直接复用已有 token）；
#   2. 上传报告图片附件到 /file/form（multipart 表单：addFile + input_name=addFile + business=report）；
#   3. 生成报告内容：优先调用 Gemini API，未提供 Key 时使用内置离线模板；
#   4. 提交报告到 /Reports/StudentOperator（business_type / start_date / end_date / content / attachment）。
#
# 本文件同时被 scheduler.py（定时任务）直接调用：run_report_pipeline() 是可复用的执行入口。
#
# 常用示例：
#   python ai_report.py --role "Java 后端开发实习生" --month 2 --start-date 2026/09/01 --end-date 2026/09/30 --image ./report.jpg --api-key $env:GEMINI_API_KEY
#   python ai_report.py --business-type week --theme "物流系统后端开发" --dry-run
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
# Gemini 生成接口地址模板。
GEMINI_URL_TEMPLATE = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
)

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
    api_key: str = ""
    model: str = ""
    generator: str = ""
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
        "--api-key",
        default="",
        help="Gemini API Key；留空时读取配置 report.api_key / 环境变量 GEMINI_API_KEY，仍为空则使用离线模板",
    )
    parser.add_argument(
        "--model",
        default="",
        help="Gemini 模型名（默认读取配置 report.model，再默认 gemini-1.5-flash）",
    )
    parser.add_argument(
        "--generator",
        choices=["", "auto", "gemini", "template"],
        default="",
        help="内容生成方式：auto（有 Key 用 Gemini，否则模板）/ gemini / template",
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
    status, text = http_request(
        "POST", UPLOAD_URL_TEMPLATE.format(token=token), headers, body, timeout
    )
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


def generate_content_template(
    role: str, theme: str, month: int, business_type: str, reference_text: str = ""
) -> str:
    # 离线模板：不依赖 AI 服务也能生成一份结构完整的报告草稿。
    period_text = PERIOD_TEXT.get(business_type, "本月")
    theme_text = theme.strip() or f"{role}岗位的日常工作"
    continue_text = (
        "在之前报告内容的基础上，本阶段继续推进了新的任务并完成了相应工作安排；"
        if reference_text.strip()
        else ""
    )
    sections = [
        {
            "title": REPORT_SECTIONS[0]["title"],
            "content": (
                f"{period_text}为实习第 {month} 个月，我作为{role}，围绕{theme_text}"
                f"完成了岗位安排的学习任务与开发辅助工作："
                f"{continue_text}"
                f"参与需求讨论、按计划完成分配的模块开发与联调、"
                f"整理测试记录并配合修复缺陷，按时完成{period_text}的实习任务。"
            ),
            "require": "1",
            "sort": 1,
        },
        {
            "title": REPORT_SECTIONS[1]["title"],
            "content": (
                f"通过{period_text}围绕{theme_text}的实践，"
                f"我进一步熟悉了{role}岗位的协作流程与工具链，"
                f"提升了代码规范意识、问题定位能力和文档整理能力，"
                f"能够独立完成常规任务并在组内评审中吸收改进建议。"
            ),
            "require": "0",
            "sort": 2,
        },
        {
            "title": REPORT_SECTIONS[2]["title"],
            "content": (
                "在复杂业务理解与边界场景处理上还不够熟练，"
                "希望老师在后续实习中给予业务背景和设计思路方面的指导，"
                "帮助我进一步提高独立解决问题的能力。"
            ),
            "require": "0",
            "sort": 3,
        },
    ]
    return json.dumps(sections, ensure_ascii=False)


def generate_content_gemini(
    api_key: str,
    model: str,
    role: str,
    theme: str,
    month: int,
    business_type: str,
    timeout: int,
    reference_text: str = "",
) -> str:
    # 调用 Gemini 生成报告内容，提示词结构对齐参考项目的 experimental 命令。
    report_name = REPORT_NAME.get(business_type, "月报")
    if business_type == "month":
        intro = f"我是{role}。现在要求我回答作为第{month}个月实习{report_name}的回复。"
    else:
        intro = f"我是{role}。现在要求我回答作为{PERIOD_TEXT.get(business_type, '本月')}实习{report_name}的回复。"
    if theme.strip():
        intro += f"我实习负责的主题是：{theme.strip()}。"
    if reference_text.strip():
        intro += "请参考我提供的之前报告内容，保持工作脉络的连续性，但不要与之前完全重复。"
    prompt = (
        intro
        + "以替换content里的内容返回给我，以api的形式返回给我，"
        "不要回复其他的任何信息，不要```json和\\n"
    )
    skeleton = json.dumps(REPORT_SECTIONS, ensure_ascii=False)
    contents: list[dict] = [{"role": "user", "parts": [{"text": prompt}]}]
    if reference_text.strip():
        contents.append(
            {
                "role": "user",
                "parts": [
                    {
                        "text": (
                            "以下是我之前的报告内容（供参考，避免重复）：\n"
                            + reference_text.strip()
                        )
                    }
                ],
            }
        )
    contents.append({"role": "user", "parts": [{"text": skeleton}]})
    body = json.dumps({"contents": contents}, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    status, text = http_request(
        "POST",
        GEMINI_URL_TEMPLATE.format(model=model, key=api_key),
        headers,
        body,
        timeout,
    )
    if status != 200:
        raise RuntimeError(f"Gemini 调用失败: HTTP {status} {text[:300]}")
    parsed = json.loads(text)
    candidates = parsed.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Gemini 响应缺少 candidates: {text[:300]}")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    if not parts:
        raise RuntimeError(f"Gemini 响应缺少 content.parts: {text[:300]}")
    return str(parts[0].get("text", "")).strip()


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
    # 提交报告：表单编码与参考项目完全一致。
    body = urllib.parse.urlencode(data).encode("utf-8")
    headers = {
        **WEB_HEADERS,
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "authorization": token,
    }
    return http_request(
        "POST", REPORT_URL_TEMPLATE.format(token=token), headers, body, timeout
    )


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
        config.runtime.retry_attempts, config.runtime.retry_interval_seconds, logger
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
        return snapshot.token
    finally:
        client.close()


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
    # 主题优先级：任务/命令行单独指定的 theme > 配置中对应报告类型的主题 > 通用兜底主题。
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
        or os.getenv("GEMINI_API_KEY", "").strip()
    )
    model = options.model.strip() or config.report.model
    generator = (options.generator or config.report.generator or "auto").strip()

    # 报告周期先解析出来，供历史参考范围过滤和后续提交共用。
    start_date, end_date = resolve_date_range(
        options.business_type, options.start_date, options.end_date
    )

    # 2) 按需收集历史报告作为生成参考（默认关闭，任务里可单独开启）。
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

    # 3) 生成内容。
    if options.content_file:
        content = Path(options.content_file).read_text(encoding="utf-8").strip()
        print(f"[报告内容] 已从文件读取，共 {len(content)} 字符")
    elif generator == "template" or (generator == "auto" and not api_key):
        content = generate_content_template(
            role, theme, options.month, options.business_type, reference_text
        )
        print("[报告内容] 使用内置离线模板生成")
    else:
        if not api_key:
            print("[报告内容] 未提供 Gemini API Key，且强制使用 gemini 生成模式")
            return 1
        print(f"[报告内容] 调用 Gemini 生成（模型 {model}）……")
        content = generate_content_gemini(
            api_key,
            model,
            role,
            theme,
            options.month,
            options.business_type,
            options.timeout,
            reference_text,
        )
        print("[报告内容] Gemini 生成完成")

    if not content:
        print("[报告内容] 生成结果为空，终止")
        return 1

    # 4) 获取 token。
    token = options.token.strip()
    if not token:
        print("[登录] 正在登录习讯云获取 token……")
        try:
            token = login_with_config(config, options.timeout)
        except Exception as exc:  # noqa: BLE001
            print(f"[登录] 失败: {exc}")
            return 1
        print("[登录] 成功")
    else:
        print("[登录] 已使用提供的 token")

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

    # 6) 提交报告。
    submit_data = {
        "business_type": options.business_type,
        "start_date": start_date,
        "end_date": end_date,
        "content": content,
        "attachment": ",".join(attachment_uris),
    }
    print("—" * 60)
    print(
        f"报告类型: {options.business_type} | 起止日期: {start_date} ~ {end_date}"
        f" | 岗位: {role} | 主题: {theme or '未指定'}"
    )
    print(f"附件数量: {len(attachment_uris)}")
    print(f"正文预览: {content[:200]}{'……' if len(content) > 200 else ''}")

    if options.dry_run:
        print("[提交] dry-run 已启用，打印提交载荷后结束（未真正提交）")
        print(json.dumps(submit_data, ensure_ascii=False)[:2000])
        return 0

    status, text = submit_report(token, submit_data, options.timeout)
    print(f"[提交] HTTP {status}")
    print(f"[提交] 响应: {text[:500]}")
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        payload = {}
    if payload.get("code") == 20000:
        print("[提交] 报告提交成功")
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
    print("[提交] 报告提交失败，请根据响应信息检查参数或稍后重试")
    return 1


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
        model=args.model,
        generator=args.generator,
        content_file=args.content_file,
        dry_run=args.dry_run,
        timeout=args.timeout,
        token=args.token,
        reference_history=args.reference_history,
    )
    return run_report_pipeline(options, args.config)


if __name__ == "__main__":
    raise SystemExit(main())
