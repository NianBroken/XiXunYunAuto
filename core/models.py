# 这个模块集中定义主流程、推送模块和 Summary 模块共享的数据结构。
# 所有运行态数据都会通过这些数据类在模块之间传递，避免字段定义分散在多个文件中。
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(slots=True)
class ResolvedValue:
    # 这个结构用于描述单个配置项的解析结果。
    # value 保存最终生效的值。
    value: Any
    # source 记录当前值来自 JSON、环境变量还是其他来源。
    source: str


@dataclass(slots=True)
class RuntimeOptions:
    # 这个对象保存程序运行期直接使用的基础参数。
    # timezone_name 控制日志、消息和 Summary 使用的时区。
    timezone_name: str
    # time_format 控制运行期所有日期时间文本的输出格式。
    time_format: str
    # console_raw_response_enabled 决定是否在控制台预览原始响应。
    console_raw_response_enabled: bool
    # txt_raw_response_enabled 决定是否把原始响应写入 TXT 文件。
    txt_raw_response_enabled: bool
    # response_console_truncate 表示控制台原始响应预览的最大长度。
    response_console_truncate: int
    # default_address_name 用于地址名称缺失时的默认值。
    default_address_name: str
    # request_timeout_seconds 表示单次 HTTP 请求超时时间。
    request_timeout_seconds: int
    # retry_attempts 表示阶段动作允许尝试的总次数。
    retry_attempts: int
    # retry_interval_seconds 表示两次重试之间的等待秒数。
    retry_interval_seconds: int
    # sign_submit_delay_seconds 表示发起签到前的额外等待秒数。
    sign_submit_delay_seconds: int
    # raw_response_max_files 表示 output/raw_responses 目录最多保留的 TXT 数量。
    raw_response_max_files: int = 50
    # raw_response_max_age_days 表示原始响应 TXT 的最长保留天数。
    raw_response_max_age_days: int = 7
    # proxy 表示接口请求使用的代理（留空=直连）；境外出口 IP 会被服务端地域限制拦截。
    # 支持 http://host:port、socks5://host:port、socks5h://host:port。
    proxy: str = ""
    # rate_limit_attempts 表示遇到 HTTP 429/503 限流时额外允许的尝试次数。
    # 限流按出口 IP 计时，固定短间隔重试无效，因此这部分预算单独计算。
    rate_limit_attempts: int = 4
    # rate_limit_max_interval_seconds 表示限流退避时单次等待的上限秒数。
    rate_limit_max_interval_seconds: int = 300


@dataclass(slots=True)
class AccountConfig:
    # 这个对象保存签到所需的账号和位置信息。
    # school_name 用于在缺少学校 ID 时查询学校列表。
    school_name: str
    # school_id 允许直接跳过学校查询接口。
    school_id: str
    # account 表示登录习讯云接口使用的账号。
    account: str
    # password 表示和账号配套使用的登录密码。
    password: str
    # address 表示签到提交时使用的详细地址。
    address: str
    # address_name 表示签到提交时使用的地点名称。
    address_name: str
    # longitude 表示签到提交时使用的经度明文。
    longitude: str
    # latitude 表示签到提交时使用的纬度明文。
    latitude: str
    # coordinate_jitter 表示是否在发起签到前对经纬度做随机微小偏移（约 ±3 米）。
    coordinate_jitter: bool


@dataclass(slots=True)
class SignConfig:
    # 这个对象保存签到类型匹配规则。
    # target_type 表示要在签到查询接口 mark_list.value 中匹配的签到类型文本。
    target_type: str
    # remark 表示手动指定的签到类型值。填写后直接跳过 mark_list 匹配过程。
    remark: str
    # slot 表示签到时段守卫：morning=每天第一次签到（上班），evening=每天第二次签到（下班），
    # 留空表示不启用守卫。启用后：同一时段今天已签到、或当前时间不在窗口内时会跳过签到。
    slot: str
    # daily_limit 表示每天签到次数上限（服务端超过会返回 64032「今日签到次数已满」），
    # 0 表示不做上限判断。默认 2。
    daily_limit: int


