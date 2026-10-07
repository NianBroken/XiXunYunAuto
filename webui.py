#!/usr/bin/env python3
# 习讯云本地 Web 管理界面（本地运行版）。
# 只监听本机（默认 127.0.0.1:8787），用于可视化管理：
#   - 账号登录信息（学校、账号、密码、地址、经纬度）
#   - 签到信息（签到类型 / remark）
#   - 接口参数、推送配置、AI 报告默认参数
#   - 每日任务时间表（几点签到上班/下班、几点发日报/周报、AI 主题等）
#   - 快捷操作：保存配置、测试推送、状态查询、查看调度器执行记录
#
# 启动方式：
#   python webui.py                 # 默认 http://127.0.0.1:8787
#   python webui.py --port 9000
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# 状态查询与测试推送都会重定向标准输出，这里用锁保证同一时间只有一个操作在跑。
OPERATION_LOCK = threading.Lock()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="习讯云本地 Web 管理界面")
    parser.add_argument(
        "--config",
        default=os.getenv("XIXUNYUN_CONFIG_PATH", "config/config.json"),
        help="配置文件路径，默认 config/config.json",
    )
    parser.add_argument("--host", default="127.0.0.1", help="监听地址，默认 127.0.0.1（仅本机）")
    parser.add_argument("--port", type=int, default=8787, help="监听端口，默认 8787")
    return parser.parse_args()


# ---------------------------------------------------------------------------
# 配置读写
# ---------------------------------------------------------------------------

def _spec_value(field: object) -> str:
    # 兼容 {value, env_name} 结构或纯字符串两种写法。
    if isinstance(field, dict):
        return str(field.get("value", ""))
    if field is None:
        return ""
    return str(field)


def _spec_bool(field: object, default: bool = False) -> bool:
    if isinstance(field, bool):
        return field
    if isinstance(field, str):
        text = field.strip().lower()
        if text in {"true", "1", "yes", "on"}:
            return True
        if text in {"false", "0", "no", "off"}:
            return False
    return default


def _set_spec_value(section: dict, key: str, value: object) -> None:
    # 原地更新字段值；原结构是 {value, env_name} 时只改 value，保留 env_name 绑定。
    current = section.get(key)
    if isinstance(current, dict):
        current["value"] = value
    else:
        section[key] = value


def read_editable_config(config_path: str) -> dict:
    raw = json.loads(Path(config_path).read_text(encoding="utf-8-sig"))
    account = raw.get("account", {}) if isinstance(raw.get("account"), dict) else {}
    sign = raw.get("sign", {}) if isinstance(raw.get("sign"), dict) else {}
    api = raw.get("api", {}) if isinstance(raw.get("api"), dict) else {}
    notification = raw.get("notification", {}) if isinstance(raw.get("notification"), dict) else {}
    request = notification.get("request", {}) if isinstance(notification.get("request"), dict) else {}
    body_fields = request.get("body_fields", {}) if isinstance(request.get("body_fields"), dict) else {}
    report = raw.get("report", {}) if isinstance(raw.get("report"), dict) else {}
    schedule = raw.get("schedule", {}) if isinstance(raw.get("schedule"), dict) else {}

    return {
        "path": str(Path(config_path).resolve()),
        "account": {
            key: _spec_value(account.get(key))
            for key in (
                "school_id",
                "account",
                "password",
                "address",
                "address_name",
                "longitude",
                "latitude",
            )
        },
        "sign": {
            "target_type": _spec_value(sign.get("target_type")),
            "remark": _spec_value(sign.get("remark")),
        },
        "api": {
            key: _spec_value(api.get(key))
            for key in (
                "app_version",
                "platform",
                "from_source",
                "system_version",
                "device_model",
                "uuid",
                "registration_id",
                "user_agent",
                "tls_impersonate",
            )
        },
        "notification": {
            "enabled": _spec_bool(notification.get("enabled")),
            "force_push": _spec_bool(notification.get("force_push")),
            "push_url": _spec_value(request.get("url")),
            "device_key": _spec_value(body_fields.get("device_key")),
            "group": _spec_value(body_fields.get("group")),
        },
        "report": {
            key: _spec_value(report.get(key))
            for key in (
                "api_key",
                "model",
                "role",
                "theme",
                "theme_day",
                "theme_week",
                "theme_month",
                "generator",
            )
        },
        "schedule": {
            "enabled": _spec_bool(schedule.get("enabled"), True),
            "catch_up_minutes": int(schedule.get("catch_up_minutes", 30) or 30),
            "tasks": schedule.get("tasks", []) if isinstance(schedule.get("tasks"), list) else [],
        },
    }


