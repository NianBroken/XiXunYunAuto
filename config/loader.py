# 这个模块统一负责配置文件读取、补值、来源标记和运行前校验。
# 主流程只接收解析完成后的配置对象，不直接操作原始 JSON 结构。
from __future__ import annotations

import json
import os
import re
from copy import deepcopy
from pathlib import Path
from typing import Any

from core.models import (
    AccountConfig,
    ApiConfig,
    NotificationConfig,
    ReportConfig,
    ResolvedConfig,
    ScheduleConfig,
    ScheduleTaskConfig,
    SignConfig,
    RuntimeOptions,
)


# 这个环境变量名用于在 GitHub Actions 中直接接收消息推送开关。
# 当整包 Secret JSON 没有给出 notification.enabled 时，会回退到这里继续解析。
NOTIFICATION_ENABLED_ENV_NAME = "XIXUNYUN_NOTIFICATION_ENABLED"
# 这些默认值会在配置字段缺失或引导阶段预读取时统一接管，保证正式加载和预判逻辑使用同一套基线。
DEFAULT_TIMEZONE_NAME = "Asia/Shanghai"
DEFAULT_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
DEFAULT_ADDRESS_NAME = "中国"
DEFAULT_RESPONSE_CONSOLE_TRUNCATE = 1200
DEFAULT_REQUEST_TIMEOUT_SECONDS = 30
DEFAULT_RETRY_ATTEMPTS = 3
DEFAULT_RETRY_INTERVAL_SECONDS = 5
# 限流（HTTP 429/503）默认额外重试次数与单次等待上限：服务端按出口 IP 计时，
# 固定 5 秒重试三次只会连续吃 429，必须给足退避预算。
# 默认 4 次约覆盖 2.5 分钟；仍失败则交给调度器每 10 分钟重试一次，避免单次运行占满整个签到窗口。
DEFAULT_RATE_LIMIT_ATTEMPTS = 4
DEFAULT_RATE_LIMIT_MAX_INTERVAL_SECONDS = 300
DEFAULT_SIGN_SUBMIT_DELAY_SECONDS = 3
# 原始响应落盘目录的默认保留上限（数量 / 天数），用于控制长期运行的磁盘占用。
DEFAULT_RAW_RESPONSE_MAX_FILES = 50
DEFAULT_RAW_RESPONSE_MAX_AGE_DAYS = 7
DEFAULT_TARGET_SIGN_TYPE = "上班"
# 每天签到次数上限默认值（学校实测超过会被服务端以 64032 拒绝）。
DEFAULT_SIGN_DAILY_LIMIT = 2
# api 区块的默认值与 ProxyPin10-7_21_04_55.har 中真实客户端保持一致。
DEFAULT_APP_VERSION = "4.6.76"
DEFAULT_API_PLATFORM = "1"
DEFAULT_FROM_SOURCE = "app"
DEFAULT_SYSTEM_VERSION = "27.0"
DEFAULT_DEVICE_MODEL = "iPhone"
DEFAULT_TLS_IMPERSONATE = "safari_ios"
# 时间表与报告默认值。
DEFAULT_CATCH_UP_MINUTES = 30
# 任务失败后的自动重试：默认每 10 分钟一次，每天最多 8 次（同时受签到窗口结束时间约束）。
DEFAULT_FAILED_RETRY_INTERVAL_MINUTES = 10
DEFAULT_FAILED_RETRY_MAX_ATTEMPTS = 8
DEFAULT_REPORT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_REPORT_MODEL = "gpt-4o-mini"
DEFAULT_REPORT_ROLE = "幼儿园小班老师实习生"
# 报告总主题默认值：所有报告类型共用的兜底主题。
DEFAULT_REPORT_THEME = "在幼儿园做小班实习生老师"
# 周末日报主题默认值（开启「周末生成日报」后使用）。
DEFAULT_WEEKEND_THEME = "在家反思和学习，提升自己"
# 实习开始时间默认值：早于该日期的报告不再统计（支持 YYYY-MM-DD 或 MM-DD）。
DEFAULT_INTERNSHIP_START = "2026-09-01"
# 这两个默认环境变量名分别对应整包 Secret JSON 和 GitHub Actions 手动输入的强制推送开关。
DEFAULT_SECRET_OVERRIDES_ENV_NAME = "XIXUNYUN_SECRET_OVERRIDES_JSON"
DEFAULT_FORCE_PUSH_ENV_NAME = "XIXUNYUN_FORCE_PUSH"


class ConfigError(Exception):
    # 这个异常用于表示配置内容本身存在问题，错误信息需要能直接指导用户定位。
    pass