@dataclass(slots=True)
class ApiConfig:
    # 这个对象保存接口调用时用于模拟真实客户端的参数。
    # 这些默认值都来自 ProxyPin10-7_21_04_55.har 中真实客户端的请求特征。
    # app_version 同时出现在查询参数、表单字段和 User-Agent 中。
    app_version: str
    # platform 对应查询参数和表单中的 platform 字段。
    platform: str
    # from_source 对应 from 字段，固定为 app。
    from_source: str
    # system_version 对应表单 system 字段，同时参与 User-Agent 拼接。
    system_version: str
    # device_model 对应表单 model 字段。
    device_model: str
    # uuid 对应表单 uuid 字段：配置留空时由程序生成一次并持久化，长期固定。
    uuid: str
    # registration_id 对应表单 registration_id 字段：配置留空时由程序生成一次并持久化，长期固定。
    registration_id: str
    # user_agent 允许完整覆盖 User-Agent，留空时按版本号自动拼接。
    user_agent: str
    # tls_impersonate 表示 curl_cffi 使用的 TLS 指纹模板。
    tls_impersonate: str


@dataclass(slots=True)
class ScheduleTaskConfig:
    # 这个对象描述时间表里的单个任务。
    # name 表示任务名称，同时用作去重状态键。
    name: str
    # enabled 表示任务是否启用。
    enabled: bool
    # time_text 表示执行时间，格式 HH:MM。
    time_text: str
    # window_start / window_end 表示随机签到时间窗（HH:MM）。两者都有时，
    # 当天会在窗口内随机挑一个时间执行一次（每天只随机一次并固定），time_text 仅作回退。
    window_start: str
    window_end: str
    # weekday 表示允许执行的星期集合（1=周一 ... 7=周日），空列表表示每天。
    weekday: list[int]
    # skip_holidays 表示周末与法定节假日不执行（默认开启）：
    # 按国务院放假安排跳过周末/法定假日，但调休上班日照常执行。
    skip_holidays: bool
    # month_day 表示每月执行日：0=不限制，-1=当月最后一天，1-31=几号（超出当月天数时按最后一天执行）。
    month_day: int
    # action 表示任务动作：sign 发起签到，report 提交实习报告。
    action: str
    # sign_type 表示签到类型文本（action=sign 时使用，如 上班/下班）。
    sign_type: str
    # remark 表示直接指定的签到类型值（action=sign 时使用），留空时按 sign_type 动态匹配。
    remark: str
    # business_type 表示报告类型：day 日报 / week 周报 / month 月报。
    business_type: str
    # role 表示报告中的实习岗位角色。
    role: str
    # theme 表示生成报告的 AI 主题（例如物流管理系统后端开发）。
    theme: str
    # month 表示“第几个月”的描述值。
    month: int
    # image 表示报告附带的图片路径（可留空）。
    image: str
    # content_file 表示直接读取报告内容的文件路径（可留空，留空时由 AI 生成）。
    content_file: str
    # dry_run 表示只生成不提交。
    dry_run: bool
    # reference_history 表示生成时是否参考历史报告：
    # 日报参考前几日日报；周报参考本周内日报；月报参考本月内日报+周报。默认关闭。
    reference_history: bool


@dataclass(slots=True)
class ScheduleConfig:
    # 这个对象保存每日任务时间表的整体配置。
    # enabled 表示时间表总开关。
    enabled: bool
    # catch_up_minutes 表示错过计划时间后的补跑窗口（分钟）。
    catch_up_minutes: int
    # failed_retry_interval_minutes 表示任务执行失败后，下一次自动重试的最小间隔（分钟）。
    failed_retry_interval_minutes: int = 10
    # failed_retry_max_attempts 表示任务每天允许的自动重试次数上限。
    failed_retry_max_attempts: int = 8
    # tasks 保存全部任务定义。
    tasks: list[ScheduleTaskConfig] = field(default_factory=list)