def save_editable_config(config_path: str, payload: dict) -> None:
    # 合并保存：在原始文件结构上原地更新字段，保留注释与 env_name 绑定。
    config_file = Path(config_path)
    raw = json.loads(config_file.read_text(encoding="utf-8-sig"))

    account = raw.setdefault("account", {})
    for key in (
        "school_id",
        "account",
        "password",
        "address",
        "address_name",
        "longitude",
        "latitude",
    ):
        if key in payload.get("account", {}):
            _set_spec_value(account, key, str(payload["account"].get(key, "")).strip())

    sign = raw.setdefault("sign", {})
    for key in ("target_type", "remark"):
        if key in payload.get("sign", {}):
            _set_spec_value(sign, key, str(payload["sign"].get(key, "")).strip())

    api = raw.setdefault("api", {})
    for key in (
        "app_version",
        "platform",
        "from_source",
        "system_version",
        "device_model",
        "uuid",
        "registration_id",
        "user_agent",
        "tls_impersonate",
    ):
        if key in payload.get("api", {}):
            _set_spec_value(api, key, str(payload["api"].get(key, "")).strip())

    notification_payload = payload.get("notification", {})
    if notification_payload:
        notification = raw.setdefault("notification", {})
        if "enabled" in notification_payload:
            notification["enabled"] = bool(notification_payload["enabled"])
        if "force_push" in notification_payload:
            notification["force_push"] = bool(notification_payload["force_push"])
        request = notification.setdefault("request", {})
        if "push_url" in notification_payload:
            url_field = request.get("url")
            if isinstance(url_field, dict):
                url_field["value"] = str(notification_payload["push_url"]).strip()
            else:
                request["url"] = str(notification_payload["push_url"]).strip()
        body_fields = request.setdefault("body_fields", {})
        if "device_key" in notification_payload:
            key_field = body_fields.get("device_key")
            if isinstance(key_field, dict):
                key_field["value"] = str(notification_payload["device_key"]).strip()
            else:
                body_fields["device_key"] = str(notification_payload["device_key"]).strip()
        if "group" in notification_payload:
            group_field = body_fields.get("group")
            if isinstance(group_field, dict):
                group_field["value"] = str(notification_payload["group"]).strip()
            elif str(notification_payload["group"]).strip():
                body_fields["group"] = str(notification_payload["group"]).strip()

    report_payload = payload.get("report", {})
    if report_payload:
        report = raw.setdefault("report", {})
        for key in (
            "api_key",
            "model",
            "role",
            "theme",
            "theme_day",
            "theme_week",
            "theme_month",
            "generator",
        ):
            if key in report_payload:
                _set_spec_value(report, key, str(report_payload.get(key, "")).strip())

    schedule_payload = payload.get("schedule", {})
    if schedule_payload:
        schedule = raw.setdefault("schedule", {})
        if "enabled" in schedule_payload:
            schedule["enabled"] = bool(schedule_payload["enabled"])
        if "catch_up_minutes" in schedule_payload:
            schedule["catch_up_minutes"] = int(schedule_payload["catch_up_minutes"] or 0)
        if "tasks" in schedule_payload:
            schedule["tasks"] = schedule_payload["tasks"]

    # 先写临时文件并通过配置加载器校验，校验失败时保持原文件不变。
    temp_file = config_file.with_suffix(config_file.suffix + ".saving")
    temp_file.write_text(
        json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    try:
        from config.loader import load_config

        load_config(str(temp_file), False)
    except Exception:
        temp_file.unlink(missing_ok=True)
        raise
    os.replace(temp_file, config_file)


# ---------------------------------------------------------------------------
# HTTP 处理
# ---------------------------------------------------------------------------

class WebUiHandler(BaseHTTPRequestHandler):
    server_version = "XiXunYunWebUI/1.0"

    def log_message(self, format: str, *args: object) -> None:
        # 控制台只保留精简日志，避免每个请求刷屏。
        print(f"[webui] {self.address_string()} {format % args}", flush=True)

    def _config_path(self) -> str:
        return str(getattr(self.server, "config_path"))

    def _send_json(self, payload: object, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html_text: str) -> None:
        body = html_text.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        return payload if isinstance(payload, dict) else {}

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/":
            self._send_html(INDEX_HTML)
            return
        if path == "/api/config":
            try:
                self._send_json({"ok": True, "config": read_editable_config(self._config_path())})
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, status=500)
            return
        if path == "/api/scheduler-state":
            try:
                state_file = Path(self._config_path()).resolve().parent / "scheduler_state.json"
                state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
                self._send_json({"ok": True, "state": state})
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": str(exc)}, status=500)
            return
        self._send_json({"ok": False, "error": "未知路径"}, status=404)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        try:
            payload = self._read_json_body()
        except Exception as exc:  # noqa: BLE001
            self._send_json({"ok": False, "error": f"请求体不是合法 JSON: {exc}"}, status=400)
            return

        if path == "/api/config":
            try:
                save_editable_config(self._config_path(), payload)
                self._send_json({"ok": True, "message": "配置已保存并通过校验"})
            except Exception as exc:  # noqa: BLE001
                self._send_json({"ok": False, "error": f"保存失败: {exc}"}, status=400)
            return
        if path == "/api/test-push":
            with OPERATION_LOCK:
                buffer = io.StringIO()
                try:
                    import query_status

                    with contextlib.redirect_stdout(buffer):
                        code = query_status.send_test_push(self._config_path())
                    self._send_json({"ok": code == 0, "output": buffer.getvalue()})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
            return
        if path == "/api/status":
            with OPERATION_LOCK:
                buffer = io.StringIO()
                try:
                    import query_status

                    with contextlib.redirect_stdout(buffer):
                        code = query_status.run_status_query(self._config_path())
                    self._send_json({"ok": code == 0, "output": buffer.getvalue()})
                except Exception as exc:  # noqa: BLE001
                    self._send_json({"ok": False, "error": str(exc)}, status=500)
            return
        self._send_json({"ok": False, "error": "未知路径"}, status=404)