def load_config(
    config_path: str,
    is_github_actions: bool,
    field_overrides: dict[str, str] | None = None,
) -> ResolvedConfig:
    # 配置读取流程固定为先加载 JSON，再按字段规则补 Secret JSON 和环境变量。
    # field_overrides 用于调度器等场景在解析完成后做任务级覆盖（如指定签到类型）。
    config_file = Path(config_path)
    if not config_file.exists():
        raise ConfigError(f"配置文件不存在: {config_file.resolve()}")

    # 先取出顶层区块，整套解析逻辑都围绕这些固定区块展开。
    raw_config = _load_json_config(config_file)
    runtime_section = _ensure_mapping_value(
        raw_config.get("runtime", {}), "runtime"
    )
    github_actions_section = _ensure_mapping_value(
        raw_config.get("github_actions", {}), "github_actions"
    )
    account_section = _ensure_mapping_value(
        raw_config.get("account", {}), "account"
    )
    sign_section = _ensure_mapping_value(raw_config.get("sign", {}), "sign")
    notification_section = _ensure_mapping_value(
        raw_config.get("notification", {}), "notification"
    )
    api_section = _ensure_mapping_value(raw_config.get("api", {}), "api")
    schedule_section = _ensure_mapping_value(
        raw_config.get("schedule", {}), "schedule"
    )
    report_section = _ensure_mapping_value(raw_config.get("report", {}), "report")

    # 这两个环境变量名本身也允许通过配置文件改写。
    secret_overrides_env = str(
        github_actions_section.get(
            "secret_overrides_env", DEFAULT_SECRET_OVERRIDES_ENV_NAME
        )
    ).strip()
    manual_force_push_env = str(
        github_actions_section.get(
            "manual_force_push_env", DEFAULT_FORCE_PUSH_ENV_NAME
        )
    ).strip()
    secret_overrides = _load_secret_overrides(
        secret_overrides_env, is_github_actions
    )

    # source_map 负责记录每个字段最终命中的来源，供 Summary 直接复用。
    source_map: dict[str, str] = {}
    _mark_plain_section_sources(
        runtime_section,
        [
            "timezone",
            "time_format",
            "console_raw_response_enabled",
            "txt_raw_response_enabled",
            "response_console_truncate",
            "default_address_name",
            "request_timeout_seconds",
            "retry_attempts",
            "retry_interval_seconds",
            "rate_limit_attempts",
            "rate_limit_max_interval_seconds",
            "sign_submit_delay_seconds",
        ],
        "runtime",
        source_map,
    )
    _mark_plain_section_sources(
        notification_section, ["force_push"], "notification", source_map
    )
    _mark_plain_section_sources(
        github_actions_section,
        ["secret_overrides_env", "manual_force_push_env"],
        "github_actions",
        source_map,
    )

    # runtime 区块字段不支持动态补值，缺失时只按默认值回退。
    timezone_name = _read_text_setting(
        runtime_section, "timezone", DEFAULT_TIMEZONE_NAME
    )
    time_format = _read_text_setting(
        runtime_section, "time_format", DEFAULT_TIME_FORMAT
    )
    default_address_name = _read_text_setting(
        runtime_section, "default_address_name", DEFAULT_ADDRESS_NAME
    )
    # 代理留空表示直连；也支持用环境变量 XIXUNYUN_PROXY 在服务器上临时指定。
    proxy = _read_text_setting(runtime_section, "proxy", "")
    if not proxy:
        proxy = os.getenv("XIXUNYUN_PROXY", "").strip()

    # runtime 对象承载的是主流程运行期直接消费的基础参数。
    # 这里会把 JSON 中的值统一转成主流程预期的数据类型。
    runtime = RuntimeOptions(
        timezone_name=timezone_name,
        time_format=time_format,
        console_raw_response_enabled=_read_bool_setting(
            runtime_section,
            "console_raw_response_enabled",
            default=False,
        ),
        txt_raw_response_enabled=_read_bool_setting(
            runtime_section,
            "txt_raw_response_enabled",
            default=False,
        ),
        response_console_truncate=_read_int_setting(
            runtime_section,
            "response_console_truncate",
            default=DEFAULT_RESPONSE_CONSOLE_TRUNCATE,
            minimum=1,
        ),
        default_address_name=default_address_name,
        proxy=proxy,
        request_timeout_seconds=_read_int_setting(
            runtime_section,
            "request_timeout_seconds",
            default=DEFAULT_REQUEST_TIMEOUT_SECONDS,
            minimum=1,
        ),
        retry_attempts=_read_int_setting(
            runtime_section,
            "retry_attempts",
            default=DEFAULT_RETRY_ATTEMPTS,
            minimum=1,
        ),
        retry_interval_seconds=_read_int_setting(
            runtime_section,
            "retry_interval_seconds",
            default=DEFAULT_RETRY_INTERVAL_SECONDS,
            minimum=0,
        ),
        # 限流场景的独立预算：429/503 时按 Retry-After 或指数退避延长等待。
        rate_limit_attempts=_read_int_setting(
            runtime_section,
            "rate_limit_attempts",
            default=DEFAULT_RATE_LIMIT_ATTEMPTS,
            minimum=0,
        ),
        rate_limit_max_interval_seconds=_read_int_setting(
            runtime_section,
            "rate_limit_max_interval_seconds",
            default=DEFAULT_RATE_LIMIT_MAX_INTERVAL_SECONDS,
            minimum=1,
        ),
        sign_submit_delay_seconds=_read_int_setting(
            runtime_section,
            "sign_submit_delay_seconds",
            default=DEFAULT_SIGN_SUBMIT_DELAY_SECONDS,
            minimum=0,
        ),
        # 原始响应落盘目录的保留上限：默认 50 个文件 / 7 天，避免长期运行堆积。
        raw_response_max_files=_read_int_setting(
            runtime_section,
            "raw_response_max_files",
            default=DEFAULT_RAW_RESPONSE_MAX_FILES,
            minimum=1,
        ),
        raw_response_max_age_days=_read_int_setting(
            runtime_section,
            "raw_response_max_age_days",
            default=DEFAULT_RAW_RESPONSE_MAX_AGE_DAYS,
            minimum=1,
        ),
    )

    # account 区块按字段级规则解析，支持 JSON、整包 Secret JSON 和字段级环境变量补值。
    # 这里返回的每个字段都已经是最终生效的字符串值，业务层不再关心来源细节。
    # 经纬度随机偏移开关单独解析：留空默认关闭，填写必须是 true/false。
    coordinate_jitter_text = _resolve_value(
        account_section,
        secret_overrides,
        ["account", "coordinate_jitter"],
        is_github_actions,
        source_map,
    )
    coordinate_jitter = False
    if coordinate_jitter_text:
        parsed_jitter = _parse_bool_value(coordinate_jitter_text)
        if parsed_jitter is None:
            raise ConfigError("account.coordinate_jitter 必须是 true 或 false")
        coordinate_jitter = parsed_jitter
    else:
        source_map["account.coordinate_jitter"] = "default"

    account = AccountConfig(
        school_name=_resolve_value(
            account_section,
            secret_overrides,
            ["account", "school_name"],
            is_github_actions,
            source_map,
        ),
        school_id=_resolve_value(
            account_section,
            secret_overrides,
            ["account", "school_id"],
            is_github_actions,
            source_map,
        ),
        account=_resolve_value(
            account_section,
            secret_overrides,
            ["account", "account"],
            is_github_actions,
            source_map,
        ),
        password=_resolve_value(
            account_section,
            secret_overrides,
            ["account", "password"],
            is_github_actions,
            source_map,
        ),
        address=_resolve_value(
            account_section,
            secret_overrides,
            ["account", "address"],
            is_github_actions,
            source_map,
        ),
        address_name=_resolve_value(
            account_section,
            secret_overrides,
            ["account", "address_name"],
            is_github_actions,
            source_map,
        ),
        longitude=_resolve_value(
            account_section,
            secret_overrides,
            ["account", "longitude"],
            is_github_actions,
            source_map,
        ),
        latitude=_resolve_value(
            account_section,
            secret_overrides,
            ["account", "latitude"],
            is_github_actions,
            source_map,
        ),
        coordinate_jitter=coordinate_jitter,
    )
    sign_target_type = _resolve_value(
        sign_section,
        secret_overrides,
        ["sign", "target_type"],
        is_github_actions,
        source_map,
    )
    if not sign_target_type:
        sign_target_type = DEFAULT_TARGET_SIGN_TYPE
        source_map["sign.target_type"] = "default"
    # remark 允许用户绕过 mark_list 匹配，直接指定签到请求里的 remark 值。
    sign_remark = _resolve_value(
        sign_section,
        secret_overrides,
        ["sign", "remark"],
        is_github_actions,
        source_map,
    )
    # slot 表示时段守卫（morning / evening），留空表示不启用。
    sign_slot = _resolve_value(
        sign_section,
        secret_overrides,
        ["sign", "slot"],
        is_github_actions,
        source_map,
    )
    # daily_limit 表示每天签到次数上限，留空默认 2，0 表示不限制。
    daily_limit_text = _resolve_value(
        sign_section,
        secret_overrides,
        ["sign", "daily_limit"],
        is_github_actions,
        source_map,
    )
    daily_limit = DEFAULT_SIGN_DAILY_LIMIT
    if daily_limit_text:
        try:
            daily_limit = int(daily_limit_text)
        except ValueError as exc:
            raise ConfigError("sign.daily_limit 必须是整数（0 表示不限制）") from exc
        if daily_limit < 0:
            raise ConfigError("sign.daily_limit 不能为负数（0 表示不限制）")
    else:
        source_map["sign.daily_limit"] = "default"
    sign = SignConfig(
        target_type=sign_target_type,
        remark=sign_remark,
        slot=sign_slot,
        daily_limit=daily_limit,
    )

    # api 区块保存模拟真实客户端调用接口时使用的参数。
    # 这些字段默认值全部来自 HAR 中真实客户端的抓包结果。
    # 每一项都支持 JSON、整包 Secret JSON 与字段级环境变量三级补值。
    api = ApiConfig(
        app_version=_resolve_value_with_default(
            api_section,
            secret_overrides,
            ["api", "app_version"],
            is_github_actions,
            source_map,
            DEFAULT_APP_VERSION,
        ),
        platform=_resolve_value_with_default(
            api_section,
            secret_overrides,
            ["api", "platform"],
            is_github_actions,
            source_map,
            DEFAULT_API_PLATFORM,
        ),
        from_source=_resolve_value_with_default(
            api_section,
            secret_overrides,
            ["api", "from_source"],
            is_github_actions,
            source_map,
            DEFAULT_FROM_SOURCE,
        ),
        system_version=_resolve_value_with_default(
            api_section,
            secret_overrides,
            ["api", "system_version"],
            is_github_actions,
            source_map,
            DEFAULT_SYSTEM_VERSION,
        ),
        device_model=_resolve_value_with_default(
            api_section,
            secret_overrides,
            ["api", "device_model"],
            is_github_actions,
            source_map,
            DEFAULT_DEVICE_MODEL,
        ),
        uuid=_resolve_value(
            api_section,
            secret_overrides,
            ["api", "uuid"],
            is_github_actions,
            source_map,
        ),
        registration_id=_resolve_value(
            api_section,
            secret_overrides,
            ["api", "registration_id"],
            is_github_actions,
            source_map,
        ),
        user_agent=_resolve_value(
            api_section,
            secret_overrides,
            ["api", "user_agent"],
            is_github_actions,
            source_map,
        ),
        tls_impersonate=_resolve_value_with_default(
            api_section,
            secret_overrides,
            ["api", "tls_impersonate"],
            is_github_actions,
            source_map,
            DEFAULT_TLS_IMPERSONATE,
        ),
    )

    # schedule 区块保存每日任务时间表，全部为普通 JSON 结构，不参与 Secret/环境变量补值。
    schedule = _parse_schedule_config(schedule_section)
    # report 区块保存 AI 实习报告默认参数，使用 OpenAI 兼容接口。
    report = ReportConfig(
        base_url=_resolve_value_with_default(
            report_section,
            secret_overrides,
            ["report", "base_url"],
            is_github_actions,
            source_map,
            DEFAULT_REPORT_BASE_URL,
        ),
        api_key=_resolve_value(
            report_section,
            secret_overrides,
            ["report", "api_key"],
            is_github_actions,
            source_map,
        ),
        model=_resolve_value_with_default(
            report_section,
            secret_overrides,
            ["report", "model"],
            is_github_actions,
            source_map,
            DEFAULT_REPORT_MODEL,
        ),
        role=_resolve_value_with_default(
            report_section,
            secret_overrides,
            ["report", "role"],
            is_github_actions,
            source_map,
            DEFAULT_REPORT_ROLE,
        ),
        identity=_resolve_value(
            report_section,
            secret_overrides,
            ["report", "identity"],
            is_github_actions,
            source_map,
        ),
        theme=_resolve_value_with_default(
            report_section,
            secret_overrides,
            ["report", "theme"],
            is_github_actions,
            source_map,
            DEFAULT_REPORT_THEME,
        ),
        theme_day=_resolve_value(
            report_section,
            secret_overrides,
            ["report", "theme_day"],
            is_github_actions,
            source_map,
        ),
        theme_week=_resolve_value(
            report_section,
            secret_overrides,
            ["report", "theme_week"],
            is_github_actions,
            source_map,
        ),
        theme_month=_resolve_value(
            report_section,
            secret_overrides,
            ["report", "theme_month"],
            is_github_actions,
            source_map,
        ),
        # 周末策略：plain 布尔/文本，不做 Secret 覆盖。
        skip_weekend=_read_bool_setting(
            report_section, "skip_weekend", default=False
        ),
        weekend_report=_read_bool_setting(
            report_section, "weekend_report", default=False
        ),
        weekend_theme=_read_text_setting(
            report_section, "weekend_theme", DEFAULT_WEEKEND_THEME
        ),
        internship_start=_read_text_setting(
            report_section, "internship_start", DEFAULT_INTERNSHIP_START
        ),
    )

    # 通知请求模板允许保留动态结构，因此会单独走模板合并逻辑。
    # 模板中的动态值来源和层级对象会在这里完成规整，发送阶段只读取最终模板。
    notification_request_template = _merge_request_template(
        _ensure_mapping_value(
            notification_section.get("request", {}), "notification.request"
        ),
        _ensure_mapping_value(
            _ensure_mapping_value(
                secret_overrides.get("notification", {}), "notification"
            ).get("request", {}),
            "notification.request",
        ),
        is_github_actions,
        source_map,
    )
    # enabled 和 force_push 分别承担是否发送通知以及重复签到是否继续发送的职责。
    notification_enabled = _resolve_notification_enabled(
        notification_section, secret_overrides, is_github_actions, source_map
    )
    notification = NotificationConfig(
        enabled=notification_enabled,
        force_push=_read_bool_setting(
            notification_section, "force_push", default=False
        ),
        request_template=notification_request_template,
        message_layouts=deepcopy(
            _ensure_mapping_value(
                notification_section.get("message_layouts", {}),
                "notification.message_layouts",
            )
        ),
        summary_layouts=deepcopy(
            _ensure_mapping_value(
                notification_section.get("summary_layouts", {}),
                "notification.summary_layouts",
            )
        ),
    )

    # 任务级覆盖发生在全部字段解析之后、运行前校验之前。
    # 调度器通过这里指定本次执行的签到类型，不影响配置文件内容。
    if field_overrides:
        _apply_field_overrides(sign, source_map, field_overrides)

    # 所有字段解析完成后再统一做运行前校验，避免主流程进入半配置状态。
    _validate_config(account, sign, runtime, notification, api)

    # 这里返回的配置对象就是主流程唯一使用的配置入口。
    # 原始 JSON、Secret JSON 和环境变量差异都已经折叠成统一结构。
    return ResolvedConfig(
        config_path=str(config_file.resolve()),
        runtime=runtime,
        github_secret_overrides_env=secret_overrides_env,
        github_force_push_env=manual_force_push_env,
        api=api,
        account=account,
        sign=sign,
        schedule=schedule,
        report=report,
        notification=notification,
        source_map=source_map,
    )


