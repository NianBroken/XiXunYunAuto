# 习讯云状态自查脚本（本地运行版）。
# 只做登录和签到主页查询，不会发起签到，也不会发送任何通知，适合在本地核对：
#   1. 账号、密码、学校 ID 是否可正常登录；
#   2. 今天是否已签到、最近签到记录、本月次数、连续签到天数；
#   3. 签到查询接口返回的签到类型 mark_list（key -> value），用于确定 sign.target_type / sign.remark；
#   4. 签到资源信息（mid_sign_address / mid_sign_longitude / mid_sign_latitude），用于核对兜底地址和经纬度。
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# 保证从仓库根目录导入模块时行为一致。
REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="习讯云状态自查：登录并查询今日签到状态（不发起签到）",
    )
    parser.add_argument(
        "--config",
        default=os.getenv("XIXUNYUN_CONFIG_PATH", "config/config.json"),
        help="配置文件路径，默认 config/config.json",
    )
    parser.add_argument(
        "--test-push",
        action="store_true",
        help="只发送一条测试推送（不登录、不签到），用于验证 Bark 配置是否生效",
    )
    return parser.parse_args()


def send_test_push(config_path: str) -> int:
    # 只加载配置并发送一条测试通知，不会登录习讯云，也不会发起签到。
    from config.loader import load_config
    from messaging.notifier import send_notification
    from support.time_utils import format_datetime, now_in_timezone

    try:
        config = load_config(config_path, False)
    except Exception as exc:  # noqa: BLE001
        print(f"配置加载失败: {exc}")
        return 1
    if not config.notification.enabled:
        print("notification.enabled 为 false，请先在 config/config.json 中开启推送。")
        return 1

    variables = {
        "title": "习讯云自动签到·推送测试",
        "current_time": format_datetime(
            now_in_timezone(config.runtime.timezone_name),
            config.runtime.time_format,
        ),
        "body": (
            "如果你收到这条消息，说明 Bark 推送配置已生效。\n"
            "之后每天 7:00 / 21:00 的签到结果都会以同样方式推送到手机。"
        ),
    }
    try:
        response = send_notification(
            config.notification.request_template,
            variables,
            config.runtime.request_timeout_seconds,
        )
    except Exception as exc:  # noqa: BLE001
        print(f"测试推送发送失败: {exc}")
        return 1

    print(f"推送 HTTP 状态码: {response['http_status']}")
    print(f"推送响应: {str(response['raw_text'])[:300]}")
    json_body = response.get("json_body")
    code = json_body.get("code") if isinstance(json_body, dict) else None
    if code in (200, "200") or (response["http_status"] == 200 and code is None):
        print("测试推送已发送，请查看手机通知。")
        return 0
    print("推送返回非成功状态，请检查 device_key 是否填写正确。")
    return 1


def build_services(config):  # type: ignore[no-untyped-def]
    # 延迟导入，避免 argparse 帮助信息被业务模块的导入副作用打断。
    from api.client import ApiClient
    from core.retry import RetryManager
    from support.logging_utils import RunLogger
    from support.response_recorder import ResponseRecorder

    logger = RunLogger(config.runtime.timezone_name, config.runtime.time_format)
    # 自查脚本默认把原始响应打印到控制台，方便直接核对接口返回内容。
    recorder = ResponseRecorder(
        timezone_name=config.runtime.timezone_name,
        time_format=config.runtime.time_format,
        console_enabled=True,
        file_enabled=False,
        console_truncate=2000,
    )
    client = ApiClient(
        config.runtime.request_timeout_seconds,
        recorder,
        config.api.tls_impersonate,
        config.runtime.proxy,
    )
    retry_manager = RetryManager(
        config.runtime.retry_attempts,
        config.runtime.retry_interval_seconds,
        logger,
        rate_limit_attempts=config.runtime.rate_limit_attempts,
        max_interval_seconds=config.runtime.rate_limit_max_interval_seconds,
    )
    return client, retry_manager, logger


def print_mark_list(json_body: object) -> None:
    # mark_list 决定 sign.target_type 能匹配到哪些签到类型，直接打印 key -> value 映射。
    data = json_body.get("data", {}) if isinstance(json_body, dict) else {}
    mark_list = data.get("mark_list") if isinstance(data, dict) else None
    print("—" * 60)
    print("签到类型映射（mark_list，key -> value）：")
    if not isinstance(mark_list, list) or not mark_list:
        print("  接口未返回 mark_list；可在配置 sign.remark 中手动填写签到类型值。")
        return
    for item in mark_list:
        if not isinstance(item, dict):
            continue
        print(f"  {item.get('key', '')} -> {item.get('value', '')}")


def main() -> int:
    # Windows 控制台默认 GBK 编码时，保证中文输出不会因为编码问题中断。
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args()

    if args.test_push:
        # --test-push 是独立分支：只发推送，不进入登录和查询流程。
        return send_test_push(args.config)

    os.environ.setdefault("XIXUNYUN_CONFIG_PATH", args.config)
    return run_status_query(args.config)