@dataclass(slots=True)
class ReportConfig:
    # 这个对象保存 AI 实习报告的默认参数，时间表任务会在此基础上做覆盖。
    # base_url 表示 OpenAI 兼容接口地址，例如 https://api.openai.com/v1。
    base_url: str
    # api_key 表示接口密钥（Bearer Token）。
    api_key: str
    # model 表示调用的大模型名称，例如 gpt-4o-mini / deepseek-chat。
    model: str
    # role 表示默认实习岗位角色。
    role: str
    # identity 表示「自我身份提示词」：由岗位角色自动生成、用户可修改，
    # 生成报告时会注入提示词，强化模型对身份与主题的认知。
    identity: str
    # theme 表示报告总主题（所有类型共用的兜底主题）。
    theme: str
    # theme_day / theme_week / theme_month 表示日报/周报/月报各自单独设置的默认主题。
    theme_day: str
    theme_week: str
    theme_month: str
    # skip_weekend 表示「周末不上班」：开启后周末不计入应写日报的日期。
    skip_weekend: bool = False
    # weekend_report 表示「周末生成日报」：仅在 skip_weekend 开启时生效。
    weekend_report: bool = False
    # weekend_theme 表示周末日报使用的主题。
    weekend_theme: str = "在家反思和学习，提升自己"
    # internship_start 表示实习开始时间（YYYY-MM-DD 或 MM-DD），早于该日期的报告不再统计。
    internship_start: str = "2026-09-01"


@dataclass(slots=True)
class NotificationConfig:
    # 这个对象保存消息推送相关配置。
    # enabled 表示是否启用消息推送。
    enabled: bool
    # force_push 表示重复签到结果是否仍然发送通知。
    force_push: bool
    # request_template 保存动态请求模板的完整结构。
    request_template: dict[str, Any]
    # message_layouts 保存不同状态下的消息段落编排配置。
    message_layouts: dict[str, list[str]]
    # summary_layouts 保存 GitHub Actions Summary 的区块顺序配置。
    summary_layouts: dict[str, list[str]]


@dataclass(slots=True)
class ResolvedConfig:
    # 这是主流程实际依赖的完整配置对象。
    # config_path 记录当前生效配置文件的绝对路径。
    config_path: str
    # runtime 保存运行参数。
    runtime: RuntimeOptions
    # github_secret_overrides_env 保存整包 Secret JSON 的环境变量名。
    github_secret_overrides_env: str
    # github_force_push_env 保存强制推送输入映射的环境变量名。
    github_force_push_env: str
    # api 保存模拟真实客户端调用接口时使用的参数。
    api: ApiConfig
    # account 保存账号和位置信息。
    account: AccountConfig
    # sign 保存签到类型匹配规则。
    sign: SignConfig
    # schedule 保存每日任务时间表配置。
    schedule: ScheduleConfig
    # report 保存 AI 实习报告的默认参数。
    report: ReportConfig
    # notification 保存消息推送配置。
    notification: NotificationConfig
    # source_map 记录每个配置字段最终来自哪里。
    source_map: dict[str, str]


@dataclass(slots=True)
class RunEnvironment:
    # 这个对象保存当前运行环境的上下文信息。
    # is_github_actions 表示当前是否运行在 GitHub Actions 中。
    is_github_actions: bool
    # source_label 用于向日志、消息和 Summary 描述运行来源。
    source_label: str
    # started_at 记录程序启动时的 UTC 时间。
    started_at: datetime
    # event_name 表示触发工作流的事件名。
    event_name: str = ""
    # workflow_name 表示 GitHub Actions 当前工作流名。
    workflow_name: str = ""
    # workflow_ref 表示工作流引用路径。
    workflow_ref: str = ""
    # workflow_sha 表示工作流定义对应的提交号。
    workflow_sha: str = ""
    # repository_name 表示仓库全名。
    repository_name: str = ""
    # branch_name 表示当前运行所在分支名。
    branch_name: str = ""
    # commit_sha 表示当前代码提交号。
    commit_sha: str = ""
    # actor_name 表示最初触发这次运行的账号名。
    actor_name: str = ""
    # actor_id 表示最初触发这次运行的账号 ID。
    actor_id: str = ""
    # triggering_actor 表示重新运行时的操作者账号名。
    triggering_actor: str = ""
    # run_id 表示当前工作流运行 ID。
    run_id: str = ""
    # run_number 表示当前工作流运行序号。
    run_number: str = ""