def resolve_force_push_bootstrap(
    config_path: str, is_github_actions: bool
) -> bool:
    # 主流程在配置对象完全建立前，会先通过这里拿到一份尽量准确的强制推送状态。
    raw_config = _load_json_config_or_empty(config_path)
    github_actions_section = _ensure_mapping_value(
        raw_config.get("github_actions", {}), "github_actions"
    )
    notification_section = _ensure_mapping_value(
        raw_config.get("notification", {}), "notification"
    )
    force_push_env_name = (
        str(
            github_actions_section.get(
                "manual_force_push_env", DEFAULT_FORCE_PUSH_ENV_NAME
            )
        ).strip()
    )
    if not force_push_env_name:
        force_push_env_name = DEFAULT_FORCE_PUSH_ENV_NAME

    # 引导阶段同样支持环境变量优先，本地运行与 GitHub Actions 行为保持一致。
    raw_env_value = os.getenv(force_push_env_name, "").strip()
    if raw_env_value:
        # 引导阶段只需要尽快拿到一份可用布尔值。
        # 这里遇到非法文本时会继续回退到 JSON，正式加载阶段再做严格报错。
        parsed_env_value = _parse_bool_value(raw_env_value)
        if parsed_env_value is not None:
            return parsed_env_value

    parsed_json_value = _parse_bool_value(
        notification_section.get("force_push")
    )
    if parsed_json_value is not None:
        return parsed_json_value
    return False


