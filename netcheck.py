#!/usr/bin/env python3
# 网络自检：确认出口 IP 归属，并检测习讯云登录接口是否被「境外 IP」规则拦截。
# 用法：
#   python netcheck.py                      # 使用 config/config.json
#   python netcheck.py --config /etc/xixunyun/config.json
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from curl_cffi import requests as curl_requests

from api.client import ApiClient, is_geo_blocked, normalize_proxy
from api.endpoints import SCHOOL_MAP_ENDPOINT, build_app_headers
from config.loader import load_config
from core.models import ApiCallResult
from support.response_recorder import ResponseRecorder

# 出口 IP 归属查询：优先国内可达的接口，失败时静默跳过。
IP_LOOKUP_URLS = (
    "http://ip-api.com/json/?lang=zh-CN&fields=status,country,regionName,city,isp,query",
    "https://api.ipify.org?format=json",
)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="习讯云网络自检（出口 IP / 地域限制）")
    parser.add_argument(
        "--config",
        default=os.getenv("XIXUNYUN_CONFIG_PATH", "config/config.json"),
        help="配置文件路径，默认 config/config.json",
    )
    return parser.parse_args()


def _lookup_egress(proxy: str) -> dict[str, Any] | None:
    proxies = {"http": proxy, "https": proxy} if proxy else None
    for url in IP_LOOKUP_URLS:
        try:
            response = curl_requests.get(
                url, timeout=12, impersonate="chrome124", proxies=proxies
            )
            payload = response.json()
        except Exception:  # noqa: BLE001
            continue
        if isinstance(payload, dict) and payload.get("status") not in ("fail", None):
            return payload
        if isinstance(payload, dict) and payload.get("ip"):
            return payload
    return None


def _probe_login_path(proxy: str, config) -> ApiCallResult:  # type: ignore[no-untyped-def]
    recorder = ResponseRecorder(
        timezone_name=config.runtime.timezone_name,
        time_format=config.runtime.time_format,
        console_enabled=False,
        file_enabled=False,
        console_truncate=200,
    )
    client = ApiClient(
        min(config.runtime.request_timeout_seconds, 20),
        recorder,
        config.api.tls_impersonate,
        proxy,
    )
    headers = build_app_headers(
        config.api.app_version, config.api.system_version, user_agent=config.api.user_agent
    )
    return client.request(
        SCHOOL_MAP_ENDPOINT,
        stage="网络自检",
        params={"name": "山东传媒职业学院"},
        headers=headers,
    )


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = _parse_args()
    config = load_config(args.config, False)
    configured_proxy = normalize_proxy(config.runtime.proxy)

    print("=" * 64)
    print("习讯云网络自检")
    print("=" * 64)
    print(f"配置文件   : {config.config_path}")
    print(f"配置代理   : {configured_proxy or '未配置（直连）'}")
    print()

    direct = _lookup_egress("")
    print("-- 1. 直连出口 IP --")
    if direct:
        print(
            f"  IP: {direct.get('query') or direct.get('ip')} | "
            f"国家/地区: {direct.get('country', '未知')} | "
            f"城市: {direct.get('city', '')} | 运营商: {direct.get('isp', '')}"
        )
    else:
        print("  查询失败（网络不可达或被限流）")
    print()

    if configured_proxy:
        proxied = _lookup_egress(configured_proxy)
        print(f"-- 2. 代理出口 IP（{configured_proxy}）--")
        if proxied:
            print(
                f"  IP: {proxied.get('query') or proxied.get('ip')} | "
                f"国家/地区: {proxied.get('country', '未知')} | "
                f"城市: {proxied.get('city', '')} | 运营商: {proxied.get('isp', '')}"
            )
        else:
            print("  代理不可用：请检查地址、端口与代理进程是否启动")
        print()

    print("-- 3. 登录路径探测（按当前配置的代理）--")
    result = _probe_login_path(configured_proxy, config)
    blocked = is_geo_blocked(result)
    if result.http_status == 200 and isinstance(result.json_body, dict):
        print(f"  正常：HTTP 200，接口可访问（业务码 {result.code}）")
    elif blocked:
        print(f"  被拦截：HTTP {result.http_status}「境外禁止访问」")
    elif result.error_text:
        print(f"  请求异常：{result.error_text}")
    else:
        print(f"  异常响应：HTTP {result.http_status}，开头 {result.raw_text[:100]!r}")
    print()

    print("-- 4. 结论 --")
    healthy = result.http_status == 200 and isinstance(result.json_body, dict)
    if blocked and not configured_proxy:
        country = (direct or {}).get("country", "境外")
        print(f"  当前出口 IP 在 {country}，登录接口被服务端地域限制拦截。")
        print("  处理方式（任选其一）：")
        print("    a) 配置境内代理：config.runtime.proxy 或环境变量 XIXUNYUN_PROXY")
        print("       例：socks5h://127.0.0.1:1080（ssh -D 1080 用户@境内服务器）")
        print("    b) 直接把本程序部署到境内服务器运行")
    elif blocked and configured_proxy:
        print("  代理已配置但仍被拦截：说明该代理出口也在境外，请更换境内代理。")
    elif result.error_text or result.http_status is None:
        if configured_proxy:
            print("  代理不可用：请检查代理地址、端口与代理进程；代理不通时请求无法发出。")
        else:
            print(f"  网络异常：{result.error_text or '未拿到 HTTP 状态码'}")
    elif healthy:
        print("  登录路径可正常访问，签到应当可以正常执行。")
    else:
        print(f"  响应异常：HTTP {result.http_status}，请查看日志中的响应内容。")
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