@dataclass(slots=True)
class ApiCallResult:
    # 这个结构表示一次 HTTP 调用的统一结果。
    # endpoint_name 表示这次请求对应的接口名称。
    endpoint_name: str
    # http_status 表示 HTTP 状态码，拿不到时为 None。
    http_status: int | None
    # raw_text 保存原始响应正文。
    raw_text: str
    # json_body 保存 JSON 解析成功后的结果。
    json_body: Any | None
    # error_text 保存请求异常或回退失败时的错误说明。
    error_text: str
    # retry_after_seconds 保存服务端 Retry-After 建议等待秒数，仅 429/503 等限流响应会填值。
    retry_after_seconds: float | None = None

    @property
    def code(self) -> Any:
        # 只有 JSON 响应是字典结构时，才尝试读取业务码字段。
        if isinstance(self.json_body, dict):
            return self.json_body.get("code")
        return None

    @property
    def message(self) -> str:
        # 业务消息统一从这里读取，外层不需要重复写字典取值逻辑。
        if isinstance(self.json_body, dict):
            return str(self.json_body.get("message", ""))
        return ""


@dataclass(slots=True)
class StageLog:
    # 这个结构保存一条阶段日志的完整信息。
    # level 表示日志级别。
    level: str
    # stage 表示日志所属的业务阶段。
    stage: str
    # message 表示实际日志内容。
    message: str
    # timestamp_text 表示已经格式化好的时间文本。
    timestamp_text: str
    # raw_line 表示打印到控制台的完整原始行。
    raw_line: str


@dataclass(slots=True)
class StageResult:
    # 这个结构保存单个业务阶段的最终结构化结果。
    # code 表示该阶段对应接口或动作的结果码。
    code: str = ""
    # status 表示该阶段的归类状态。
    status: str = ""
    # detail 保存该阶段的具体说明。
    detail: str = ""


@dataclass(slots=True)
class ExecutionSnapshot:
    # 这个对象承载主流程执行后的完整快照。
    # final_status 和 final_title 表示最终结果状态及其标题文案。
    final_status: str = ""
    final_title: str = ""
    # environment_label、reason 和强制推送相关字段用于消息和 Summary 展示。
    environment_label: str = ""
    reason: str = ""
    force_push_active: bool = False
    force_push_source: str = ""
    # 学校和账号基础信息用于追踪当前签到主体。
    school_name: str = ""
    school_id: str = ""
    token: str = ""
    user_id: str = ""
    user_number: str = ""
    user_name: str = ""
    class_name: str = ""
    # 积分与签到统计信息来自登录接口和签到接口响应。
    point: str = ""
    point_rank: str = ""
    entrance_year: str = ""
    graduation_year: str = ""
    sign_point: str = ""
    sign_in_month_count: str = ""
    continuous_sign_in: str = ""
    # target_sign_type 保存当前配置要求匹配的签到类型文本。
    target_sign_type: str = ""
    # 签到提交参数相关字段保存最终参与提交或展示的地点信息。
    sign_type_remark: str = ""
    sign_address: str = ""
    sign_address_name: str = ""
    sign_longitude: str = ""
    sign_latitude: str = ""
    # 当前时间和日期文本用于判断当天签到状态并生成对外展示文本。
    current_time_text: str = ""
    today_text: str = ""
    # 首次查询、验证查询和发起签到的结果会在这里分别保留。
    initial_query_signed_today: bool = False
    verify_query_signed_today: bool = False
    sign_api_code: str = ""
    sign_api_message: str = ""
    initial_query_message: str = ""
    verify_query_message: str = ""
    # 以下集合字段用于承载 Summary、日志和排查信息。
    config_sources_text: list[str] = field(default_factory=list)
    workflow_info_text: list[str] = field(default_factory=list)
    recent_sign_times: list[str] = field(default_factory=list)
    timeline: list[StageLog] = field(default_factory=list)
    stage_results: dict[str, StageResult] = field(default_factory=dict)
    # 错误上下文用于异常通知和 GitHub Actions Summary 错误详情区块。
    error_stage: str = ""
    error_endpoint: str = ""
    error_file: str = ""
    error_line: str = ""
    error_traceback: str = ""
    context_lines: list[str] = field(default_factory=list)
    # raw_response_output_path 保存这次运行生成的原始响应文件路径。
    raw_response_output_path: str = ""