def resolve_force_push(
    config: ResolvedConfig, is_github_actions: bool
) -> bool:
    # 这个兼容入口只返回布尔结果，底层仍然复用同时返回来源信息的实现。
    enabled, _ = resolve_force_push_with_source(config, is_github_actions)
    return enabled


def resolve_force_push_with_source(
    config: ResolvedConfig, is_github_actions: bool
) -> tuple[bool, str]:
    # 强制推送开关优先读取环境变量（Actions 手动输入 / 本地调试开关），其次回退到配置文件里的 force_push。
    # 工作流输入进入进程后统一按文本解析，避免大小写差异影响判断结果。
    raw_value = os.getenv(config.github_force_push_env, "").strip()
    if raw_value:
        parsed_value = _parse_bool_value(raw_value)
        if parsed_value is None:
            raise ConfigError(
                f"环境变量 {config.github_force_push_env} 必须是 true 或 false"
            )
        source_label = (
            f"workflow_input:{config.github_force_push_env}"
            if is_github_actions
            else f"env:{config.github_force_push_env}"
        )
        return parsed_value, source_label
    # 未提供环境变量时，统一沿用配置对象里的 force_push 结果。
    return config.notification.force_push, config.source_map.get(
        "notification.force_push", "json"
    )


def _resolve_notification_enabled(
    notification_section: dict[str, Any],
    secret_overrides: dict[str, Any],
    is_github_actions: bool,
    source_map: dict[str, str],
) -> bool:
    # 消息推送开关优先读取 Repository Secret（仅 Actions），再读取固定环境变量，最后回退到 JSON。
    source_key = "notification.enabled"
    if is_github_actions:
        # 整包 Secret JSON 允许在不改动仓库配置文件的情况下直接覆盖通知开关。
        override_value = _deep_get(
            secret_overrides, ["notification", "enabled"]
        )
        if not _is_blank(override_value):
            parsed_override_value = _parse_bool_value(override_value)
            if parsed_override_value is None:
                raise ConfigError(
                    "notification.enabled 在整包 Secret JSON 中必须是 true 或 false"
                )
            source_map[source_key] = "secret_json:notification"
            return parsed_override_value

    # 这个环境变量是通知开关的固定兜底入口，本地运行和 GitHub Actions 都支持。
    raw_env_value = os.getenv(NOTIFICATION_ENABLED_ENV_NAME, "").strip()
    if raw_env_value:
        parsed_env_value = _parse_bool_value(raw_env_value)
        if parsed_env_value is None:
            raise ConfigError(
                f"环境变量 {NOTIFICATION_ENABLED_ENV_NAME} 必须是 true 或 false"
            )
        source_map[source_key] = f"env:{NOTIFICATION_ENABLED_ENV_NAME}"
        return parsed_env_value

    if "enabled" in notification_section:
        # JSON 中字段存在时，会按布尔值规则严格解析。
        parsed_json_value = _parse_bool_value(
            notification_section.get("enabled")
        )
        if parsed_json_value is None:
            raise ConfigError("notification.enabled 必须是 true 或 false")
        source_map[source_key] = "json"
        return parsed_json_value

    # 三层来源都没有给出有效值时，通知开关默认关闭。
    source_map[source_key] = "default"
    return False