def run_status_query(config_path: str) -> int:
    # 状态查询的可复用入口：命令行脚本与 Web 管理界面都调用这里。
    # 只登录并查询签到主页，不发起签到、不发送通知。
    import main as app
    from api.endpoints import build_app_headers
    from support.time_utils import now_in_timezone

    environment = app.build_environment()
    try:
        config = app.load_config(config_path, environment.is_github_actions)
    except Exception as exc:  # noqa: BLE001
        print(f"配置加载失败: {exc}")
        return 1

    client, retry_manager, logger = build_services(config)
    snapshot = app.ExecutionSnapshot(environment_label="本地自查")
    # 关键修复：自查快照必须补上当天日期文本，否则“今日是否已签到”判定基线为空，
    # 会永远得到“否”。正式流程里这一步由主程序在启动阶段完成。
    snapshot.today_text = app.today_text(config.runtime.timezone_name)
    snapshot.current_time_text = app.format_datetime(
        now_in_timezone(config.runtime.timezone_name),
        config.runtime.time_format,
    )

    # 设备标识与请求头构造逻辑与主流程保持一致：配置留空时也会固定保存，不会随机变化。
    app_version = app.resolve_app_version(config)
    device_uuid, registration_id, _identity_source = app.resolve_device_identity(config)
    app_headers = build_app_headers(
        app_version, config.api.system_version, user_agent=config.api.user_agent
    )

    try:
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

        params = app.build_home_query_params(
            config, school_id, snapshot, snapshot.token, app_version
        )
        home_result = app.query_sign_home(
            client,
            retry_manager,
            logger,
            snapshot,
            stage="状态查询",
            stage_key="status_query",
            params=params,
            app_headers=app_headers,
        )
        details = app.parse_sign_home(
            home_result,
            config,
            snapshot,
            stage="状态查询",
            require_remark=False,
            target_sign_type=config.sign.target_type,
        )

        print("=" * 60)
        print("习讯云状态自查结果")
        print("=" * 60)
        print(f"学校 ID       : {school_id}")
        print(f"姓名          : {snapshot.user_name}")
        print(f"学号          : {snapshot.user_number}")
        print(f"班级          : {snapshot.class_name}")
        print(f"积分/排名     : {snapshot.point} / {snapshot.point_rank}")
        print(f"今日是否已签到: {'是' if details['signed_today'] else '否'}")
        print(f"本月签到次数  : {details['sign_in_month_count']}")
        print(f"连续签到天数  : {details['continuous_sign_in']}")
        print(f"最近签到记录  : {details['recent_sign_times']}")
        resources = details.get("sign_resources_info", {})
        if isinstance(resources, dict) and resources:
            print("签到资源信息  ：")
            for key in (
                "mid_sign_address",
                "mid_sign_longitude",
                "mid_sign_latitude",
            ):
                if key in resources:
                    print(f"  {key} = {resources.get(key)}")
        print(f"当前时间      : {now_in_timezone(config.runtime.timezone_name)}")
        print_mark_list(home_result.json_body)
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"状态自查失败: {exc}")
        return 1
    finally:
        client.close()


def fetch_mark_list(config_path: str) -> list[dict]:
    # 登录账号并查询签到主页，返回该账号的签到类型列表（mark_list）。
    # 返回结构：[{"key": "0", "value": "上班"}, ...]，失败时抛出异常。
    import main as app
    from api.endpoints import build_app_headers

    environment = app.build_environment()
    config = app.load_config(config_path, environment.is_github_actions)
    client, retry_manager, logger = build_services(config)
    snapshot = app.ExecutionSnapshot(environment_label="类型同步")
    snapshot.today_text = app.today_text(config.runtime.timezone_name)

    app_version = app.resolve_app_version(config)
    device_uuid, registration_id, _identity_source = app.resolve_device_identity(config)
    app_headers = build_app_headers(
        app_version, config.api.system_version, user_agent=config.api.user_agent
    )
    try:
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

        params = app.build_home_query_params(
            config, school_id, snapshot, snapshot.token, app_version
        )
        home_result = app.query_sign_home(
            client,
            retry_manager,
            logger,
            snapshot,
            stage="类型同步",
            stage_key="mark_sync",
            params=params,
            app_headers=app_headers,
        )
        data = (
            home_result.json_body.get("data", {})
            if isinstance(home_result.json_body, dict)
            else {}
        )
        mark_list = data.get("mark_list") if isinstance(data, dict) else None
        if not isinstance(mark_list, list) or not mark_list:
            raise RuntimeError("签到查询接口未返回 mark_list（签到类型列表）")
        marks: list[dict] = []
        for item in mark_list:
            if not isinstance(item, dict):
                continue
            value = str(item.get("value", "")).strip()
            if not value:
                continue
            marks.append({"key": str(item.get("key", "")).strip(), "value": value})
        if not marks:
            raise RuntimeError("签到类型列表为空")
        return marks
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
