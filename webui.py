#!/usr/bin/env python3
# 习讯云本地 Web 管理界面（本地运行版）。
# 只监听本机（默认 127.0.0.1:8787），用于可视化管理：
#   - 账号与签到（学校、账号、密码、地址、经纬度、默认签到类型）
#   - 推送配置与 AI 报告默认参数（日/周/月报主题分别设置）
#   - 每日任务时间表（几点签到上班/下班、几点发日报/周报/月报、AI 主题等）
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
    server_version = "XiXunYunWebUI/1.1"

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
  :root{
    --bg:#f3f5fb; --card:#ffffff; --line:#e6eaf5; --line-strong:#d8deee;
    --ink:#242a3d; --ink-2:#5a6178; --muted:#8b93ab;
    --brand:#4f6df5; --brand-2:#6f8cff; --brand-soft:#eef2ff;
    --ok:#18a058; --ok-soft:#e6f7ee; --err:#d93838; --err-soft:#fdecec;
    --violet:#7a5af8; --violet-soft:#f1ecff; --cyan:#0e9ec7; --cyan-soft:#e5f7fd;
    --shadow:0 8px 28px rgba(36,42,61,.07);
    --radius:16px;
  }
  *{box-sizing:border-box}
  html,body{height:100%}
  body{
    margin:0;color:var(--ink);
    font:14px/1.65 -apple-system,"PingFang SC","Microsoft YaHei",system-ui,sans-serif;
    background:
      radial-gradient(1100px 520px at 8% -12%, #e6ecff 0%, transparent 55%),
      radial-gradient(900px 480px at 108% -6%, #f3eaff 0%, transparent 55%),
      var(--bg);
    -webkit-font-smoothing:antialiased;
  }

  /* ---------- 顶栏 ---------- */
  .topbar{
    position:sticky;top:0;z-index:20;
    display:flex;align-items:center;gap:16px;flex-wrap:wrap;
    padding:14px 26px;
    background:rgba(255,255,255,.86);
    backdrop-filter:saturate(1.6) blur(14px);
    border-bottom:1px solid var(--line);
  }
  .brand{display:flex;align-items:center;gap:12px;min-width:260px}
  .logo{
    width:40px;height:40px;border-radius:12px;display:grid;place-items:center;
    color:#fff;font-size:19px;font-weight:700;
    background:linear-gradient(135deg,var(--brand),var(--violet));
    box-shadow:0 6px 16px rgba(79,109,245,.35);
  }
  .brand h1{margin:0;font-size:16px;letter-spacing:.3px}
  .brand .sub{color:var(--muted);font-size:12px;margin-top:1px;word-break:break-all;max-width:52vw}
  .top-actions{margin-left:auto;display:flex;gap:10px;align-items:center}

  /* ---------- 分栏布局 ---------- */
  .shell{display:flex;gap:20px;max-width:1180px;margin:22px auto 72px;padding:0 18px;align-items:flex-start}
  .sidebar{
    position:sticky;top:88px;width:234px;flex:none;
    background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
    box-shadow:var(--shadow);padding:12px;animation:rise .35s ease both;
  }
  .side-title{font-size:11px;letter-spacing:2px;color:var(--muted);font-weight:700;padding:6px 10px 10px}
  .nav-item{
    display:flex;align-items:center;gap:10px;width:100%;padding:11px 12px;margin-bottom:4px;
    border:0;border-radius:11px;background:transparent;color:var(--ink-2);
    font-size:13.5px;font-weight:600;font-family:inherit;cursor:pointer;text-align:left;
    transition:background .15s,color .15s,box-shadow .15s;
  }
  .nav-item svg{width:17px;height:17px;flex:none;opacity:.9}
  .nav-item:hover{background:#f2f5ff;color:var(--brand)}
  .nav-item.active{
    background:linear-gradient(135deg,var(--brand-soft),#f5f1ff);
    color:var(--brand);box-shadow:inset 3px 0 0 var(--brand);
  }
  .nav-item .count{
    margin-left:auto;font-size:11px;font-weight:700;color:#fff;
    background:linear-gradient(135deg,var(--brand),var(--brand-2));
    border-radius:999px;padding:1px 9px;
  }
  .content{flex:1;min-width:0;display:grid;gap:18px}
  .page{animation:rise .28s ease both}

  /* ---------- 卡片 ---------- */
  .card{
    background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
    padding:20px 22px;box-shadow:var(--shadow);
    animation:rise .35s ease both;
  }
  @keyframes rise{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}
  .card-head{display:flex;gap:12px;align-items:flex-start;margin-bottom:16px}
  .card-head .ico{
    width:38px;height:38px;border-radius:11px;display:grid;place-items:center;flex:none;
  }
  .ico svg{width:19px;height:19px}
  .ico-blue{background:var(--brand-soft);color:var(--brand)}
  .ico-violet{background:var(--violet-soft);color:var(--violet)}
  .ico-cyan{background:var(--cyan-soft);color:var(--cyan)}
  .ico-amber{background:#fff4e0;color:#d97a10}
  .ico-rose{background:var(--err-soft);color:var(--err)}
  .card-head h2{margin:0;font-size:15px;line-height:1.4}
  .card-head .desc{margin:2px 0 0;color:var(--muted);font-size:12px}

  /* ---------- 表单 ---------- */
  .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(236px,1fr));gap:12px 14px}
  .field{display:flex;flex-direction:column;gap:6px;font-size:13px;color:var(--ink-2)}
  .field>span.t{font-weight:600;color:var(--ink);font-size:12.5px}
  .field>span.t em{font-style:normal;color:var(--muted);font-weight:400;margin-left:6px}
  input[type=text],input[type=password],input[type=number],input[type=time],select{
    width:100%;padding:9px 12px;font-size:13px;color:var(--ink);
    background:#f8f9fd;border:1px solid var(--line-strong);border-radius:10px;
    transition:border-color .15s,box-shadow .15s,background .15s;appearance:none;
  }
  input:hover,select:hover{border-color:#c6cfe8}
  input:focus,select:focus{
    outline:none;background:#fff;border-color:var(--brand);
    box-shadow:0 0 0 3px rgba(79,109,245,.14);
  }
  select{
    background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 24 24' fill='none' stroke='%238b93ab' stroke-width='2.4' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M6 9l6 6 6-6'/%3E%3C/svg%3E");
    background-repeat:no-repeat;background-position:right 12px center;padding-right:34px;
  }

  .field-inline{
    display:flex;align-items:center;justify-content:space-between;gap:10px;
    padding:9px 12px;background:#f8f9fd;border:1px solid var(--line-strong);
    border-radius:10px;font-size:13px;color:var(--ink-2);font-weight:600;
  }

  /* ---------- 开关 ---------- */
  .switch{position:relative;display:inline-block;width:42px;height:24px;flex:none;cursor:pointer}
  .switch input{position:absolute;opacity:0;width:0;height:0}
  .switch i{
    position:absolute;inset:0;border-radius:999px;background:#d5dbeb;transition:.2s;
  }
  .switch i::after{
    content:"";position:absolute;top:3px;left:3px;width:18px;height:18px;border-radius:50%;
    background:#fff;box-shadow:0 1px 4px rgba(20,30,60,.28);transition:.2s;
  }
  .switch input:checked+i{background:linear-gradient(135deg,var(--brand),var(--brand-2))}
  .switch input:checked+i::after{transform:translateX(18px)}

  /* ---------- 按钮 ---------- */
  .btn{
    border:0;border-radius:10px;padding:9px 18px;font-size:13px;font-weight:600;
    color:#fff;cursor:pointer;letter-spacing:.2px;
    background:linear-gradient(135deg,var(--brand),var(--brand-2));
    box-shadow:0 6px 16px rgba(79,109,245,.28);
    transition:transform .12s,box-shadow .12s,opacity .12s;
  }
  .btn:hover{transform:translateY(-1px);box-shadow:0 9px 20px rgba(79,109,245,.34)}
  .btn:active{transform:translateY(0)}
  .btn:disabled{opacity:.55;cursor:not-allowed;transform:none}
  .btn.ghost{
    background:#fff;color:var(--ink-2);border:1px solid var(--line-strong);box-shadow:none;
  }
  .btn.ghost:hover{border-color:var(--brand);color:var(--brand);box-shadow:0 4px 12px rgba(79,109,245,.12)}
  .btn.danger{background:var(--err-soft);color:var(--err);box-shadow:none}
  .btn.danger:hover{background:#fbdcdc}
  .icon-btn{
    width:32px;height:32px;padding:0;border-radius:9px;border:1px solid var(--line-strong);
    background:#fff;color:var(--muted);font-size:14px;line-height:1;cursor:pointer;transition:.15s;
  }
  .icon-btn:hover{color:var(--err);border-color:#f2b9b9;background:var(--err-soft)}

  /* ---------- 提示 ---------- */
  .hint{color:var(--muted);font-size:12px;margin-top:10px;line-height:1.7}
  .hint b{color:var(--ink-2)}
  .callout{
    margin-top:12px;padding:10px 14px;border-radius:12px;font-size:12.5px;line-height:1.7;
    background:linear-gradient(135deg,#f2f5ff,#f7f3ff);border:1px solid #e4e9fb;color:#4a5378;
  }
  .callout b{color:var(--brand)}

  /* ---------- 时间表 ---------- */
  .schedule-bar{display:flex;gap:14px;align-items:center;flex-wrap:wrap;margin-bottom:14px}
  .chip{
    display:inline-flex;align-items:center;gap:6px;padding:5px 12px;border-radius:999px;
    background:var(--brand-soft);color:var(--brand);font-size:12px;font-weight:600;
  }
  .task{
    border:1px solid var(--line);border-radius:14px;padding:14px 16px;margin-bottom:12px;
    background:linear-gradient(180deg,#fcfdff, #f8faff);
    transition:border-color .15s,box-shadow .15s;
  }
  .task:hover{border-color:#d3dcf5;box-shadow:0 6px 18px rgba(36,42,61,.06)}
  .task-head{display:flex;align-items:center;gap:10px;margin-bottom:12px}
  .task-badge{
    flex:none;padding:4px 12px;border-radius:999px;font-size:12px;font-weight:700;letter-spacing:.4px;
  }
  .badge-sign{background:var(--brand-soft);color:var(--brand)}
  .badge-report{background:var(--violet-soft);color:var(--violet)}
  .task-name{
    flex:1;min-width:140px;border:1px solid transparent;background:transparent;font-weight:700;font-size:13.5px;
    padding:6px 10px;border-radius:9px;
  }
  .task-name:hover{border-color:var(--line-strong);background:#fff}
  .task-name:focus{background:#fff}

  .panel{border-radius:12px;padding:12px 14px 14px;margin-top:10px}
  .panel .panel-title{font-size:12px;font-weight:700;margin:0 0 8px;letter-spacing:.3px}
  .panel-sign{background:linear-gradient(135deg,#f2f5ff,#f7f9ff);border:1px solid #e3e9fb}
  .panel-sign .panel-title{color:var(--brand)}
  .panel-report{background:linear-gradient(135deg,#f6f3ff,#faf8ff);border:1px solid #e9e3fb}
  .panel-report .panel-title{color:var(--violet)}

  .days{display:flex;gap:7px;flex-wrap:wrap;align-items:center;margin-top:12px}
  .days .label{font-size:12px;color:var(--muted);margin-right:2px}
  .day-pill{position:relative;display:inline-block}
  .day-pill input{position:absolute;opacity:0;pointer-events:none}
  .day-pill span{
    display:inline-block;padding:4px 12px;border-radius:999px;font-size:12px;cursor:pointer;
    background:#fff;border:1px solid var(--line-strong);color:var(--ink-2);transition:.15s;user-select:none;
  }
  .day-pill span:hover{border-color:var(--brand);color:var(--brand)}
  .day-pill input:checked+span{
    background:linear-gradient(135deg,var(--brand),var(--brand-2));
    border-color:transparent;color:#fff;box-shadow:0 4px 10px rgba(79,109,245,.3);
  }
  .empty{
    text-align:center;color:var(--muted);font-size:13px;padding:26px 10px;
    border:1.5px dashed var(--line-strong);border-radius:14px;background:#fbfcff;
  }

  /* ---------- 输出控制台 ---------- */
  .console{margin-top:14px;border-radius:13px;overflow:hidden;border:1px solid #1d2544;background:#12172b}
  .console .bar{display:flex;gap:6px;align-items:center;padding:9px 14px;background:#0d1120}
  .console .bar i{width:10px;height:10px;border-radius:50%}
  .console .bar i:nth-child(1){background:#ff5f57}
  .console .bar i:nth-child(2){background:#febc2e}
  .console .bar i:nth-child(3){background:#28c840}
  .console .bar span{margin-left:8px;color:#5b6a99;font-size:11px;letter-spacing:.5px}
  .console pre{
    margin:0;padding:13px 15px;max-height:400px;overflow:auto;
    color:#c9d4ff;font:12px/1.7 Consolas,"JetBrains Mono",monospace;
    white-space:pre-wrap;word-break:break-all;
  }

  /* ---------- 高级折叠 ---------- */
  details.advanced{border:1px solid var(--line);border-radius:var(--radius);background:var(--card);box-shadow:var(--shadow);overflow:hidden}
  details.advanced summary{
    list-style:none;cursor:pointer;padding:16px 22px;font-size:13px;font-weight:600;color:var(--ink-2);
    display:flex;align-items:center;gap:10px;user-select:none;
  }
  details.advanced summary::-webkit-details-marker{display:none}
  details.advanced summary .chev{transition:.2s;color:var(--muted);font-size:12px}
  details.advanced[open] summary .chev{transform:rotate(90deg)}
  details.advanced .body{padding:0 22px 20px}

  /* ---------- Toast ---------- */
  .toast{
    position:fixed;top:74px;right:26px;z-index:50;max-width:380px;
    padding:12px 18px;border-radius:12px;font-size:13px;font-weight:600;
    box-shadow:0 14px 34px rgba(20,30,60,.18);
    opacity:0;transform:translateY(-10px) scale(.98);pointer-events:none;transition:.25s;
  }
  .toast.show{opacity:1;transform:none}
  .toast.ok{background:#10321f;color:#b7f0cd;border:1px solid #1c5233}
  .toast.err{background:#3a1417;color:#ffc9c9;border:1px solid #6b2327}

  @media (max-width:900px){
    .shell{flex-direction:column;padding:0 12px;margin-top:16px}
    .sidebar{position:static;width:100%;display:flex;flex-wrap:wrap;gap:6px;padding:10px}
    .side-title{display:none}
    .nav-item{width:auto;margin:0;padding:8px 12px;font-size:12.5px}
  }
  @media (max-width:640px){
    .topbar{padding:12px 16px}
    .shell{padding:0 12px;margin-top:16px}
    .card{padding:16px 14px}
    .brand .sub{max-width:100%}
  }
</style>
</head>
<body>

<header class="topbar">
  <div class="brand">
    <span class="logo">习</span>
    <div>
      <h1>习讯云管理台</h1>
      <div class="sub" id="configPath">配置加载中……</div>
    </div>
  </div>
  <div class="top-actions">
    <span class="chip" id="pageCrumb">账号与签到</span>
    <button class="btn ghost" onclick="loadConfig()">↻ 刷新</button>
    <button class="btn" id="btnSave" onclick="saveConfig()">保存配置</button>
  </div>
</header>

<div class="shell">

  <aside class="sidebar">
    <div class="side-title">管理菜单</div>
    <button class="nav-item active" id="nav-account" data-label="账号与签到" onclick="switchPanel('account')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg>
      账号与签到
    </button>
    <button class="nav-item" id="nav-notify" data-label="推送与报告" onclick="switchPanel('notify')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>
      推送与报告
    </button>
    <button class="nav-item" id="nav-schedule" data-label="每日任务时间表" onclick="switchPanel('schedule')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg>
      任务时间表
      <span class="count" id="navTaskCount">0</span>
    </button>
    <button class="nav-item" id="nav-actions" data-label="快捷操作" onclick="switchPanel('actions')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>
      快捷操作
    </button>
    <button class="nav-item" id="nav-advanced" data-label="高级设置" onclick="switchPanel('advanced')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>
      高级设置
    </button>
  </aside>

  <main class="content">

  <section class="card page" id="panel-account">
    <div class="card-head">
      <span class="ico ico-blue"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg></span>
      <div>
        <h2>账号与签到</h2>
        <p class="desc">登录信息、签到地点与默认签到类型。时间表任务会按各自配置覆盖这里的默认类型。</p>
      </div>
    </div>
    <div class="grid">
      <label class="field"><span class="t">学校 ID</span><input type="text" id="acc_school_id" placeholder="优先于学校名称"></label>
      <label class="field"><span class="t">账号</span><input type="text" id="acc_account"></label>
      <label class="field"><span class="t">密码</span><input type="password" id="acc_password"></label>
      <label class="field"><span class="t">签到地址 <em>留空自动获取</em></span><input type="text" id="acc_address"></label>
      <label class="field"><span class="t">地点名称</span><input type="text" id="acc_address_name"></label>
      <label class="field"><span class="t">经度</span><input type="text" id="acc_longitude"></label>
      <label class="field"><span class="t">纬度</span><input type="text" id="acc_latitude"></label>
      <label class="field"><span class="t">默认签到类型</span><input type="text" id="sign_target_type" placeholder="上班 / 下班"></label>
      <label class="field"><span class="t">默认签到值 remark <em>留空自动匹配</em></span><input type="text" id="sign_remark" placeholder="0 / 8…"></label>
    </div>
    <div class="callout">实测学校 2186:<b>0 = 上班</b>、<b>8 = 下班</b>、2 = 假期。「默认签到类型」用于手动运行 <b>python main.py</b> 时的签到；时间表里的任务各自带类型，互不影响。</div>
  </section>

  <section class="card page" id="panel-notify" style="display:none">
    <div class="card-head">
      <span class="ico ico-violet"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg></span>
      <div>
        <h2>推送与报告</h2>
        <p class="desc">手机推送（Bark）与 AI 实习报告默认参数；日报 / 周报 / 月报的主题可以分别设置。</p>
      </div>
    </div>
    <div class="grid">
      <div class="field-inline"><span>启用推送</span><label class="switch"><input type="checkbox" id="ntf_enabled"><i></i></label></div>
      <div class="field-inline"><span>重复签到也推送</span><label class="switch"><input type="checkbox" id="ntf_force_push"><i></i></label></div>
      <label class="field"><span class="t">推送地址</span><input type="text" id="ntf_push_url"></label>
      <label class="field"><span class="t">Bark device_key</span><input type="text" id="ntf_device_key"></label>
      <label class="field"><span class="t">通知分组</span><input type="text" id="ntf_group"></label>
      <label class="field"><span class="t">Gemini API Key <em>留空用离线模板</em></span><input type="password" id="rep_api_key"></label>
      <label class="field"><span class="t">Gemini 模型</span><input type="text" id="rep_model"></label>
      <label class="field"><span class="t">默认岗位角色</span><input type="text" id="rep_role"></label>
      <label class="field"><span class="t">日报主题</span><input type="text" id="rep_theme_day" placeholder="日报单独设置的主题"></label>
      <label class="field"><span class="t">周报主题</span><input type="text" id="rep_theme_week" placeholder="周报单独设置的主题"></label>
      <label class="field"><span class="t">月报主题</span><input type="text" id="rep_theme_month" placeholder="月报单独设置的主题"></label>
      <label class="field"><span class="t">生成方式</span><select id="rep_generator">
        <option value="auto">auto（有 Key 用 AI）</option>
        <option value="gemini">gemini</option>
        <option value="template">template（离线模板）</option>
      </select></label>
    </div>
  </section>

  <section class="card page" id="panel-schedule" style="display:none">
    <div class="card-head">
      <span class="ico ico-cyan"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg></span>
      <div>
        <h2>每日任务时间表</h2>
        <p class="desc">到点签到（上班 / 下班 / 其他类型）或提交 AI 报告（日报 / 周报 / 月报）。</p>
      </div>
    </div>
    <div class="schedule-bar">
      <div class="field-inline" style="padding:6px 12px"><span>总开关</span><label class="switch"><input type="checkbox" id="sch_enabled"><i></i></label></div>
      <label class="field" style="max-width:170px"><span class="t">补跑窗口（分钟）</span><input type="number" id="sch_catchup" min="0"></label>
      <span class="chip" id="taskCount">共 0 个任务</span>
      <button class="btn ghost" onclick="addTask()">＋ 添加任务</button>
    </div>
    <div id="tasks"></div>
    <div class="hint">时间表由 <b>scheduler.py</b> 执行：<b>daemon</b> 常驻到点触发，或 cron 每分钟执行 <b>python scheduler.py once</b>；也可手动补跑 <b>python scheduler.py run --task "任务名"</b>。</div>
  </section>

  <section class="card page" id="panel-actions" style="display:none">
    <div class="card-head">
      <span class="ico ico-amber"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg></span>
      <div>
        <h2>快捷操作</h2>
        <p class="desc">测试推送、查询签到状态（只读，不签到）、查看调度器执行记录。</p>
      </div>
    </div>
    <div class="row" style="display:flex;gap:10px;flex-wrap:wrap">
      <button class="btn ghost" onclick="testPush()">📮 测试推送</button>
      <button class="btn ghost" onclick="queryStatus()">🔍 状态查询</button>
      <button class="btn ghost" onclick="loadState()">📋 调度记录</button>
    </div>
    <div class="console">
      <div class="bar"><i></i><i></i><i></i><span>操作输出</span></div>
      <pre id="opOut">（操作输出显示在这里）</pre>
    </div>
  </section>

  <section class="card page" id="panel-advanced" style="display:none">
    <div class="card-head">
      <span class="ico ico-rose"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg></span>
      <div>
        <h2>高级设置</h2>
        <p class="desc">接口参数（模拟真实客户端，来自 HAR 抓包），一般无需修改。</p>
      </div>
    </div>
    <div class="grid">
        <label class="field"><span class="t">接口版本号</span><input type="text" id="api_app_version"></label>
        <label class="field"><span class="t">平台标识</span><input type="text" id="api_platform"></label>
        <label class="field"><span class="t">系统版本</span><input type="text" id="api_system_version"></label>
        <label class="field"><span class="t">设备型号</span><input type="text" id="api_device_model"></label>
        <label class="field"><span class="t">设备 UUID</span><input type="text" id="api_uuid"></label>
        <label class="field"><span class="t">推送注册 ID</span><input type="text" id="api_registration_id"></label>
        <label class="field"><span class="t">自定义 User-Agent</span><input type="text" id="api_user_agent"></label>
        <label class="field"><span class="t">TLS 指纹模板</span><input type="text" id="api_tls_impersonate"></label>
      </div>
  </section>

  </main>

</div>

<template id="taskTpl">
  <div class="task">
    <div class="task-head">
      <span class="task-badge badge-sign">签到</span>
      <input type="text" class="t-name task-name" placeholder="任务名称（唯一，用于补跑与去重）">
      <label class="switch" title="启用/停用"><input type="checkbox" class="t-enabled" checked><i></i></label>
      <button class="icon-btn" title="删除任务" onclick="this.closest('.task').remove(); updateTaskCount();">✕</button>
    </div>

    <div class="grid">
      <label class="field"><span class="t">执行时间</span><input type="time" class="t-time"></label>
      <label class="field"><span class="t">动作</span><select class="t-action">
        <option value="sign">签到</option>
        <option value="report">报告</option>
      </select></label>
      <label class="field"><span class="t">每月执行日 <em>0=不限，-1=月末</em></span><input type="number" class="t-month-day" min="-1" max="31" value="0"></label>
    </div>

    <div class="days">
      <span class="label">执行日（不勾选 = 每天）：</span>
      <label class="day-pill"><input type="checkbox" class="t-day" value="1"><span>周一</span></label>
      <label class="day-pill"><input type="checkbox" class="t-day" value="2"><span>周二</span></label>
      <label class="day-pill"><input type="checkbox" class="t-day" value="3"><span>周三</span></label>
      <label class="day-pill"><input type="checkbox" class="t-day" value="4"><span>周四</span></label>
      <label class="day-pill"><input type="checkbox" class="t-day" value="5"><span>周五</span></label>
      <label class="day-pill"><input type="checkbox" class="t-day" value="6"><span>周六</span></label>
      <label class="day-pill"><input type="checkbox" class="t-day" value="7"><span>周日</span></label>
    </div>

    <div class="panel panel-sign t-sign-fields">
      <p class="panel-title">签到设置</p>
      <div class="grid">
        <label class="field"><span class="t">签到类型</span><input type="text" class="t-sign-type" placeholder="上班 / 下班…"></label>
        <label class="field"><span class="t">签到值 remark <em>可留空自动匹配</em></span><input type="text" class="t-remark" placeholder="0 / 8…"></label>
      </div>
    </div>

    <div class="panel panel-report t-report-fields">
      <p class="panel-title">报告设置</p>
      <div class="grid">
        <label class="field"><span class="t">报告类型</span><select class="t-business">
          <option value="day">日报</option>
          <option value="week">周报</option>
          <option value="month">月报</option>
        </select></label>
        <label class="field"><span class="t">AI 主题</span><input type="text" class="t-theme" placeholder="例如：物流管理系统后端开发"></label>
        <label class="field"><span class="t">岗位角色</span><input type="text" class="t-role" placeholder="留空用全局默认"></label>
        <label class="field"><span class="t">第几个月</span><input type="number" class="t-month" min="1" value="1"></label>
        <label class="field"><span class="t">图片附件路径 <em>可留空</em></span><input type="text" class="t-image"></label>
        <label class="field"><span class="t">生成方式</span><select class="t-generator">
          <option value="auto">auto</option>
          <option value="gemini">gemini</option>
          <option value="template">template</option>
        </select></label>
        <label class="field"><span class="t">内容文件 <em>可留空</em></span><input type="text" class="t-content-file"></label>
        <div class="field-inline"><span>只生成不提交</span><label class="switch"><input type="checkbox" class="t-dryrun"><i></i></label></div>
        <div class="field-inline" style="grid-column:1/-1"><span>参考历史报告（日报←前几日日报 / 周报←本周日报 / 月报←本月日+周报）</span><label class="switch"><input type="checkbox" class="t-reference"><i></i></label></div>
      </div>
    </div>
  </div>
</template>

<script>
const $ = id => document.getElementById(id);

function toast(text, ok = true){
  const el = $('toast') || (() => { const t = document.createElement('div'); t.id = 'toast'; t.className = 'toast'; document.body.appendChild(t); return t; })();
  el.textContent = text;
  el.className = 'toast show ' + (ok ? 'ok' : 'err');
  clearTimeout(el._timer);
  el._timer = setTimeout(() => { el.className = 'toast'; }, 4200);
}

function setOut(text){ $('opOut').textContent = text || '（无输出）'; }

const PANELS = ['account', 'notify', 'schedule', 'actions', 'advanced'];
function switchPanel(name){
  PANELS.forEach(p => {
    const panel = document.getElementById('panel-' + p);
    const nav = document.getElementById('nav-' + p);
    const active = p === name;
    if (panel) panel.style.display = active ? '' : 'none';
    if (nav) nav.classList.toggle('active', active);
  });
  const nav = document.getElementById('nav-' + name);
  if (nav) $('pageCrumb').textContent = nav.dataset.label || '';
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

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
  $('ntf_enabled').checked = !!cfg.notification.enabled;
  $('ntf_force_push').checked = !!cfg.notification.force_push;
  $('rep_generator').value = cfg.report.generator || 'auto';
  $('sch_enabled').checked = !!cfg.schedule.enabled;
  $('sch_catchup').value = cfg.schedule.catch_up_minutes ?? 30;
  renderTasks(cfg.schedule.tasks || []);
}

function updateTaskCount(){
  const count = document.querySelectorAll('#tasks .task').length;
  $('taskCount').textContent = '共 ' + count + ' 个任务';
  const navBadge = $('navTaskCount');
  if (navBadge) navBadge.textContent = count;
}

function renderTasks(tasks){
  const container = $('tasks');
  container.innerHTML = '';
  tasks.forEach(task => container.appendChild(buildTaskCard(task)));
  if (!tasks.length) {
    const empty = document.createElement('div');
    empty.className = 'empty';
    empty.textContent = '暂无任务,点击「＋ 添加任务」开始配置。';
    container.appendChild(empty);
  }
  updateTaskCount();
}

function buildTaskCard(task){
  const node = $('taskTpl').content.firstElementChild.cloneNode(true);
  const q = sel => node.querySelector(sel);
  const badge = q('.task-badge');
  q('.t-name').value = task.name || '';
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
    badge.textContent = isSign ? '签到' : '报告';
    badge.className = 'task-badge ' + (isSign ? 'badge-sign' : 'badge-report');
  };
  q('.t-action').addEventListener('change', toggle);
  toggle();
  return node;
}

function addTask(){
  const container = $('tasks');
  const empty = container.querySelector('.empty');
  if (empty) empty.remove();
  container.appendChild(buildTaskCard({time:'22:00', action:'report', business_type:'day'}));
  updateTaskCount();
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
      enabled: $('ntf_enabled').checked,
      force_push: $('ntf_force_push').checked,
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
      enabled: $('sch_enabled').checked,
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
  const originalText = btn.textContent;
  btn.disabled = true;
  btn.textContent = '保存中…';
  try {
    const res = await fetch('/api/config', { method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(collectConfig()) });
    const data = await res.json();
    if (data.ok) { toast(data.message || '已保存'); await loadConfig(); }
    else { toast(data.error || '保存失败', false); }
  } catch (err) { toast('保存失败: ' + err, false); }
  finally { btn.disabled = false; btn.textContent = originalText; }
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
switchPanel('account');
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