def _load_secret_overrides(
    secret_overrides_env: str, is_github_actions: bool
) -> dict[str, Any]:
    # 整包 Secret JSON 只在 GitHub Actions 中生效，用来提供任意层级的敏感字段。
    if not is_github_actions:
        return {}
    if not secret_overrides_env:
        return {}
    # 环境变量未提供时直接返回空对象，表示当前运行没有整包覆盖层。
    raw_value = os.getenv(secret_overrides_env, "").strip()
    if not raw_value:
        return {}
    try:
        # Secret JSON 的读取结果会沿用配置文件的注释清洗规则，保证两类来源结构一致。
        parsed = json.loads(raw_value)
        if not isinstance(parsed, dict):
            raise ConfigError(
                f"环境变量 {secret_overrides_env} 的顶层必须是对象"
            )
        return _strip_comment_entries(parsed)
    except json.JSONDecodeError as exc:
        raise ConfigError(
            f"环境变量 {secret_overrides_env} 不是合法 JSON: {exc}"
        ) from exc


def _read_text_setting(
    section: dict[str, Any], field_name: str, default: str
) -> str:
    # 纯文本配置为空时会回退到默认值，非空时直接使用去空白后的结果。
    if field_name not in section:
        return default
    text = str(section.get(field_name, "")).strip()
    return text or default


def _read_bool_setting(
    section: dict[str, Any], field_name: str, default: bool
) -> bool:
    # 布尔开关既支持标准布尔值，也支持 true 和 false 这类常见文本写法。
    if field_name not in section:
        return default
    parsed_value = _parse_bool_value(section.get(field_name))
    if parsed_value is None:
        raise ConfigError(f"{field_name} 必须是 true 或 false")
    return parsed_value


def _read_int_setting(
    section: dict[str, Any],
    field_name: str,
    default: int,
    minimum: int,
) -> int:
    # 整数型配置会在这里统一做类型转换和最小值校验。
    if field_name not in section:
        return default
    raw_value = section.get(field_name)
    try:
        parsed_value = int(raw_value)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{field_name} 必须是整数") from exc
    if parsed_value < minimum:
        raise ConfigError(f"{field_name} 不能小于 {minimum}")
    return parsed_value


def _resolve_value(
    section: dict[str, Any],
    secret_overrides: dict[str, Any],
    path_parts: list[str],
    is_github_actions: bool,
    source_map: dict[str, str],
) -> str:
    # 单个字段严格执行先 JSON、再整包 Secret JSON、最后字段级环境变量的读取顺序。
    field_name = path_parts[-1]
    config_spec = deepcopy(section.get(field_name, {}))
    json_value = ""
    env_name = ""

    # 字段既支持完整 spec 对象，也兼容直接写成纯字符串的简化形式。
    if isinstance(config_spec, dict):
        json_value = str(config_spec.get("value", "")).strip()
        env_name = str(config_spec.get("env_name", "")).strip()
    else:
        json_value = str(config_spec).strip()

    source_key = ".".join(path_parts)
    if not _is_blank(json_value):
        # JSON 中只要已经给出非空值，就直接作为最终结果，不再继续向后补值。
        source_map[source_key] = "json"
        return json_value

    override_value = _deep_get(secret_overrides, path_parts)
    if is_github_actions and not _is_blank(override_value):
        # 整包 Secret JSON 只在 JSON 留空时参与补值。
        source_map[source_key] = f"secret_json:{path_parts[0]}"
        return str(override_value).strip()

    if env_name:
        env_value = os.getenv(env_name, "").strip()
        if not _is_blank(env_value):
            # 字段级环境变量是最后一级补值来源，本地运行和 GitHub Actions 统一支持。
            source_map[source_key] = f"env:{env_name}"
            return env_value

    # 三层来源都没有给出有效值时，统一落成空字符串，并在来源表中标成 empty。
    source_map[source_key] = "empty"
    return ""


def _resolve_value_with_default(
    section: dict[str, Any],
    secret_overrides: dict[str, Any],
    path_parts: list[str],
    is_github_actions: bool,
    source_map: dict[str, str],
    default_value: str,
) -> str:
    # 在三级补值基础上追加程序默认值：三级来源都为空时使用 HAR 验证过的默认参数。
    resolved = _resolve_value(
        section, secret_overrides, path_parts, is_github_actions, source_map
    )
    if resolved:
        return resolved
    source_map[".".join(path_parts)] = "default"
    return default_value


def _apply_field_overrides(
    sign: SignConfig, source_map: dict[str, str], overrides: dict[str, str]
) -> None:
    # 当前支持任务级覆盖的字段：签到类型文本（sign.target_type）和目标签到值（sign.remark）。
    for key, raw_value in overrides.items():
        value = str(raw_value or "").strip()
        if key == "sign.target_type" and value:
            sign.target_type = value
            source_map["sign.target_type"] = "schedule"
        elif key == "sign.remark":
            sign.remark = value
            source_map["sign.remark"] = "schedule"


