# 这个模块集中维护习讯云接口的静态定义，以及和真实客户端一致的请求头构造规则。
# 请求方法、接口地址、默认请求头和请求体类型都只在这里声明，业务层只负责读取结果。
from __future__ import annotations

from dataclasses import dataclass

# 这几个默认值直接对齐 ProxyPin10-7_21_04_55.har 中真实 iOS 客户端的请求特征。
# 客户端版本会同时出现在 URL 查询参数、POST 表单和 User-Agent 中。
DEFAULT_APP_VERSION = "4.6.76"
DEFAULT_SYSTEM_VERSION = "27.0"
# 参考 HAR：iOS 客户端查询参数 platform=1，表单 platform=1。
DEFAULT_PLATFORM = "1"
DEFAULT_FROM_SOURCE = "app"
# Android 包名（登录表单 app_id 字段）。
APP_PACKAGE_ID = "cn.vanber.xixunyun.saas"


@dataclass(frozen=True, slots=True)
class EndpointDefinition:
    # 这个数据结构描述单个接口的静态元信息。
    # name 表示接口在日志、错误提示和阶段结果中的展示名称。
    name: str
    # method 表示调用当前接口时使用的 HTTP 方法。
    method: str
    # url 保存当前接口的完整访问地址。
    url: str
    # body_type 表示请求体编码方式，用来区分表单请求和无请求体请求。
    body_type: str
    # headers 保存当前接口默认附带的请求头。
    headers: dict[str, str]


def build_app_user_agent(app_version: str, system_version: str) -> str:
    # 参考 HAR 中真实 iOS 客户端的 User-Agent 形态。
    # 形如：saas/4.6.76 (iPhone; iOS 27.0; Scale/3.00)
    return f"saas/{app_version} (iPhone; iOS {system_version}; Scale/3.00)"


def build_app_headers(
    app_version: str,
    system_version: str,
    content_type: str | None = None,
    user_agent: str = "",
) -> dict[str, str]:
    # 这套请求头对应 HAR 中 iOS 客户端发出的全部关键头部。
    # 表单类请求会额外带上 Content-Type；GET 请求则不携带该头部。
    headers = {
        "User-Agent": user_agent or build_app_user_agent(app_version, system_version),
        "Accept": "*/*",
        "Accept-Language": "zh-Hans-CN;q=1",
        "Connection": "keep-alive",
    }
    if content_type:
        headers["Content-Type"] = content_type
    return headers


# 学校查询接口不使用任何鉴权参数，只保留最基础的访问特征。
MOBILE_DEFAULT_HEADERS = build_app_headers(
    DEFAULT_APP_VERSION, DEFAULT_SYSTEM_VERSION
)


SCHOOL_MAP_ENDPOINT = EndpointDefinition(
    # 这个接口用于根据学校名称获取学校 ID 列表。
    name="获取学校 ID 接口",
    method="GET",
    url="https://api.xixunyun.com/login/schoolmap",
    body_type="none",
    headers=MOBILE_DEFAULT_HEADERS,
)


LOGIN_ENDPOINT = EndpointDefinition(
    # 这个接口用于账号密码登录，并返回 token 和用户资料。
    name="账号登录接口",
    method="POST",
    url="https://api.xixunyun.com/login/api",
    body_type="form",
    headers={**MOBILE_DEFAULT_HEADERS, "Content-Type": "application/x-www-form-urlencoded"},
)


SIGN_HOME_ENDPOINT = EndpointDefinition(
    # 这个接口用于查询当前签到状态、本月签到记录和签到资源信息。
    name="签到查询接口",
    method="GET",
    url="https://api.xixunyun.com/signin40/homepage",
    body_type="none",
    headers=MOBILE_DEFAULT_HEADERS,
)


SIGN_SUBMIT_ENDPOINT = EndpointDefinition(
    # 这个接口用于提交签到请求。
    name="发起签到接口",
    method="POST",
    url="https://api.xixunyun.com/signin_rsa",
    body_type="form",
    headers={**MOBILE_DEFAULT_HEADERS, "Content-Type": "application/x-www-form-urlencoded"},
)


def build_common_app_params(
    platform: str, from_source: str, app_version: str, school_id: str
) -> dict[str, str]:
    # 参考 HAR，三个业务接口的 URL 查询参数都带有这一组公共字段。
    return {
        "platform": platform,
        "from": from_source,
        "school_id": school_id,
        "version": app_version,
    }


def build_login_version(current_year: int | None) -> str:
    # 兼容入口：当配置把 api.app_version 设置为 auto 时，按年份推导版本号历史区间。
    # 新版本默认直接使用 HAR 验证过的 4.6.76，不再依赖这里的结果。
    if current_year is None:
        return DEFAULT_APP_VERSION
    if current_year <= 2026:
        return DEFAULT_APP_VERSION

    # 2026 年之后的版本号会按既有规则逐年递增（仅作为 auto 模式的粗略回退）。
    version_number = 4.9 + (current_year - 2026) * 0.1
    return f"{version_number:.2f}"
