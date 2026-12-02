# 习讯云「实习报告」相关接口封装（对齐 4.6.80 iOS 客户端）。
#
# 逆向来源：Payload/saas.app/saas（Mach-O，4.6.80 decrypted）
#   -[UserManager getReportWithType:pageNo:]            -> GET  Reports/StudentSearch
#   -[UserManager reportsConfigWithReportType:userType:] -> GET  Reports/Setting
#   -[UserManager reportDetailWithReportId:]            -> GET  Reports/Detail
#   -[UserManager subMitReportsWithReportType:...]      -> POST Reports/StudentOperator（表单）
#   -[UserManager deleteReportWithReportId:]            -> DELETE Reports/StudentOperator/{id}
#   -[UserManager reportMarkWithReportType:...]         -> GET  Reports/NoSubmit/List（教师端，学生无权限）
#
# 关键结论（已用真实账号验证）：
#   1. business_type 取值是 day / week / month，传 day_report 会被服务端拒绝（46001 业务类型不准确）；
#   2. 列表接口 Reports/StudentSearch 不返回起止日期，必须用 Reports/Detail?id= 才能拿到
#      start_date / end_date（epoch 秒），补写判定依赖这个详情接口；
#   3. 提交成功返回 {"code":20000,"data":null}，需要用列表/详情二次确认；
#   4. 报告内容 content 是「JSON 数组字符串」，数组元素为
#      {title, content, require, sort, word_count}。
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Callable

from curl_cffi import requests as curl_requests

from api.client import ApiClient, format_business_error
from api.endpoints import EndpointDefinition, build_app_headers, build_common_app_params
from core.models import ApiCallResult, ResolvedConfig
from support.response_recorder import ResponseRecorder
from support.session_store import clear_token, load_token, save_token

API_BASE = "https://api.xixunyun.com"
SEARCH_URL = f"{API_BASE}/Reports/StudentSearch"
SETTING_URL = f"{API_BASE}/Reports/Setting"
DETAIL_URL = f"{API_BASE}/Reports/Detail"
SUBMIT_URL = f"{API_BASE}/Reports/StudentOperator"
DELETE_URL_TEMPLATE = f"{API_BASE}/Reports/StudentOperator/{{report_id}}"
HOMEPAGE_URL = f"{API_BASE}/signin40/homepage"
UPLOAD_URL_TEMPLATE = f"{API_BASE}/file/form?token={{token}}"

# 报告类型：接口值 -> 中文名。
BUSINESS_TYPES = {"day": "日报", "week": "周报", "month": "月报"}
# 学生端报告类型标识（客户端内部使用，仅用于日志展示）。
REPORT_TYPE_LABELS = {
    "day_report": "日报",
    "week_report": "周报",
    "month_report": "月报",
}
# 签到记录里 sign_type=0 表示上班签到。
SIGN_TYPE_ON_DUTY = "0"

# 同一进程内复用 token，避免每次扫描都重新登录。
_TOKEN_CACHE: dict[str, tuple[str, float]] = {}
_TOKEN_LOCK = threading.Lock()
# 内存缓存有效期；磁盘上的 session_token.json 才是跨进程复用的主来源。
TOKEN_TTL_SECONDS = 12 * 60 * 60

# 服务端「会话已失效」业务码：HTTP 仍是 200，需要重新登录后重试。
SESSION_EXPIRED_CODES = {40510}
SESSION_EXPIRED_MARKERS = ("会话已失效", "请重新登录")


def _quiet_recorder(config: ResolvedConfig) -> ResponseRecorder:
    return ResponseRecorder(
        timezone_name=config.runtime.timezone_name,
        time_format=config.runtime.time_format,
        console_enabled=False,
        file_enabled=False,
        console_truncate=1200,
    )


def epoch_to_date(value: Any) -> date | None:
    # 详情接口的 start_date / end_date 是 epoch 秒字符串，这里兼容日期字符串与整数。
    if value is None:
        return None
    text = str(value).strip()
    if not text or text.lower() in {"none", "null"}:
        return None
    try:
        if text.isdigit():
            return datetime.fromtimestamp(int(text)).date()
    except (OSError, ValueError):
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def week_range(day: date) -> tuple[date, date]:
    # 与客户端一致：周一为一周开始，周日为结束。
    start = day - timedelta(days=day.weekday())
    return start, start + timedelta(days=6)


def month_range(day: date) -> tuple[date, date]:
    start = day.replace(day=1)
    if start.month == 12:
        next_month = start.replace(year=start.year + 1, month=1)
    else:
        next_month = start.replace(month=start.month + 1)
    return start, next_month - timedelta(days=1)