# ---------------------------------------------------------------------------
# 页面
# ---------------------------------------------------------------------------

INDEX_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>习讯云管理台</title>
<style>
  :root { --bg:#f5f6fa; --card:#fff; --line:#e3e5ee; --brand:#3b6ef6; --ok:#1a9e5c; --err:#d93025; --muted:#7a7f8f; }
  * { box-sizing: border-box; }
  body { margin:0; background:var(--bg); color:#23262f; font:14px/1.6 "Microsoft YaHei",system-ui,sans-serif; }
  .top { position:sticky; top:0; z-index:9; background:#fff; border-bottom:1px solid var(--line);
         padding:12px 20px; display:flex; gap:12px; align-items:center; flex-wrap:wrap; }
  .top h1 { font-size:17px; margin:0 12px 0 0; }
  .path { color:var(--muted); font-size:12px; word-break:break-all; flex:1; min-width:200px; }
  .wrap { max-width:1080px; margin:18px auto 60px; padding:0 16px; display:grid; gap:16px; }
  .card { background:var(--card); border:1px solid var(--line); border-radius:10px; padding:16px 18px; }
  .card h2 { font-size:15px; margin:0 0 12px; display:flex; align-items:center; gap:8px; }
  .grid { display:grid; grid-template-columns:repeat(auto-fill,minmax(240px,1fr)); gap:10px 14px; }
  label { display:flex; flex-direction:column; gap:4px; font-size:13px; color:#3d4152; }
  input[type=text], input[type=password], input[type=number], input[type=time], select {
    padding:7px 9px; border:1px solid var(--line); border-radius:7px; font-size:13px; background:#fbfcff; width:100%;
  }
  input:focus, select:focus { outline:2px solid #cdd9ff; border-color:var(--brand); }
  .row { display:flex; gap:10px; align-items:center; flex-wrap:wrap; }
  button { border:0; border-radius:8px; padding:8px 16px; font-size:13px; cursor:pointer; background:var(--brand); color:#fff; }
  button.secondary { background:#eceffb; color:#2f3a63; }
  button.danger { background:#fdecec; color:var(--err); }
  button:disabled { opacity:.55; cursor:not-allowed; }
  .muted { color:var(--muted); font-size:12px; }
  .task { border:1px dashed var(--line); border-radius:9px; padding:12px; margin-bottom:10px; background:#fafbff; }
  .task .row.head { justify-content:space-between; margin-bottom:8px; }
  .task .row.head strong { font-size:13px; }
  .days { display:flex; gap:8px; flex-wrap:wrap; font-size:12px; }
  .days label { flex-direction:row; align-items:center; gap:4px; }
  pre.out { background:#0f1220; color:#d7e0ff; padding:12px; border-radius:8px; max-height:420px; overflow:auto;
            font-size:12px; white-space:pre-wrap; word-break:break-all; }
  .toast { padding:8px 14px; border-radius:8px; font-size:13px; display:none; }
  .toast.ok { display:block; background:#e7f7ee; color:var(--ok); }
  .toast.err { display:block; background:#fdecec; color:var(--err); }
  details summary { cursor:pointer; color:var(--muted); font-size:12px; }
  .hint { color:var(--muted); font-size:12px; margin-top:4px; }
</style>
</head>
<body>
<div class="top">
  <h1>习讯云管理台</h1>
  <div class="path" id="configPath">配置加载中……</div>
  <button id="btnSave" onclick="saveConfig()">保存配置</button>
  <span class="toast" id="toast"></span>
</div>

<div class="wrap">

  <div class="card">
    <h2>账号登录信息</h2>
    <div class="grid">
      <label>学校 ID（优先于学校名称）<input type="text" id="acc_school_id"></label>
      <label>账号<input type="text" id="acc_account"></label>
      <label>密码<input type="password" id="acc_password"></label>
      <label>签到地址（留空自动获取）<input type="text" id="acc_address"></label>
      <label>地点名称<input type="text" id="acc_address_name"></label>
      <label>经度<input type="text" id="acc_longitude"></label>
      <label>纬度<input type="text" id="acc_latitude"></label>
    </div>
  </div>

  <div class="card">
    <h2>签到信息</h2>
    <div class="grid">
      <label>签到类型（如 上班 / 下班）<input type="text" id="sign_target_type"></label>
      <label>签到类型值 remark（留空自动匹配）<input type="text" id="sign_remark"></label>
    </div>
    <div class="hint">已在你的学校（2186）实测：0=上班、8=下班、2=假期。时间表中的任务会按各自的类型覆盖这里。</div>
  </div>

  <div class="card">
    <h2>推送与报告</h2>
    <div class="grid">
      <label>启用推送<select id="ntf_enabled"><option value="false">关闭</option><option value="true">开启</option></select></label>
      <label>重复签到也推送<select id="ntf_force_push"><option value="false">否</option><option value="true">是</option></select></label>
      <label>推送地址<input type="text" id="ntf_push_url"></label>
      <label>Bark device_key<input type="text" id="ntf_device_key"></label>
      <label>通知分组<input type="text" id="ntf_group"></label>
      <label>Gemini API Key（留空用离线模板）<input type="password" id="rep_api_key"></label>
      <label>Gemini 模型<input type="text" id="rep_model"></label>
      <label>默认岗位角色<input type="text" id="rep_role"></label>
      <label>日报主题<input type="text" id="rep_theme_day" placeholder="日报单独设置的主题"></label>
      <label>周报主题<input type="text" id="rep_theme_week" placeholder="周报单独设置的主题"></label>
      <label>月报主题<input type="text" id="rep_theme_month" placeholder="月报单独设置的主题"></label>
      <label>生成方式<select id="rep_generator">
        <option value="auto">auto（有 Key 用 AI）</option>
        <option value="gemini">gemini</option>
        <option value="template">template（离线模板）</option>
      </select></label>
    </div>
  </div>

  <div class="card">
    <h2>每日任务时间表</h2>
    <div class="row" style="margin-bottom:10px">
      <label style="flex-direction:row;align-items:center;gap:6px">总开关
        <select id="sch_enabled"><option value="true">启用</option><option value="false">停用</option></select>
      </label>
      <label style="flex-direction:row;align-items:center;gap:6px">补跑窗口(分钟)
        <input type="number" id="sch_catchup" min="0" style="width:90px">
      </label>
      <button class="secondary" onclick="addTask()">＋ 添加任务</button>
    </div>
    <div id="tasks"></div>
    <div class="hint">时间表由 scheduler.py 执行：<b>daemon</b> 常驻到点触发，或 cron 每分钟执行 <b>python scheduler.py once</b>；也可手动补跑 <b>python scheduler.py run --task "任务名"</b>。</div>
  </div>

  <div class="card">
    <h2>快捷操作</h2>
    <div class="row">
      <button class="secondary" onclick="testPush()">测试推送</button>
      <button class="secondary" onclick="queryStatus()">状态查询（不签到）</button>
      <button class="secondary" onclick="loadState()">查看调度器执行记录</button>
    </div>
    <pre class="out" id="opOut" style="margin-top:12px">（操作输出显示在这里）</pre>
  </div>

  <div class="card">
    <details>
      <summary>高级：接口参数（模拟真实客户端，一般无需修改）</summary>
      <div class="grid" style="margin-top:10px">
        <label>接口版本号<input type="text" id="api_app_version"></label>
        <label>平台标识<input type="text" id="api_platform"></label>
        <label>系统版本<input type="text" id="api_system_version"></label>
        <label>设备型号<input type="text" id="api_device_model"></label>
        <label>设备 UUID<input type="text" id="api_uuid"></label>
        <label>推送注册 ID<input type="text" id="api_registration_id"></label>
        <label>自定义 User-Agent<input type="text" id="api_user_agent"></label>
        <label>TLS 指纹模板<input type="text" id="api_tls_impersonate"></label>
      </div>
    </details>
  </div>

</div>

<template id="taskTpl">
  <div class="task">
    <div class="row head">
      <strong class="t-title">任务</strong>
      <span>
        <label style="display:inline-flex;flex-direction:row;align-items:center;gap:4px">启用
          <input type="checkbox" class="t-enabled" checked>
        </label>
        <button class="danger" onclick="this.closest('.task').remove()">删除</button>
      </span>
    </div>
    <div class="grid">
      <label>任务名称<input type="text" class="t-name"></label>
      <label>执行时间<input type="time" class="t-time"></label>
      <label>动作<select class="t-action">
        <option value="sign">签到</option>
        <option value="report">报告</option>
      </select></label>
      <label>每月执行日（0=不限，-1=月末，月报用）<input type="number" class="t-month-day" min="-1" max="31" value="0"></label>
    </div>
    <div class="days" style="margin-top:8px">
      执行日（不勾选=每天）：
      <label><input type="checkbox" class="t-day" value="1">周一</label>
      <label><input type="checkbox" class="t-day" value="2">周二</label>
      <label><input type="checkbox" class="t-day" value="3">周三</label>
      <label><input type="checkbox" class="t-day" value="4">周四</label>
      <label><input type="checkbox" class="t-day" value="5">周五</label>
      <label><input type="checkbox" class="t-day" value="6">周六</label>
      <label><input type="checkbox" class="t-day" value="7">周日</label>
    </div>
    <div class="grid t-sign-fields" style="margin-top:8px">
      <label>签到类型（上班/下班…）<input type="text" class="t-sign-type"></label>
      <label>签到值 remark（可留空）<input type="text" class="t-remark"></label>
    </div>
    <div class="grid t-report-fields" style="margin-top:8px">
      <label>报告类型<select class="t-business">
        <option value="day">日报</option>
        <option value="week">周报</option>
        <option value="month">月报</option>
      </select></label>
      <label>AI 主题<input type="text" class="t-theme" placeholder="例如：物流管理系统后端开发"></label>
      <label>岗位角色<input type="text" class="t-role"></label>
      <label>第几个月<input type="number" class="t-month" min="1" value="1"></label>
      <label>图片附件路径（可留空）<input type="text" class="t-image"></label>
      <label>生成方式<select class="t-generator">
        <option value="auto">auto</option>
        <option value="gemini">gemini</option>
        <option value="template">template</option>
      </select></label>
      <label>内容文件（可留空）<input type="text" class="t-content-file"></label>
      <label style="flex-direction:row;align-items:center;gap:6px">只生成不提交
        <input type="checkbox" class="t-dryrun">
      </label>
      <label style="flex-direction:row;align-items:center;gap:6px">参考历史报告（日报←前几日日报 / 周报←本周日报 / 月报←本月日+周报）
        <input type="checkbox" class="t-reference">
      </label>
    </div>
  </div>
</template>

<script>
const $ = id => document.getElementById(id);

function toast(text, ok=true){
  const el = $('toast');
  el.textContent = text;
  el.className = 'toast ' + (ok ? 'ok' : 'err');
  setTimeout(()=>{ el.className = 'toast'; }, 5000);
}

function setOut(text){ $('opOut').textContent = text || '（无输出）'; }

function applyConfigToForm(cfg){
  $('configPath').textContent = '配置文件: ' + cfg.path;
  const map = {
    acc_school_id: cfg.account.school_id, acc_account: cfg.account.account,
    acc_password: cfg.account.password, acc_address: cfg.account.address,
    acc_address_name: cfg.account.address_name, acc_longitude: cfg.account.longitude,
    acc_latitude: cfg.account.latitude,
    sign_target_type: cfg.sign.target_type, sign_remark: cfg.sign.remark,
    ntf_push_url: cfg.notification.push_url, ntf_device_key: cfg.notification.device_key,
    ntf_group: cfg.notification.group,
    rep_api_key: cfg.report.api_key, rep_model: cfg.report.model,
    rep_role: cfg.report.role, rep_theme_day: cfg.report.theme_day,
    rep_theme_week: cfg.report.theme_week, rep_theme_month: cfg.report.theme_month,
    api_app_version: cfg.api.app_version, api_platform: cfg.api.platform,
    api_system_version: cfg.api.system_version, api_device_model: cfg.api.device_model,
    api_uuid: cfg.api.uuid, api_registration_id: cfg.api.registration_id,
    api_user_agent: cfg.api.user_agent, api_tls_impersonate: cfg.api.tls_impersonate,
  };
  for (const [id, value] of Object.entries(map)) {
    if ($(id)) $(id).value = value ?? '';
  }
  $('ntf_enabled').value = String(!!cfg.notification.enabled);
  $('ntf_force_push').value = String(!!cfg.notification.force_push);
  $('rep_generator').value = cfg.report.generator || 'auto';
  $('sch_enabled').value = String(!!cfg.schedule.enabled);
  $('sch_catchup').value = cfg.schedule.catch_up_minutes ?? 30;
  renderTasks(cfg.schedule.tasks || []);
}

function renderTasks(tasks){
  const container = $('tasks');
  container.innerHTML = '';
  tasks.forEach(task => container.appendChild(buildTaskCard(task)));
  if (!tasks.length) {
    const empty = document.createElement('div');
    empty.className = 'muted';
    empty.textContent = '暂无任务，点击「＋ 添加任务」开始配置。';
    container.appendChild(empty);
  }
}

function buildTaskCard(task){
  const node = $('taskTpl').content.firstElementChild.cloneNode(true);
  const q = sel => node.querySelector(sel);
  q('.t-name').value = task.name || '';
  q('.t-title').textContent = task.name || '新任务';
  q('.t-name').addEventListener('input', e => { q('.t-title').textContent = e.target.value || '新任务'; });
  q('.t-time').value = task.time || '07:00';
  q('.t-month-day').value = task.month_day ?? 0;
  q('.t-action').value = task.action || 'sign';
  q('.t-enabled').checked = task.enabled !== false;
  q('.t-sign-type').value = task.sign_type || '';
  q('.t-remark').value = task.remark || '';
  q('.t-business').value = task.business_type || 'day';
  q('.t-theme').value = task.theme || '';
  q('.t-role').value = task.role || '';
  q('.t-month').value = task.month || 1;
  q('.t-image').value = task.image || '';
  q('.t-generator').value = task.generator || 'auto';
  q('.t-content-file').value = task.content_file || '';
  q('.t-dryrun').checked = !!task.dry_run;
  q('.t-reference').checked = !!task.reference_history;
  const days = new Set((task.weekday || []).map(String));
  node.querySelectorAll('.t-day').forEach(cb => { cb.checked = days.has(cb.value); });

  const toggle = () => {
    const isSign = q('.t-action').value === 'sign';
    q('.t-sign-fields').style.display = isSign ? '' : 'none';
    q('.t-report-fields').style.display = isSign ? 'none' : '';
  };
  q('.t-action').addEventListener('change', toggle);
  toggle();
  return node;
}

function addTask(){
  const container = $('tasks');
  const empty = container.querySelector('.muted');
  if (empty) empty.remove();
  container.appendChild(buildTaskCard({time:'22:00', action:'report', business_type:'day'}));
}

function collectTasks(){
  return Array.from(document.querySelectorAll('#tasks .task')).map(node => {
    const q = sel => node.querySelector(sel);
    return {
      name: q('.t-name').value.trim(),
      enabled: q('.t-enabled').checked,
      time: q('.t-time').value || '07:00',
      weekday: Array.from(node.querySelectorAll('.t-day:checked')).map(cb => parseInt(cb.value, 10)),
      month_day: parseInt(q('.t-month-day').value || '0', 10),
      action: q('.t-action').value,
      sign_type: q('.t-sign-type').value.trim(),
      remark: q('.t-remark').value.trim(),
      business_type: q('.t-business').value,
      role: q('.t-role').value.trim(),
      theme: q('.t-theme').value.trim(),
      month: parseInt(q('.t-month').value || '1', 10),
      image: q('.t-image').value.trim(),
      generator: q('.t-generator').value,
      content_file: q('.t-content-file').value.trim(),
      dry_run: q('.t-dryrun').checked,
      reference_history: q('.t-reference').checked,
    };
  }).filter(task => task.name || task.sign_type || task.theme);
}

function collectConfig(){
  return {
    account: {
      school_id: $('acc_school_id').value, account: $('acc_account').value,
      password: $('acc_password').value, address: $('acc_address').value,
      address_name: $('acc_address_name').value, longitude: $('acc_longitude').value,
      latitude: $('acc_latitude').value,
    },
    sign: { target_type: $('sign_target_type').value, remark: $('sign_remark').value },
    api: {
      app_version: $('api_app_version').value, platform: $('api_platform').value,
      from_source: 'app', system_version: $('api_system_version').value,
      device_model: $('api_device_model').value, uuid: $('api_uuid').value,
      registration_id: $('api_registration_id').value, user_agent: $('api_user_agent').value,
      tls_impersonate: $('api_tls_impersonate').value,
    },
    notification: {
      enabled: $('ntf_enabled').value === 'true',
      force_push: $('ntf_force_push').value === 'true',
      push_url: $('ntf_push_url').value,
      device_key: $('ntf_device_key').value,
      group: $('ntf_group').value,
    },
    report: {
      api_key: $('rep_api_key').value, model: $('rep_model').value,
      role: $('rep_role').value,
      theme_day: $('rep_theme_day').value, theme_week: $('rep_theme_week').value,
      theme_month: $('rep_theme_month').value,
      generator: $('rep_generator').value,
    },
    schedule: {
      enabled: $('sch_enabled').value === 'true',
      catch_up_minutes: parseInt($('sch_catchup').value || '30', 10),
      tasks: collectTasks(),
    },
  };
}

async function loadConfig(){
  try {
    const res = await fetch('/api/config');
    const data = await res.json();
    if (!data.ok) { toast('配置加载失败: ' + data.error, false); return; }
    applyConfigToForm(data.config);
  } catch (err) { toast('配置加载失败: ' + err, false); }
}

async function saveConfig(){
  const btn = $('btnSave');
  btn.disabled = true;
  try {
    const res = await fetch('/api/config', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(collectConfig()) });
    const data = await res.json();
    if (data.ok) { toast(data.message || '已保存'); await loadConfig(); }
    else { toast(data.error || '保存失败', false); }
  } catch (err) { toast('保存失败: ' + err, false); }
  finally { btn.disabled = false; }
}

async function postOp(url, runningText){
  setOut(runningText);
  try {
    const res = await fetch(url, { method:'POST' });
    const data = await res.json();
    if (data.output !== undefined) setOut(data.output);
    else if (data.error) setOut('失败: ' + data.error);
    else setOut(JSON.stringify(data, null, 2));
  } catch (err) { setOut('请求失败: ' + err); }
}

function testPush(){ postOp('/api/test-push', '正在发送测试推送……'); }
function queryStatus(){ postOp('/api/status', '正在登录并查询状态，请稍候（约 3-10 秒）……'); }

async function loadState(){
  setOut('正在读取调度器执行记录……');
  try {
    const res = await fetch('/api/scheduler-state');
    const data = await res.json();
    setOut(data.ok ? JSON.stringify(data.state, null, 2) : '读取失败: ' + data.error);
  } catch (err) { setOut('读取失败: ' + err); }
}

loadConfig();
</script>
</body>
</html>
"""


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    args = parse_args()
    config_path = Path(args.config).resolve()
    if not config_path.exists():
        print(f"配置文件不存在: {config_path}")
        return 1

    server = ThreadingHTTPServer((args.host, args.port), WebUiHandler)
    server.config_path = str(config_path)  # type: ignore[attr-defined]
    url = f"http://{args.host}:{args.port}/"
    print("=" * 56)
    print("习讯云管理台已启动")
    print(f"  访问地址: {url}")
    print(f"  配置文件: {config_path}")
    if args.host not in {"127.0.0.1", "localhost"}:
        print("  警告: 当前监听地址不是本机回环地址，配置中包含账号密码，请勿暴露到公网！")
    print("  按 Ctrl+C 停止")
    print("=" * 56)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n管理台已停止")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