def _parse_schedule_config(section: dict[str, Any]) -> ScheduleConfig:
    # 时间表整体解析：enabled 总开关、catch_up_minutes 补跑窗口、
    # 失败重试间隔与次数、tasks 任务列表。
    enabled = _read_bool_setting(section, "enabled", default=True)
    catch_up_minutes = _read_int_setting(
        section, "catch_up_minutes", default=DEFAULT_CATCH_UP_MINUTES, minimum=0
    )
    failed_retry_interval_minutes = _read_int_setting(
        section,
        "failed_retry_interval_minutes",
        default=DEFAULT_FAILED_RETRY_INTERVAL_MINUTES,
        minimum=1,
    )
    failed_retry_max_attempts = _read_int_setting(
        section,
        "failed_retry_max_attempts",
        default=DEFAULT_FAILED_RETRY_MAX_ATTEMPTS,
        minimum=1,
    )
    raw_tasks = section.get("tasks", [])
    if not isinstance(raw_tasks, list):
        raise ConfigError("schedule.tasks 必须是数组")
    tasks: list[ScheduleTaskConfig] = []
    for index, raw_task in enumerate(raw_tasks):
        tasks.append(_parse_schedule_task(raw_task, index))
    return ScheduleConfig(
        enabled=enabled,
        catch_up_minutes=catch_up_minutes,
        failed_retry_interval_minutes=failed_retry_interval_minutes,
        failed_retry_max_attempts=failed_retry_max_attempts,
        tasks=tasks,
    )


def _normalize_hhmm(value: str, field_prefix: str, field_name: str) -> str:
    # 统一把 HH:MM 文本规范化成两位补零格式，非法时抛出配置错误。
    match = re.match(r"^(\d{1,2}):(\d{2})$", str(value).strip())
    if not match:
        raise ConfigError(f"{field_prefix}.{field_name} 必须形如 07:00")
    hour = int(match.group(1))
    minute = int(match.group(2))
    if hour > 23 or minute > 59:
        raise ConfigError(f"{field_prefix}.{field_name} 不是合法时间")
    return f"{hour:02d}:{minute:02d}"


def _hhmm_to_minutes(value: str) -> int:
    # HH:MM 转成当天分钟数，便于比较与随机取点。
    hour, minute = value.split(":")
    return int(hour) * 60 + int(minute)


def _parse_schedule_task(raw_task: Any, index: int) -> ScheduleTaskConfig:
    # 单个任务解析：时间格式、星期集合、动作类型和报告参数都在这里完成校验与规整。
    field_prefix = f"schedule.tasks[{index}]"
    if not isinstance(raw_task, dict):
        raise ConfigError(f"{field_prefix} 必须是对象")

    name = str(raw_task.get("name", "")).strip() or f"任务{index + 1}"

    # window 表示随机签到时间窗（HH:MM-HH:MM）；提供后 time 可以省略。
    window_start = ""
    window_end = ""
    raw_window = str(raw_task.get("window", "")).strip()
    if raw_window:
        window_match = re.match(
            r"^(\d{1,2}:\d{2})\s*[-~至]\s*(\d{1,2}:\d{2})$", raw_window
        )
        if not window_match:
            raise ConfigError(f"{field_prefix}.window 必须形如 07:00-09:00")
        window_start = _normalize_hhmm(
            window_match.group(1), field_prefix, "window"
        )
        window_end = _normalize_hhmm(window_match.group(2), field_prefix, "window")
        if _hhmm_to_minutes(window_start) >= _hhmm_to_minutes(window_end):
            raise ConfigError(f"{field_prefix}.window 的结束时间必须晚于开始时间")

    time_text = str(raw_task.get("time", "")).strip()
    if not time_text and window_start:
        # 有随机窗口但没填固定时间时，用窗口开始时间作为回退值。
        time_text = window_start
    normalized_time = _normalize_hhmm(time_text, field_prefix, "time")

    raw_weekday = raw_task.get("weekday", [])
    if raw_weekday in (None, ""):
        raw_weekday = []
    if not isinstance(raw_weekday, list):
        raise ConfigError(
            f"{field_prefix}.weekday 必须是数组（1=周一 ... 7=周日，空数组=每天）"
        )
    weekday: list[int] = []
    for item in raw_weekday:
        try:
            day_number = int(item)
        except (TypeError, ValueError) as exc:
            raise ConfigError(
                f"{field_prefix}.weekday 元素必须是 1-7 的整数"
            ) from exc
        if day_number < 1 or day_number > 7:
            raise ConfigError(f"{field_prefix}.weekday 元素必须是 1-7 的整数")
        if day_number not in weekday:
            weekday.append(day_number)

    # month_day 表示每月几号执行：0=不限制，-1=当月最后一天，1-31=几号。
    try:
        month_day = int(raw_task.get("month_day", 0))
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{field_prefix}.month_day 必须是整数") from exc
    if month_day < -1 or month_day > 31:
        raise ConfigError(f"{field_prefix}.month_day 只支持 -1（最后一天）或 0-31")

    action = str(raw_task.get("action", "sign")).strip().lower() or "sign"
    if action not in {"sign", "report"}:
        raise ConfigError(f"{field_prefix}.action 只支持 sign 或 report")

    business_type = (
        str(raw_task.get("business_type", "day")).strip().lower() or "day"
    )
    if business_type not in {"day", "week", "month"}:
        raise ConfigError(
            f"{field_prefix}.business_type 只支持 day / week / month"
        )

    enabled_value = _parse_bool_value(raw_task.get("enabled", True))
    if enabled_value is None:
        raise ConfigError(f"{field_prefix}.enabled 必须是 true 或 false")
    # skip_holidays 默认开启：周末与法定节假日不打卡，调休上班日照常打卡。
    skip_holidays_value = _parse_bool_value(raw_task.get("skip_holidays", True))
    if skip_holidays_value is None:
        raise ConfigError(f"{field_prefix}.skip_holidays 必须是 true 或 false")
    dry_run_value = _parse_bool_value(raw_task.get("dry_run", False))
    if dry_run_value is None:
        raise ConfigError(f"{field_prefix}.dry_run 必须是 true 或 false")
    reference_value = _parse_bool_value(raw_task.get("reference_history", False))
    if reference_value is None:
        raise ConfigError(f"{field_prefix}.reference_history 必须是 true 或 false")

    try:
        month = int(raw_task.get("month", 1))
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{field_prefix}.month 必须是整数") from exc

    return ScheduleTaskConfig(
        name=name,
        enabled=enabled_value,
        time_text=normalized_time,
        window_start=window_start,
        window_end=window_end,
        weekday=weekday,
        skip_holidays=skip_holidays_value,
        month_day=month_day,
        action=action,
        sign_type=str(raw_task.get("sign_type", "")).strip(),
        remark=str(raw_task.get("remark", "")).strip(),
        business_type=business_type,
        role=str(raw_task.get("role", "")).strip(),
        theme=str(raw_task.get("theme", "")).strip(),
        month=month,
        image=str(raw_task.get("image", "")).strip(),
        content_file=str(raw_task.get("content_file", "")).strip(),
        dry_run=dry_run_value,
        reference_history=reference_value,
    )