@dataclass(slots=True)
class ReportItem:
    # 列表接口返回的单条报告（只保留判定需要的字段）。
    report_id: str
    business_type: str
    create_time: datetime | None
    start_date: date | None = None
    end_date: date | None = None


class ReportApi:
    # 报告接口客户端：统一处理 token、公共参数和限流退避。
    def __init__(
        self, config: ResolvedConfig, token: str = "", allow_login: bool = True
    ) -> None:
        self.config = config
        # allow_login=False 时只使用已保存的会话，不会自动登录
        # （页面加载这类被动请求不应把手机端挤下线）。
        self.allow_login = allow_login
        self.token = token or self._cached_token()
        self.client = ApiClient(
            config.runtime.request_timeout_seconds,
            _quiet_recorder(config),
            config.api.tls_impersonate,
            config.runtime.proxy,
        )
        self.common_params = build_common_app_params(
            config.api.platform,
            config.api.from_source,
            config.api.app_version,
            config.account.school_id,
        )
        self.headers = build_app_headers(
            config.api.app_version,
            config.api.system_version,
            user_agent=config.api.user_agent,
        )
        # 报告接口需要连续请求几十次，复用 TLS 会话可以避免每次重新握手
        # （本项目网络环境下新建握手偶发 schannel/openssl 失败，重连一次就要十几秒）。
        self._session: curl_requests.Session | None = None

    # ------------------------------------------------------------------
    # token
    # ------------------------------------------------------------------
    def _cached_token(self) -> str:
        key = str(self.config.config_path)
        with _TOKEN_LOCK:
            cached = _TOKEN_CACHE.get(key)
            if cached and cached[1] > time.time():
                return cached[0]
        # 内存没有时读磁盘：WebUI / 调度器 / 命令行共用同一份 token，
        # 避免每个进程各登录一次把手机端会话挤掉。
        stored = load_token(self.config.config_path)
        if stored:
            with _TOKEN_LOCK:
                _TOKEN_CACHE[key] = (stored, time.time() + TOKEN_TTL_SECONDS)
        return stored

    @staticmethod
    def remember_token(config_path: str, token: str) -> None:
        with _TOKEN_LOCK:
            _TOKEN_CACHE[str(config_path)] = (
                token,
                time.time() + TOKEN_TTL_SECONDS,
            )
        save_token(config_path, token)

    @staticmethod
    def forget_token(config_path: str) -> None:
        with _TOKEN_LOCK:
            _TOKEN_CACHE.pop(str(config_path), None)
        clear_token(config_path)

    def ensure_token(self) -> str:
        # 其他进程（调度器/命令行）可能已经刷新过 token，优先采用磁盘上的最新值，
        # 避免继续使用已被挤下线的旧 token。
        stored = load_token(self.config.config_path)
        if stored and stored != self.token:
            self.token = stored
        if self.token:
            return self.token
        if not self.allow_login:
            raise RuntimeError("没有可用的登录会话（需要先执行一次签到或手动同步）")
        # 延迟导入，避免与 ai_report / main 形成循环依赖。
        from ai_report import login_with_config

        self.token = login_with_config(
            self.config, self.config.runtime.request_timeout_seconds
        )
        self.remember_token(self.config.config_path, self.token)
        return self.token

    def close(self) -> None:
        if self._session is not None:
            try:
                self._session.close()
            except Exception:  # noqa: BLE001
                pass
            self._session = None
        self.client.close()

    def _get_session(self) -> curl_requests.Session:
        if self._session is None:
            kwargs: dict[str, Any] = {
                "timeout": self.config.runtime.request_timeout_seconds,
            }
            if self.config.api.tls_impersonate:
                kwargs["impersonate"] = self.config.api.tls_impersonate
            proxy = (self.config.runtime.proxy or "").strip()
            if proxy:
                if "://" not in proxy:
                    proxy = f"http://{proxy}"
                kwargs["proxies"] = {"http": proxy, "https": proxy}
            self._session = curl_requests.Session(**kwargs)
        return self._session

    # ------------------------------------------------------------------
    # 底层请求
    # ------------------------------------------------------------------
    def _request(
        self,
        method: str,
        url: str,
        name: str,
        params: dict[str, Any],
        data: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        retries: int = 3,
    ) -> ApiCallResult:
        # 优先走复用会话；会话连续失败时才回退到 ApiClient（含系统 curl 兜底）。
        token = self.ensure_token()
        merged = dict(self.common_params)
        merged.update(params)
        merged["token"] = token
        request_headers = {**self.headers, **(headers or {})}
        last_error = ""
        for attempt in range(1, retries + 1):
            response = None
            try:
                response = self._get_session().request(
                    method,
                    url,
                    params=merged,
                    data=data,
                    headers=request_headers,
                )
                raw_text = response.text
                try:
                    parsed = response.json()
                except Exception:  # noqa: BLE001
                    parsed = None
                result = ApiCallResult(
                    endpoint_name=name,
                    http_status=response.status_code,
                    raw_text=raw_text,
                    json_body=parsed,
                    error_text="",
                )
            except Exception as exc:  # noqa: BLE001
                last_error = str(exc)
                result = ApiCallResult(
                    endpoint_name=name,
                    http_status=None,
                    raw_text="",
                    json_body=None,
                    error_text=last_error,
                )

            if result.http_status in (401, 403):
                # token 失效：清缓存重新登录后重试；被动请求（allow_login=False）不登录。
                if not self.allow_login:
                    return result
                self.forget_token(self.config.config_path)
                self.token = ""
                merged["token"] = self.ensure_token()
                continue
            if result.http_status in (429, 503):
                # 限流：按 Retry-After 或指数退避等待后重试。
                retry_after = None
                try:
                    raw_retry_after = (
                        response.headers.get("Retry-After") if response is not None else None
                    )
                    if raw_retry_after:
                        retry_after = float(raw_retry_after)
                except Exception:  # noqa: BLE001
                    retry_after = None
                wait_seconds = retry_after if retry_after is not None else min(
                    10.0 * attempt, 60.0
                )
                time.sleep(min(max(wait_seconds, 1.0), 120.0))
                continue
            if result.http_status == 200 and isinstance(result.json_body, dict):
                # 服务端「会话已失效」用业务码返回（HTTP 仍是 200），同样需要重新登录。
                code = result.json_body.get("code")
                message = str(result.json_body.get("message") or "")
                if code in SESSION_EXPIRED_CODES or any(
                    marker in message for marker in SESSION_EXPIRED_MARKERS
                ):
                    if not self.allow_login:
                        return result
                    self.forget_token(self.config.config_path)
                    self.token = ""
                    merged["token"] = self.ensure_token()
                    time.sleep(min(0.5 * attempt, 2.0))
                    continue
                return result
            if result.http_status is not None and result.http_status != 200:
                # 业务层错误（非 200）交给调用方判断，不再重试。
                return result
            time.sleep(min(1.0 * attempt, 4.0))

        # 被动请求不再做兜底重试（避免触发额外登录）。
        if not self.allow_login:
            return result
        # 会话路径完全失败时回退到 ApiClient。
        endpoint = EndpointDefinition(
            name=name,
            method=method,
            url=url,
            body_type="form" if data else "none",
            headers=request_headers,
        )
        return self.client.request(
            endpoint, stage=name, params=merged, data=data
        )

    # ------------------------------------------------------------------
    # 列表 / 详情 / 配置
    # ------------------------------------------------------------------
    def search_page(
        self, business_type: str, page_no: int = 1, page_size: int = 50
    ) -> tuple[list[dict], int]:
        result = self._request(
            "GET",
            SEARCH_URL,
            "报告列表接口",
            {
                "business_type": business_type,
                "page_size": str(page_size),
                "page_no": str(page_no),
                "order": "create_time.desc",
            },
        )
        if not isinstance(result.json_body, dict) or result.code != 20000:
            raise RuntimeError(
                f"报告列表查询失败: {format_business_error(result)}"
            )
        data = result.json_body.get("data") or {}
        items = data.get("list") or []
        try:
            total = int(data.get("count") or len(items))
        except (TypeError, ValueError):
            total = len(items)
        return [item for item in items if isinstance(item, dict)], total

    def all_reports(self, business_type: str, max_pages: int = 40) -> list[ReportItem]:
        collected: list[ReportItem] = []
        page_no = 1
        while page_no <= max_pages:
            items, total = self.search_page(business_type, page_no=page_no)
            for item in items:
                report_id = str(item.get("id") or "").strip()
                if not report_id:
                    continue
                created = None
                raw_created = str(item.get("create_time") or "").strip()
                if raw_created.isdigit():
                    try:
                        created = datetime.fromtimestamp(int(raw_created))
                    except (OSError, ValueError):
                        created = None
                collected.append(
                    ReportItem(
                        report_id=report_id,
                        business_type=business_type,
                        create_time=created,
                    )
                )
            if len(items) < 50 or page_no * 50 >= total:
                break
            page_no += 1
            time.sleep(0.6)
        return collected

    def detail(self, report_id: str) -> ReportItem:
        result = self._request("GET", DETAIL_URL, "报告详情接口", {"id": str(report_id)})
        if not isinstance(result.json_body, dict) or result.code != 20000:
            raise RuntimeError(f"报告详情查询失败: {format_business_error(result)}")
        data = result.json_body.get("data") or {}
        return ReportItem(
            report_id=str(data.get("id") or report_id),
            business_type=str(data.get("type") or ""),
            create_time=None,
            start_date=epoch_to_date(data.get("start_date")),
            end_date=epoch_to_date(data.get("end_date")),
        )

    def setting(self, business_type: str) -> list[dict]:
        # 报告配置：返回学校要求的段落（title / sort / require / word_count）。
        result = self._request(
            "GET", SETTING_URL, "报告配置接口", {"business_type": business_type}
        )
        if not isinstance(result.json_body, dict) or result.code != 20000:
            raise RuntimeError(f"报告配置查询失败: {format_business_error(result)}")
        data = result.json_body.get("data")
        if not isinstance(data, list):
            return []
        return [item for item in data if isinstance(item, dict)]

    # ------------------------------------------------------------------
    # 签到记录（用于判断"只签到没报告"的日期）
    # ------------------------------------------------------------------
    def homepage(self, month: str) -> dict:
        # 签到主页数据：mark_list、sign_in_month 等。
        result = self._request(
            "GET",
            HOMEPAGE_URL,
            "签到主页查询",
            {
                "entrance_year": "0",
                "graduate_year": "0",
                "month_date": month,
            },
        )
        if not isinstance(result.json_body, dict) or result.code != 20000:
            raise RuntimeError(f"签到主页查询失败: {format_business_error(result)}")
        data = result.json_body.get("data")
        return data if isinstance(data, dict) else {}

    def sign_days(self, month: str) -> list[date]:
        # month 形如 2026-11；返回该月有上班签到的日期（去重升序）。
        data = self.homepage(month)
        records = data.get("sign_in_month") or []
        days: set[date] = set()
        for record in records:
            if not isinstance(record, dict):
                continue
            if str(record.get("sign_type", "")).strip() != SIGN_TYPE_ON_DUTY:
                continue
            parsed = epoch_to_date(record.get("sign_time_text"))
            if parsed is None:
                parsed = epoch_to_date(record.get("sign_time"))
            if parsed is not None:
                days.add(parsed)
        return sorted(days)

    # ------------------------------------------------------------------
    # 提交 / 删除
    # ------------------------------------------------------------------
    def submit(self, payload: dict[str, str]) -> ApiCallResult:
        headers = {"Content-Type": "application/x-www-form-urlencoded"}
        return self._request(
            "POST", SUBMIT_URL, "提交报告接口", {}, data=payload, headers=headers
        )

    def delete(self, report_id: str) -> ApiCallResult:
        return self._request(
            "DELETE",
            DELETE_URL_TEMPLATE.format(report_id=report_id),
            "删除报告接口",
            {"id": str(report_id)},
        )


def build_submit_payload(
    business_type: str,
    start: date,
    end: date,
    sections: list[dict],
    attachment: str = "",
    address: str = "",
) -> dict[str, str]:
    # 对齐客户端 postDataWithFileId: 的字段集合。
    return {
        "business_type": business_type,
        "start_date": start.strftime("%Y/%m/%d"),
        "end_date": end.strftime("%Y/%m/%d"),
        "content": json.dumps(sections, ensure_ascii=False),
        "attachment": attachment or "",
        "address": address or "",
    }


def build_sections(setting: list[dict], contents: list[str]) -> list[dict]:
    # 用 Reports/Setting 的段落定义 + 生成好的正文拼出 content 数组。
    if not setting:
        return []
    sections: list[dict] = []
    for index, item in enumerate(setting):
        text = contents[index] if index < len(contents) else ""
        sections.append(
            {
                "title": str(item.get("title") or ""),
                "content": text,
                "require": str(item.get("require", "0")),
                "sort": str(item.get("sort", index + 1)),
                "word_count": str(item.get("word_count", "0")),
            }
        )
    return sections


def content_char_count(sections: list[dict]) -> int:
    return sum(len(str(item.get("content") or "")) for item in sections)