def _merge_request_template(
    base_request_template: dict[str, Any],
    secret_request_overrides: dict[str, Any],
    is_github_actions: bool,
    source_map: dict[str, str],
) -> dict[str, Any]:
    # 推送模板允许包含任意结构，这里只做通用补值和来源标记，不假设固定字段集合。
    merged = deepcopy(base_request_template)

    if is_github_actions:
        # 只有在 GitHub Actions 中才会用整包 Secret JSON 去填补模板里的空值。
        merged = _deep_fill_blank_values(merged, secret_request_overrides)

    # method 和 body_type 会在模板层统一归一化，发送逻辑直接使用归一化后的结果。
    method_value = str(merged.get("method", "POST")).strip() or "POST"
    body_type_value = str(merged.get("body_type", "form")).strip() or "form"
    merged["method"] = method_value.upper()
    merged["body_type"] = body_type_value.lower()
    # 这三个区块在发送阶段会被当作键值映射直接消费，所以在这里先做对象校验。
    merged["headers"] = _ensure_mapping_value(
        merged.get("headers", {}), "notification.request.headers"
    )
    merged["query_params"] = _ensure_mapping_value(
        merged.get("query_params", {}), "notification.request.query_params"
    )
    merged["body_fields"] = _ensure_mapping_value(
        merged.get("body_fields", {}), "notification.request.body_fields"
    )

    source_map["notification.request.method"] = "json"
    source_map["notification.request.body_type"] = "json"
    # URL 的来源既可能是固定值，也可能来自环境变量或消息变量声明。
    source_map["notification.request.url"] = _resolve_spec_source(
        merged.get("url", {}),
        "notification.request.url",
        is_github_actions,
        source_map,
    )

    # 头、查询参数和请求体字段的来源信息会逐项展开，供 Summary 单独展示。
    _mark_mapping_sources(
        merged.get("headers", {}),
        "notification.request.headers",
        is_github_actions,
        source_map,
    )
    _mark_mapping_sources(
        merged.get("query_params", {}),
        "notification.request.query_params",
        is_github_actions,
        source_map,
    )
    _mark_mapping_sources(
        merged.get("body_fields", {}),
        "notification.request.body_fields",
        is_github_actions,
        source_map,
    )
    return merged


def _mark_mapping_sources(
    mapping: dict[str, Any],
    prefix: str,
    is_github_actions: bool,
    source_map: dict[str, str],
) -> None:
    # 这里不展开 message 变量的实际值，只记录每个模板字段最终的来源类型。
    # 调用方负责保证 mapping 已经是对象结构，这里只逐项登记来源。
    for key, spec in mapping.items():
        source_map[f"{prefix}.{key}"] = _resolve_spec_source(
            spec, f"{prefix}.{key}", is_github_actions, source_map
        )


def _mark_plain_section_sources(
    section: dict[str, Any],
    field_names: list[str],
    prefix: str,
    source_map: dict[str, str],
) -> None:
    # 这类字段不支持额外补值，因此来源只区分为 JSON 或程序默认值。
    for field_name in field_names:
        source_map[f"{prefix}.{field_name}"] = (
            "json" if field_name in section else "default"
        )


def _resolve_spec_source(
    spec: Any,
    source_key: str,
    is_github_actions: bool,
    source_map: dict[str, str],
) -> str:
    # 这个函数只判断推送模板字段的来源类型，不返回字段本身的实际值。
    if isinstance(spec, dict):
        # source 为 message 时表示字段值来自运行期消息变量，而不是配置中的静态值。
        source_type = str(spec.get("source", "")).strip()
        if source_type == "message":
            return "message_variable"

        # 这里的判断顺序和真正取值顺序保持一致，先看 value，再看环境变量。
        json_value = spec.get("value", "")
        env_name = str(spec.get("env_name", "")).strip()
        if not _is_blank(json_value):
            return "json"
        has_env_value = not _is_blank(os.getenv(env_name, ""))
        if is_github_actions and env_name and has_env_value:
            return f"env:{env_name}"
    # 没有显式命中其他来源时，Summary 统一把模板字段视作来自 JSON 配置结构。
    return "json"


def _deep_fill_blank_values(base_value: Any, override_value: Any) -> Any:
    # 这个深度合并函数只会在原值为空时填入覆盖值，保证 JSON 优先级始终高于 Secret。
    if isinstance(base_value, dict) and "value" in base_value:
        # 叶子节点采用 spec 结构时，只允许覆盖其中的 value，不改变其他描述字段。
        if not isinstance(override_value, dict):
            merged_spec = deepcopy(base_value)
            if _is_blank(merged_spec.get("value")) and not _is_blank(
                override_value
            ):
                merged_spec["value"] = override_value
            return merged_spec

    if isinstance(base_value, dict) and isinstance(override_value, dict):
        # 两边都是对象时递归下钻，保证嵌套模板仍然沿用同一套留空补值规则。
        merged: dict[str, Any] = deepcopy(base_value)
        for key, override_child in override_value.items():
            base_child = merged.get(key)
            if key not in merged:
                merged[key] = deepcopy(override_child)
                continue
            merged[key] = _deep_fill_blank_values(base_child, override_child)
        return merged

    # 标量和列表场景只在原值为空时用覆盖值替换，否则保持原值不动。
    if _is_blank(base_value) and not _is_blank(override_value):
        return deepcopy(override_value)
    return deepcopy(base_value)


def _deep_get(data: dict[str, Any], path_parts: list[str]) -> Any:
    # 按路径安全读取嵌套字典中的值，任何一级不存在都返回空字符串。
    current: Any = data
    for part in path_parts:
        if not isinstance(current, dict) or part not in current:
            return ""
        current = current[part]
    return current


def _is_blank(value: Any) -> bool:
    # None、空白字符串以及空集合都视为未填写。
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (list, tuple, set, dict)):
        return len(value) == 0
    return False


def _parse_bool_value(value: Any) -> bool | None:
    # 布尔型配置统一在这里解析，非法值返回 None 供上层继续回退。
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in {0, 1}:
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"true", "1", "yes", "on"}:
            return True
        if normalized in {"false", "0", "no", "off"}:
            return False
    return None


def _load_json_config(config_file: Path) -> dict[str, Any]:
    # 配置文件统一按 UTF-8 读取，并在进入字段解析前剔除说明性注释键。
    try:
        parsed = json.loads(config_file.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"配置文件不是合法 JSON: {exc}") from exc
    # 顶层必须是对象结构，后续所有固定区块都是从这个对象里按键取值。
    if not isinstance(parsed, dict):
        raise ConfigError("配置文件顶层必须是对象")
    return _strip_comment_entries(parsed)


def _load_json_config_or_empty(config_path: str) -> dict[str, Any]:
    # 预读取配置时只要拿不到合法 JSON，就直接回退到空对象，不阻断主流程后续统一报错。
    config_file = Path(config_path)
    if not config_file.exists():
        return {}
    try:
        return _load_json_config(config_file)
    except ConfigError:
        return {}


def _strip_comment_entries(value: Any) -> Any:
    # 说明性注释键只服务于人工阅读，不允许参与程序实际配置解析和映射。
    if isinstance(value, dict):
        # 字典节点会逐项递归清洗，非注释键保持原始层级结构不变。
        cleaned: dict[str, Any] = {}
        for key, child in value.items():
            if _is_comment_key(key):
                continue
            cleaned[key] = _strip_comment_entries(child)
        return cleaned
    if isinstance(value, list):
        # 列表节点不会删元素，只会继续清洗列表里的嵌套对象。
        return [_strip_comment_entries(item) for item in value]
    return value


def _is_comment_key(key: Any) -> bool:
    # 当前配置文件中以 _comment 开头的键都被视为说明文本。
    return isinstance(key, str) and key.startswith("_comment")


def _ensure_mapping_value(value: Any, field_name: str) -> dict[str, Any]:
    # 需要对象结构的配置区块都会先经过这里校验，避免错误类型流入业务链路。
    if value is None:
        # 缺失区块按空对象处理，调用方可以继续套用默认值逻辑。
        return {}
    if not isinstance(value, dict):
        raise ConfigError(f"{field_name} 必须是对象")
    return value


def _validate_config(
    account: AccountConfig,
    sign: SignConfig,
    runtime: RuntimeOptions,
    notification: NotificationConfig,
    api: ApiConfig,
) -> None:
    # 这里负责最基础的运行前校验，确保主流程拿到的配置至少满足执行前提。
    # 校验目标只覆盖会直接影响主流程执行成败的关键字段，不在这里扩展到展示层偏好项。
    if not account.school_name and not account.school_id:
        raise ConfigError("学校名称和学校 ID 至少需要填写一项")
    if account.school_id and not account.school_id.isdigit():
        raise ConfigError("学校 ID 必须是纯数字字符串")
    if not account.account:
        raise ConfigError("账号不能为空")
    if not account.password:
        raise ConfigError("密码不能为空")
    if not sign.target_type.strip():
        raise ConfigError("目标签到类型不能为空")

    # 这几个接口层字段会直接拼进请求，缺失时立即报错，避免产生脏请求。
    for field_name, value in {
        "api.app_version": api.app_version,
        "api.platform": api.platform,
        "api.from_source": api.from_source,
        "api.system_version": api.system_version,
        "api.device_model": api.device_model,
    }.items():
        if not str(value).strip():
            raise ConfigError(f"{field_name} 不能为空")

    for field_name, value in {
        "longitude": account.longitude,
        "latitude": account.latitude,
    }.items():
        if value:
            try:
                # 经纬度只要填写，就必须能转成浮点数。
                float(value)
            except ValueError as exc:
                raise ConfigError(
                    f"{field_name} 必须是度数加小数点格式"
                ) from exc

    if runtime.request_timeout_seconds < 1:
        raise ConfigError("request_timeout_seconds 不能小于 1")
    if runtime.response_console_truncate < 1:
        raise ConfigError("response_console_truncate 不能小于 1")
    if runtime.retry_attempts < 1:
        raise ConfigError("retry_attempts 不能小于 1")
    if runtime.retry_interval_seconds < 0:
        raise ConfigError("retry_interval_seconds 不能小于 0")
    if runtime.rate_limit_attempts < 0:
        raise ConfigError("rate_limit_attempts 不能小于 0")
    if runtime.rate_limit_max_interval_seconds < 1:
        raise ConfigError("rate_limit_max_interval_seconds 不能小于 1")
    if runtime.sign_submit_delay_seconds < 0:
        raise ConfigError("sign_submit_delay_seconds 不能小于 0")

    # 这三个字段会直接传给通知发送模块作为映射对象使用。
    # 如果这里不是对象，后续请求组装阶段就无法按键展开字段。
    for field_name in ["headers", "query_params", "body_fields"]:
        if not isinstance(
            notification.request_template.get(field_name, {}), dict
        ):
            raise ConfigError(f"notification.request.{field_name} 必须是对象")
