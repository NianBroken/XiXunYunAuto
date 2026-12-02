# 这个模块保存 Web 管理界面的完整页面模板（HTML + CSS + JS）。
# 从 webui.py 拆分出来，便于独立维护与视觉调整。
# 设计基调：大厂控制台风格（Ant Design 体系），纯色克制配色、扁平卡片、小圆角，无渐变。
from __future__ import annotations

INDEX_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>习讯云管理台</title>
<style>
  :root{
    --primary:#1677ff; --primary-hover:#4096ff; --primary-active:#0958d9; --primary-soft:#e6f4ff;
    --success:#52c41a; --error:#ff4d4f; --warning:#faad14;
    --text:#1f2329; --text-2:#4e5969; --text-3:#86909c;
    --border:#d9d9d9; --border-2:#f0f0f0; --bg:#f5f7fa; --card:#ffffff;
    --radius:8px; --radius-sm:6px;
  }
  *{box-sizing:border-box}
  body{
    margin:0;color:var(--text);background:var(--bg);
    font:14px/1.5715 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
    -webkit-font-smoothing:antialiased;
  }

  /* ---------- 顶栏 ---------- */
  .topbar{
    position:sticky;top:0;z-index:20;
    display:flex;align-items:center;gap:16px;flex-wrap:wrap;
    height:56px;padding:0 24px;
    background:var(--card);border-bottom:1px solid var(--border-2);
  }
  .brand{display:flex;align-items:center;gap:10px;min-width:260px}
  .logo{
    width:30px;height:30px;border-radius:var(--radius-sm);display:grid;place-items:center;
    color:#fff;font-size:15px;font-weight:600;background:var(--primary);flex:none;
  }
  .brand h1{margin:0;font-size:15px;font-weight:600;letter-spacing:0}
  .brand .sub{color:var(--text-3);font-size:12px;margin-top:1px;word-break:break-all;max-width:52vw;line-height:1.3}
  .top-actions{margin-left:auto;display:flex;gap:8px;align-items:center}

  /* ---------- 标签/胶囊 ---------- */
  .chip{
    display:inline-flex;align-items:center;height:22px;padding:0 9px;border-radius:4px;
    background:#f2f3f5;color:var(--text-2);font-size:12px;
  }

  /* ---------- 按钮 ---------- */
  .btn{
    display:inline-flex;align-items:center;justify-content:center;height:32px;padding:0 15px;
    border:1px solid transparent;border-radius:var(--radius-sm);
    background:var(--primary);color:#fff;font-size:13px;font-family:inherit;cursor:pointer;
    transition:background .15s,border-color .15s,color .15s;
  }
  .btn:hover{background:var(--primary-hover)}
  .btn:active{background:var(--primary-active)}
  .btn:disabled{opacity:.5;cursor:not-allowed}
  .btn.ghost{background:var(--card);border-color:var(--border);color:var(--text)}
  .btn.ghost:hover{border-color:var(--primary);color:var(--primary)}
  .icon-btn{
    width:28px;height:28px;padding:0;border:1px solid var(--border);border-radius:var(--radius-sm);
    background:var(--card);color:var(--text-3);font-size:12px;line-height:1;cursor:pointer;
    transition:border-color .15s,color .15s,background .15s;
  }
  .icon-btn:hover{border-color:var(--error);color:var(--error);background:#fff2f0}

  /* ---------- 分栏布局 ---------- */
  .shell{display:flex;gap:16px;max-width:1200px;margin:16px auto 64px;padding:0 24px;align-items:flex-start}
  .sidebar{
    position:sticky;top:72px;width:208px;flex:none;
    background:var(--card);border:1px solid var(--border-2);border-radius:var(--radius);
    padding:8px;
  }
  .side-title{font-size:12px;color:var(--text-3);padding:8px 10px 6px}
  .nav-item{
    display:flex;align-items:center;gap:8px;width:100%;
    padding:9px 10px;margin-bottom:2px;border:0;border-radius:var(--radius-sm);
    background:transparent;color:var(--text-2);
    font-size:13px;font-family:inherit;cursor:pointer;text-align:left;
    transition:background .15s,color .15s;
  }
  .nav-item svg{width:16px;height:16px;flex:none;opacity:.8}
  .nav-item:hover{background:#f2f3f5;color:var(--text)}
  .nav-item.active{background:var(--primary-soft);color:var(--primary);font-weight:600}
  .nav-item.active svg{opacity:1}
  .nav-item .count{
    margin-left:auto;min-width:20px;height:18px;line-height:18px;padding:0 6px;
    border-radius:9px;background:#f2f3f5;color:var(--text-3);
    font-size:11px;font-weight:500;text-align:center;
  }
  .nav-item.active .count{background:var(--primary);color:#fff}
  .content{flex:1;min-width:0;display:grid;gap:16px}
  .page{display:block}

  /* ---------- 卡片 ---------- */
  .card{
    background:var(--card);border:1px solid var(--border-2);border-radius:var(--radius);
    padding:20px;box-shadow:0 1px 2px rgba(0,0,0,.02);
  }
  .card-head{
    display:flex;gap:10px;align-items:flex-start;
    margin:-20px -20px 16px;padding:16px 20px 14px;border-bottom:1px solid var(--border-2);
  }
  .card-head .ico{
    width:32px;height:32px;border-radius:var(--radius-sm);display:grid;place-items:center;flex:none;
    background:#f7f8fa;border:1px solid var(--border-2);color:var(--text-2);
  }
  .ico svg{width:16px;height:16px}
  .card-head h2{margin:0;font-size:14px;font-weight:600;line-height:1.5}
  .card-head .desc{margin:2px 0 0;color:var(--text-3);font-size:12px;line-height:1.5}

  /* ---------- 表单 ---------- */
  .grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(232px,1fr));gap:14px 16px}
  .field{display:flex;flex-direction:column;gap:6px}
  .field>span.t{font-size:13px;color:var(--text-2);line-height:1.4}
  .field>span.t em{font-style:normal;color:var(--text-3);font-size:12px;margin-left:6px}
  .field-inline em{font-style:normal;color:var(--text-3);font-size:12px;margin-left:6px}
  input[type=text],input[type=password],input[type=number],input[type=time],select{
    width:100%;height:32px;padding:0 11px;font-size:13px;color:var(--text);
    background:var(--card);border:1px solid var(--border);border-radius:var(--radius-sm);
    transition:border-color .15s,box-shadow .15s;appearance:none;
  }
  /* 日期选择器单独写一套，保留原生日历图标但统一尺寸与配色 */
  input[type=date]{
    width:100%;height:32px;padding:0 8px 0 11px;font-size:13px;color:var(--text);
    background:var(--card);border:1px solid var(--border);border-radius:var(--radius-sm);
    transition:border-color .15s,box-shadow .15s;font-variant-numeric:tabular-nums;
  }
  input[type=date]:hover{border-color:var(--primary-hover)}
  input[type=date]:focus{outline:none;border-color:var(--primary);box-shadow:0 0 0 2px rgba(5,145,255,.1)}
  input[type=date]::-webkit-calendar-picker-indicator{
    opacity:.45;cursor:pointer;transition:opacity .15s;
  }
  input[type=date]:hover::-webkit-calendar-picker-indicator{opacity:.9}
  input[type=date]::-webkit-datetime-edit{color:var(--text)}
  input:hover,select:hover{border-color:var(--primary-hover)}
  input:focus,select:focus{
    outline:none;border-color:var(--primary);box-shadow:0 0 0 2px rgba(5,145,255,.1);
  }
  input::placeholder{color:#bfbfbf}
  select{
    background-image:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 24 24' fill='none' stroke='%23bfbfbf' stroke-width='2.5' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M6 9l6 6 6-6'/%3E%3C/svg%3E");
    background-repeat:no-repeat;background-position:right 11px center;padding-right:32px;
  }
  .field-inline{
    display:flex;align-items:center;justify-content:space-between;gap:10px;height:32px;
    padding:0 11px;background:var(--card);border:1px solid var(--border);
    border-radius:var(--radius-sm);font-size:13px;color:var(--text-2);
  }
  /* 与"标签在上、控件在下"的字段混排时，底部对齐到输入框行 */
  .grid > .field-inline{align-self:end}
  .school-meta{font-size:12px;color:var(--text-3);line-height:1.6}
  .school-meta b{color:var(--text-2);font-weight:500}

  /* ---------- 开关 ---------- */
  .switch{position:relative;display:inline-block;width:36px;height:20px;flex:none;cursor:pointer}
  .switch input{position:absolute;opacity:0;width:0;height:0}
  .switch i{position:absolute;inset:0;border-radius:10px;background:#bfbfbf;transition:background .2s}
  .switch i::after{
    content:"";position:absolute;top:2px;left:2px;width:16px;height:16px;border-radius:50%;
    background:#fff;transition:left .2s;box-shadow:0 1px 2px rgba(0,35,11,.2);
  }
  .switch input:checked+i{background:var(--primary)}
  .switch input:checked+i::after{left:18px}

  /* ---------- 时间表 ---------- */
  .schedule-bar{display:flex;gap:12px;align-items:center;flex-wrap:wrap;margin-bottom:14px}
  .schedule-bar .field{max-width:180px;min-width:150px}
  .task{
    border:1px solid var(--border-2);border-radius:var(--radius);padding:14px 16px;margin-bottom:12px;
    background:var(--card);transition:border-color .15s;
  }
  .task:hover{border-color:var(--border)}
  .task:last-child{margin-bottom:0}
  .task-head{display:flex;align-items:center;gap:10px;margin-bottom:12px}
  .task-badge{
    flex:none;height:22px;line-height:20px;padding:0 8px;border-radius:4px;
    font-size:12px;font-weight:500;border:1px solid transparent;
  }
  .badge-sign{background:var(--primary-soft);border-color:#91caff;color:var(--primary)}
  .badge-report{background:#e6fffb;border-color:#87e8de;color:#08979c}
  .task-name{
    flex:1;min-width:140px;height:30px;padding:0 8px;
    border:1px solid transparent;border-radius:var(--radius-sm);background:transparent;
    font-size:13px;font-weight:600;color:var(--text);font-family:inherit;
    transition:border-color .15s,background .15s;
  }
  .task-name:hover{border-color:var(--border)}
  .task-name:focus{outline:none;background:#fff;border-color:var(--primary);box-shadow:0 0 0 2px rgba(5,145,255,.1)}

  .panel{border-radius:var(--radius-sm);padding:12px 14px;margin-top:12px;background:#fafafa;border:1px solid var(--border-2)}
  .panel .panel-title{
    display:flex;align-items:center;gap:6px;margin:0 0 10px;
    font-size:12px;font-weight:600;color:var(--text-2);letter-spacing:0;
  }
  .panel .panel-title::before{content:"";width:6px;height:6px;border-radius:50%;background:var(--text-3)}
  .panel-sign .panel-title::before{background:var(--primary)}
  .panel-report .panel-title::before{background:#08979c}
  .sync-link{margin-left:auto;color:var(--primary);font-weight:400;cursor:pointer;user-select:none}
  .sync-link:hover{text-decoration:underline}

  .days{display:flex;gap:6px;flex-wrap:wrap;align-items:center;margin-top:12px}
  .days .label{font-size:12px;color:var(--text-3)}
  .day-pill{position:relative;display:inline-block}
  .day-pill input{position:absolute;opacity:0;pointer-events:none}
  .day-pill span{
    display:inline-block;padding:2px 10px;border-radius:var(--radius-sm);font-size:12px;cursor:pointer;
    background:var(--card);border:1px solid var(--border);color:var(--text-2);
    transition:all .15s;user-select:none;line-height:20px;
  }
  .day-pill span:hover{border-color:var(--primary);color:var(--primary)}
  .day-pill input:checked+span{background:var(--primary);border-color:var(--primary);color:#fff}

  .empty{
    text-align:center;color:var(--text-3);font-size:13px;padding:28px 12px;
    border:1px dashed var(--border);border-radius:var(--radius-sm);background:#fafafa;
  }

  /* ---------- 提示 ---------- */
  .hint{color:var(--text-3);font-size:12px;margin-top:10px;line-height:1.8}
  .hint b{color:var(--text-2);font-weight:500}

  /* ---------- 输出控制台 ---------- */
  .console{margin-top:14px;border:1px solid var(--border-2);border-radius:var(--radius-sm);overflow:hidden;background:#fafafa}
  .console .bar{padding:7px 12px;font-size:12px;color:var(--text-3);background:#f7f8fa;border-bottom:1px solid var(--border-2)}
  .console pre{
    margin:0;padding:12px;max-height:380px;overflow:auto;
    color:var(--text-2);font:12px/1.7 ui-monospace,SFMono-Regular,Consolas,"Liberation Mono",monospace;
    white-space:pre-wrap;word-break:break-all;
  }

  /* ---------- 弹窗（学校选择） ---------- */
  .modal-mask{
    position:fixed;inset:0;z-index:60;display:none;align-items:flex-start;justify-content:center;
    background:rgba(0,0,0,.45);padding:8vh 16px 16px;
  }
  .modal-mask.show{display:flex}
  .modal{
    width:640px;max-width:100%;max-height:80vh;background:#fff;border-radius:var(--radius);
    box-shadow:0 12px 32px rgba(0,0,0,.18);display:flex;flex-direction:column;
    animation:modalIn .18s ease;
  }
  @keyframes modalIn{from{opacity:0;transform:translateY(-8px)}to{opacity:1;transform:none}}
  .modal-head{
    display:flex;align-items:center;justify-content:space-between;
    padding:14px 18px;border-bottom:1px solid var(--border-2);font-size:14px;font-weight:600;
  }
  .modal-body{padding:14px 18px 16px;display:flex;flex-direction:column;gap:10px;min-height:0}
  .school-list{overflow:auto;border:1px solid var(--border-2);border-radius:var(--radius-sm);max-height:52vh}
  .school-item{
    display:flex;align-items:center;gap:10px;padding:9px 12px;cursor:pointer;font-size:13px;
    border-bottom:1px solid var(--border-2);transition:background .12s;
  }
  .school-item:last-child{border-bottom:0}
  .school-item:hover{background:#f5f5f5}
  .school-item .sname{flex:1;color:var(--text)}
  .school-item .sprov{color:var(--text-3);font-size:12px;flex:none}
  .school-item .sid{color:var(--text-3);font-size:12px;flex:none;font-variant-numeric:tabular-nums}
  .school-empty{padding:26px;text-align:center;color:var(--text-3);font-size:13px}

  /* ---------- Toast ---------- */
  .toast{
    position:fixed;top:64px;right:24px;z-index:70;max-width:380px;
    padding:9px 14px 9px 34px;background:#fff;border-radius:var(--radius-sm);
    box-shadow:0 6px 16px rgba(0,0,0,.08),0 3px 6px -4px rgba(0,0,0,.12),0 9px 28px 8px rgba(0,0,0,.05);
    font-size:13px;color:var(--text);
    opacity:0;transform:translateY(-6px);pointer-events:none;transition:.25s;
  }
  .toast::before{
    content:"";position:absolute;left:14px;top:50%;margin-top:-4px;
    width:8px;height:8px;border-radius:50%;background:var(--success);
  }
  .toast.err::before{background:var(--error)}
  .toast.show{opacity:1;transform:none}

  @media (max-width:900px){
    .shell{flex-direction:column;padding:0 12px;margin-top:12px}
    .sidebar{position:static;width:100%;display:flex;flex-wrap:wrap;gap:6px;padding:8px}
    .side-title{display:none}
    .nav-item{width:auto;margin:0;padding:7px 10px;font-size:12.5px}
  }
  @media (max-width:640px){
    .topbar{padding:0 16px;height:auto;min-height:56px;padding-top:8px;padding-bottom:8px}
    .shell{padding:0 12px;margin-top:12px}
    .card{padding:16px 14px}
    .card-head{margin:-16px -14px 14px;padding:14px 14px 12px}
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
    <button class="btn ghost" onclick="loadConfig()">刷新</button>
    <button class="btn" id="btnSave" onclick="saveConfig()">保存配置</button>
    <button class="btn ghost" onclick="logout()">退出登录</button>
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
    <button class="nav-item" id="nav-backfill" data-label="报告补写" onclick="switchPanel('backfill')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg>
      报告补写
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
      <span class="ico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/><circle cx="12" cy="7" r="4"/></svg></span>
      <div>
        <h2>账号与签到</h2>
        <p class="desc">登录信息、签到地点与默认签到类型。时间表任务会按各自配置覆盖这里的默认类型。</p>
      </div>
    </div>
    <div class="grid">
      <label class="field"><span class="t">学校 <em>搜索选择后自动填 ID</em></span>
        <div style="display:flex;gap:8px">
          <input type="text" id="acc_school_id" placeholder="学校 ID">
          <button type="button" class="btn ghost" style="flex:none" onclick="openSchoolPicker()">选择学校</button>
        </div>
      </label>
      <label class="field"><span class="t">账号</span><input type="text" id="acc_account"></label>
      <label class="field"><span class="t">密码</span><input type="password" id="acc_password"></label>
      <label class="field"><span class="t">签到地址 <em>留空自动获取</em></span><input type="text" id="acc_address"></label>
      <label class="field"><span class="t">地点名称</span><input type="text" id="acc_address_name"></label>
      <label class="field"><span class="t">经度</span><input type="text" id="acc_longitude"></label>
      <label class="field"><span class="t">纬度</span><input type="text" id="acc_latitude"></label>
      <div class="field">
        <span class="t">经纬度随机微小偏移 <em>±约3米</em></span>
        <div class="field-inline"><span>每次签到坐标略有不同</span><label class="switch"><input type="checkbox" id="acc_coord_jitter"><i></i></label></div>
      </div>
      <label class="field"><span class="t">默认签到类型 <em>用于手动运行 python main.py</em></span><select id="sign_target_type"></select></label>
      <div class="school-meta" id="schoolPickHint" style="grid-column:1/-1"></div>
    </div>
  </section>

  <section class="card page" id="panel-notify" style="display:none">
    <div class="card-head">
      <span class="ico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg></span>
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
      <label class="field"><span class="t">AI 接口地址 <em>OpenAI 兼容</em></span><input type="text" id="rep_base_url" placeholder="https://api.openai.com/v1"></label>
      <label class="field"><span class="t">AI 接口 Key</span><input type="password" id="rep_api_key" placeholder="sk-..."></label>
      <label class="field"><span class="t">模型名称</span><input type="text" id="rep_model" placeholder="gpt-4o-mini / deepseek-chat …"></label>
      <label class="field" style="grid-column:1/-1"><span class="t">报告总主题 <em>所有报告共用的主题；日报/周报/月报单独主题优先</em></span><input type="text" id="rep_theme" placeholder="如：物流系统后端开发 / 电商运营数据整理" oninput="syncIdentityFromRole(false)"></label>
      <label class="field" style="grid-column:1/-1"><span class="t">实习开始时间 <em>早于该日期的日报/周报/月报不统计</em></span><input type="date" id="rep_internship_start"></label>
      <label class="field"><span class="t">岗位角色 <em>输入身份后自动生成下面的身份提示词</em></span><input type="text" id="rep_role" placeholder="如：Java 后端开发实习生" oninput="syncIdentityFromRole(false)"></label>
      <div class="field" style="grid-column:1/-1">
        <span class="t">自我身份提示词 <em>会随每次生成注入 AI；可自由修改，修改后不再自动覆盖</em></span>
        <textarea id="rep_identity" rows="6" placeholder="填写你的实习身份、岗位职责与关注重点，AI 会据此保持第一人称身份认知" style="width:100%;min-height:130px;resize:vertical;padding:9px 11px;border:1px solid var(--border);border-radius:var(--radius-sm);font:inherit;line-height:1.7"></textarea>
        <div style="display:flex;gap:8px;margin-top:8px">
          <button type="button" class="btn ghost" onclick="openIdentityPreview()">按角色重新生成</button>
          <span class="hint" style="margin:0">身份提示词越具体，报告越不容易写成通用套话。</span>
        </div>
      </div>
      <div class="field-inline"><span>周末不上班</span><label class="switch"><input type="checkbox" id="rep_skip_weekend" onchange="syncWeekendOptions()"><i></i></label></div>
      <div class="field-inline" id="wrap_weekend_report" style="display:none"><span>周末生成日报</span><label class="switch"><input type="checkbox" id="rep_weekend_report" onchange="syncWeekendOptions()"><i></i></label></div>
      <label class="field" id="wrap_weekend_theme" style="grid-column:1/-1;display:none"><span class="t">周末主题 <em>周末日报使用</em></span><input type="text" id="rep_weekend_theme" placeholder="在家反思和学习，提升自己"></label>
      <label class="field"><span class="t">日报主题</span><input type="text" id="rep_theme_day" placeholder="日报单独设置的主题"></label>
      <label class="field"><span class="t">周报主题</span><input type="text" id="rep_theme_week" placeholder="周报单独设置的主题"></label>
      <label class="field"><span class="t">月报主题</span><input type="text" id="rep_theme_month" placeholder="月报单独设置的主题"></label>
    </div>
  </section>

  <section class="card page" id="panel-schedule" style="display:none">
    <div class="card-head">
      <span class="ico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/></svg></span>
      <div>
        <h2>每日任务时间表</h2>
        <p class="desc">到点签到（上班 / 下班 / 其他类型）或提交 AI 报告（日报 / 周报 / 月报）。</p>
      </div>
    </div>
    <div class="schedule-bar">
      <div class="field-inline" style="width:auto;gap:12px"><span>总开关</span><label class="switch"><input type="checkbox" id="sch_enabled"><i></i></label></div>
      <label class="field"><span class="t">补跑窗口（分钟）</span><input type="number" id="sch_catchup" min="0"></label>
      <span class="chip" id="taskCount">共 0 个任务</span>
      <button class="btn ghost" onclick="addTask()" style="margin-left:auto">+ 添加任务</button>
    </div>
    <div id="tasks"></div>
    <div class="hint">时间表由 <b>scheduler.py</b> 执行：<b>daemon</b> 常驻到点触发，或 cron 每分钟执行 <b>python scheduler.py once</b>；也可手动补跑 <b>python scheduler.py run --task "任务名"</b>。</div>
    <div class="hint">「周末及节假日不打卡」按国务院放假安排执行（含调休上班日）；已内置 2024–2026 年，新一年安排公布后可在配置同目录的 <b>holidays.json</b> 补充。</div>
  </section>

  <section class="card page" id="panel-actions" style="display:none">
    <div class="card-head">
      <span class="ico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg></span>
      <div>
        <h2>快捷操作</h2>
        <p class="desc">测试推送、查询签到状态（只读，不签到）、查看调度器执行记录。</p>
      </div>
    </div>
    <div class="row" style="display:flex;gap:8px;flex-wrap:wrap">
      <button class="btn ghost" onclick="testPush()">测试推送</button>
      <button class="btn ghost" onclick="queryStatus()">状态查询</button>
      <button class="btn ghost" onclick="loadState()">调度记录</button>
    </div>
    <div class="console">
      <div class="bar">操作输出</div>
      <pre id="opOut">（操作输出显示在这里）</pre>
    </div>
  </section>

  <section class="card page" id="panel-backfill" style="display:none">
    <div class="card-head">
      <span class="ico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/></svg></span>
      <div>
        <h2>报告补写</h2>
        <p class="desc">按「实习期内每天都有日报」的规则统计：从首次签到日到今天，逐日核对是否已提交日报；周末按「周末不上班 / 周末生成日报」设置计入或排除。周报、月报只统计已经结束的周期。</p>
      </div>
    </div>
    <div class="row" style="display:flex;gap:8px;flex-wrap:wrap;align-items:center">
      <button class="btn ghost" id="bfScanBtn" onclick="startBackfillScan()">扫描缺失报告</button>
      <button class="btn ghost" onclick="bfSelectAll(true)">全选</button>
      <button class="btn ghost" onclick="bfSelectAll(false)">清空</button>
      <button class="btn" id="bfPreviewBtn" onclick="startBackfillPreview()" disabled>生成预览（0 篇）</button>
      <button class="btn ghost" id="bfReopenBtn" style="display:none" onclick="bfLoadDraftsAndShow()">查看待确认预览</button>
      <button class="btn ghost" onclick="stopBackfill()">停止</button>
    </div>
    <div class="hint" id="bfProgress" style="margin:10px 0">尚未扫描：点击「扫描缺失报告」开始。</div>
    <div id="bfStats" style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px"></div>
    <div id="bfLists" style="display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:12px"></div>
    <div class="hint" style="margin-top:14px">手动补写指定周期（即使已有报告也会生成预览，可用于重写）：</div>
    <div class="row" style="display:flex;gap:8px;flex-wrap:wrap;align-items:flex-end">
      <label class="field" style="width:110px"><span class="t">类型</span><select id="bfManualType">
        <option value="day">日报</option>
        <option value="week">周报</option>
        <option value="month">月报</option>
      </select></label>
      <label class="field" style="width:160px"><span class="t">开始日期</span><input type="date" id="bfManualStart"></label>
      <label class="field" style="width:160px"><span class="t">结束日期 <em>留空=同开始</em></span><input type="date" id="bfManualEnd"></label>
      <button class="btn ghost" onclick="startManualBackfill()">生成预览</button>
    </div>
    <div id="bfCovered" class="hint" style="margin-top:10px"></div>
    <div class="console" style="margin-top:12px">
      <div class="bar">执行日志</div>
      <pre id="bfLog">（暂无日志）</pre>
    </div>
  </section>

  <section class="card page" id="panel-advanced" style="display:none">
    <div class="card-head">
      <span class="ico"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg></span>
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
      <label class="field" style="grid-column:1/-1"><span class="t">网络代理 <em>留空=直连；境外 IP 会被服务端拦截，填境内代理如 socks5h://127.0.0.1:1080</em></span><input type="text" id="rt_proxy" placeholder="socks5h://127.0.0.1:1080 或 http://127.0.0.1:7890"></label>
    </div>
  </section>

  </main>

</div>

<div class="modal-mask" id="schoolModal">
  <div class="modal">
    <div class="modal-head">选择学校<button type="button" class="icon-btn" onclick="closeSchoolPicker()">✕</button></div>
    <div class="modal-body">
      <input type="text" id="schoolSearch" placeholder="输入学校名称或 ID 搜索（如：清华大学 / 8848）" oninput="renderSchoolResults()" onkeydown="onSchoolSearchKey(event)">
      <div class="school-meta" id="schoolMeta">正在加载学校列表……</div>
      <div class="school-list" id="schoolList"></div>
    </div>
  </div>
</div>

<div class="modal-mask" id="bfModal">
  <div class="modal" style="width:880px">
    <div class="modal-head">报告预览与确认<button type="button" class="icon-btn" onclick="closeBfModal()">✕</button></div>
    <div class="modal-body">
      <div class="hint" style="margin:0">以下内容将按日期提交到习讯云。可以直接修改正文，确认无误后点击「确认提交」。</div>
      <div id="bfDraftList" style="overflow:auto;max-height:58vh;display:flex;flex-direction:column;gap:12px"></div>
    </div>
    <div style="display:flex;gap:8px;justify-content:flex-end;padding:12px 18px;border-top:1px solid var(--border-2)">
      <button class="btn ghost" onclick="closeBfModal()">取消</button>
      <button class="btn" id="bfConfirmBtn" onclick="confirmBackfillDrafts()">确认提交</button>
    </div>
  </div>
</div>

<div class="modal-mask" id="identityModal">
  <div class="modal" style="width:720px">
    <div class="modal-head">自我身份提示词预览<button type="button" class="icon-btn" onclick="closeIdentityPreview()">✕</button></div>
    <div class="modal-body">
      <div class="hint" style="margin:0">点击「按角色重新生成」会调用已配置的 AI 接口，根据「岗位角色 + 报告总主题」生成身份提示词；可在这里修改后再应用，应用后随每次报告生成注入 AI。</div>
      <textarea id="identityPreviewText" rows="9" style="width:100%;min-height:200px;resize:vertical;padding:10px 12px;border:1px solid var(--border);border-radius:var(--radius-sm);font:inherit;line-height:1.75"></textarea>
    </div>
    <div style="display:flex;gap:8px;justify-content:flex-end;padding:12px 18px;border-top:1px solid var(--border-2)">
      <button class="btn ghost" onclick="closeIdentityPreview()">取消</button>
      <button class="btn" id="identityApplyBtn" onclick="applyIdentityPreview()">使用这份提示词</button>
    </div>
  </div>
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
      <label class="field"><span class="t">执行时间 <em>未填随机窗时生效</em></span><input type="time" class="t-time"></label>
      <label class="field"><span class="t">随机时间段 <em>如 07:00-09:00，留空=固定时间</em></span><input type="text" class="t-window" placeholder="07:00-09:00"></label>
      <label class="field"><span class="t">动作</span><select class="t-action">
        <option value="sign">签到</option>
        <option value="report">报告</option>
      </select></label>
      <label class="field t-month-day-field"><span class="t t-month-day-label">每月执行日 <em>0=不限，-1=月末</em></span><input type="number" class="t-month-day" min="-1" max="31" value="0"></label>
    </div>

    <div class="days t-weekday-field">
      <span class="label t-weekday-label">执行日（不勾选 = 每天）：</span>
      <label class="day-pill"><input type="checkbox" class="t-day" value="1"><span>周一</span></label>
      <label class="day-pill"><input type="checkbox" class="t-day" value="2"><span>周二</span></label>
      <label class="day-pill"><input type="checkbox" class="t-day" value="3"><span>周三</span></label>
      <label class="day-pill"><input type="checkbox" class="t-day" value="4"><span>周四</span></label>
      <label class="day-pill"><input type="checkbox" class="t-day" value="5"><span>周五</span></label>
      <label class="day-pill"><input type="checkbox" class="t-day" value="6"><span>周六</span></label>
      <label class="day-pill"><input type="checkbox" class="t-day" value="7"><span>周日</span></label>
    </div>

    <div class="field-inline t-skip-holidays-wrap" style="margin-top:12px">
      <span>周末及节假日不打卡 <em>按国务院放假安排，调休上班日照常打卡</em></span>
      <label class="switch" title="开启后周末与法定节假日不执行"><input type="checkbox" class="t-skip-holidays" checked><i></i></label>
    </div>

    <div class="panel panel-sign t-sign-fields">
      <p class="panel-title">签到设置 <span class="sync-link" onclick="syncSignTypes()">同步账号类型</span></p>
      <div class="grid">
        <label class="field"><span class="t">签到类型</span><select class="t-sign-type"></select></label>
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
        <label class="field"><span class="t">图片附件路径 <em>可留空</em></span><input type="text" class="t-image"></label>
        <label class="field"><span class="t">内容文件 <em>可留空，填写后跳过 AI</em></span><input type="text" class="t-content-file"></label>
        <div class="field-inline"><span>只生成不提交</span><label class="switch"><input type="checkbox" class="t-dryrun"><i></i></label></div>
        <div class="field-inline" style="grid-column:1/-1"><span>参考历史报告（日报←前几日日报 / 周报←本周日报 / 月报←本月日+周报）</span><label class="switch"><input type="checkbox" class="t-reference"><i></i></label></div>
      </div>
    </div>
  </div>
</template>

<script>
const $ = id => document.getElementById(id);

/* 未登录统一处理：任何接口返回 401 时跳转登录页，避免页面停在空数据状态。 */
const rawFetch = window.fetch.bind(window);
window.fetch = async (url, options) => {
  const res = await rawFetch(url, options);
  if (res.status === 401) { location.replace('/login'); }
  return res;
};

async function logout(){
  try { await rawFetch('/api/logout', { method: 'POST' }); } catch (err) { /* 忽略网络异常 */ }
  location.replace('/login');
}

function toast(text, ok = true){
  const el = $('toast') || (() => { const t = document.createElement('div'); t.id = 'toast'; t.className = 'toast'; document.body.appendChild(t); return t; })();
  el.textContent = text;
  el.className = 'toast show' + (ok ? '' : ' err');
  clearTimeout(el._timer);
  el._timer = setTimeout(() => { el.className = 'toast'; }, 4200);
}

function setOut(text){ $('opOut').textContent = text || '（无输出）'; }

const PANELS = ['account', 'notify', 'schedule', 'backfill', 'actions', 'advanced'];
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
  if (name === 'backfill' && typeof bfPoll === 'function') bfPoll();
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

/* ==================== 学校选择 ==================== */
let SCHOOLS = null;             // [{id,name,province}]
let currentSchool = null;       // 已选择学校 {id,name}
const SCHOOL_LIMIT = 300;       // 单次渲染上限

function updateSchoolHint(){
  const hint = $('schoolPickHint');
  const id = $('acc_school_id').value.trim();
  if (currentSchool && currentSchool.id === id) {
    hint.innerHTML = '当前学校：<b>' + currentSchool.name + '</b>（ID: ' + id + '）';
  } else if (id) {
    hint.textContent = '当前学校 ID：' + id + '（未在列表中校验，点击「选择学校」可搜索确认）';
  } else {
    hint.textContent = '未选择学校：点击「选择学校」搜索，或直接填写学校 ID';
  }
}

function openSchoolPicker(){
  $('schoolModal').classList.add('show');
  const search = $('schoolSearch');
  search.value = '';
  search.focus();
  if (SCHOOLS) { renderSchoolResults(); return; }
  $('schoolMeta').textContent = '正在加载学校列表……';
  $('schoolList').innerHTML = '';
  fetch('/api/schools')
    .then(res => res.json())
    .then(data => {
      if (!data.ok) throw new Error(data.error || '加载失败');
      SCHOOLS = data.schools;
      renderSchoolResults();
    })
    .catch(err => {
      $('schoolMeta').textContent = '学校列表加载失败：' + (err.message || err) + '（仍可直接填写学校 ID）';
    });
}

function closeSchoolPicker(){ $('schoolModal').classList.remove('show'); }

function renderSchoolResults(){
  if (!SCHOOLS) return;
  const keyword = $('schoolSearch').value.trim().toLowerCase();
  const matched = keyword
    ? SCHOOLS.filter(s => s.name.toLowerCase().includes(keyword) || s.id === keyword)
    : SCHOOLS;
  const list = $('schoolList');
  list.innerHTML = '';
  if (keyword) {
    $('schoolMeta').textContent = '找到 ' + matched.length + ' 所学校'
      + (matched.length > SCHOOL_LIMIT ? '，先显示前 ' + SCHOOL_LIMIT + ' 所，可输入更多关键字缩小范围' : '');
  } else {
    $('schoolMeta').textContent = '共 ' + SCHOOLS.length + ' 所学校，输入学校名称关键字开始搜索';
  }
  if (!matched.length) {
    const empty = document.createElement('div');
    empty.className = 'school-empty';
    empty.textContent = '未找到匹配的学校';
    list.appendChild(empty);
    return;
  }
  matched.slice(0, SCHOOL_LIMIT).forEach(s => {
    const item = document.createElement('div');
    item.className = 'school-item';
    const name = document.createElement('span'); name.className = 'sname'; name.textContent = s.name;
    const prov = document.createElement('span'); prov.className = 'sprov'; prov.textContent = s.province || '';
    const sid = document.createElement('span'); sid.className = 'sid'; sid.textContent = 'ID ' + s.id;
    item.append(name, prov, sid);
    item.onclick = () => pickSchool(s);
    list.appendChild(item);
  });
}

function pickSchool(school){
  $('acc_school_id').value = school.id;
  currentSchool = { id: school.id, name: school.name };
  updateSchoolHint();
  closeSchoolPicker();
  toast('已选择学校：' + school.name + '（ID ' + school.id + '）');
}

function onSchoolSearchKey(event){
  if (event.key === 'Enter') {
    const first = document.querySelector('#schoolList .school-item');
    if (first) first.click();
  } else if (event.key === 'Escape') {
    closeSchoolPicker();
  }
}

/* ==================== 签到类型列表 ==================== */
const DEFAULT_SIGN_TYPES = [
  {key:'0',value:'上班'},{key:'1',value:'因公外出'},{key:'2',value:'假期'},{key:'3',value:'请假'},
  {key:'4',value:'轮岗'},{key:'5',value:'回校'},{key:'6',value:'外宿'},{key:'7',value:'在家'},
  {key:'8',value:'下班'},{key:'9',value:'学习'},{key:'10',value:'毕业设计'},{key:'11',value:'院区轮转'},
  {key:'13',value:'集训'},{key:'14',value:'休息'},{key:'16',value:'公休'},
];
let SIGN_TYPES = DEFAULT_SIGN_TYPES.slice();

function fillSignTypeOptions(select, currentValue, currentRemark){
  select.innerHTML = '';
  const items = SIGN_TYPES.slice();
  if (currentValue && !items.some(t => t.value === currentValue)) {
    items.push({ key: currentRemark || '', value: currentValue });
  }
  items.forEach(t => {
    const opt = document.createElement('option');
    opt.value = t.value;
    opt.dataset.key = t.key;
    opt.textContent = t.key !== '' ? t.value + '（remark=' + t.key + '）' : t.value;
    select.appendChild(opt);
  });
  if (currentValue) select.value = currentValue;
}

function refreshAllSignSelects(){
  const selects = document.querySelectorAll('#sign_target_type, #tasks select.t-sign-type');
  selects.forEach(select => {
    const current = select.value;
    const remark = (select.selectedOptions[0] && select.selectedOptions[0].dataset.key) || '';
    fillSignTypeOptions(select, current, remark);
  });
}

async function syncSignTypes(){
  toast('正在从账号同步签到类型……');
  try {
    const res = await fetch('/api/mark-list?refresh=1');
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || '同步失败');
    SIGN_TYPES = data.marks;
    refreshAllSignSelects();
    toast('已同步 ' + SIGN_TYPES.length + ' 个签到类型');
  } catch (err) {
    toast('同步失败：' + (err.message || err), false);
  }
}

async function loadSignTypes(){
  try {
    const res = await fetch('/api/mark-list');
    const data = await res.json();
    if (data.ok && Array.isArray(data.marks) && data.marks.length) {
      SIGN_TYPES = data.marks;
      refreshAllSignSelects();
    }
  } catch (err) { /* 静默失败：保持内置类型列表 */ }
}

/* ==================== 表单 ==================== */
/* ---------- 自我身份提示词：按岗位角色自动生成，用户可改 ---------- */
let IDENTITY_AUTO_VALUE = '';

function buildIdentityPrompt(role, theme){
  const roleText = (role || '').trim();
  if (!roleText) return '';
  const themeText = (theme || '').trim();
  let text = '我是一名' + roleText + '，目前正在企业进行实习。';
  text += '我熟悉本岗位的日常工作流程与基本规范，能够独立完成带教老师安排的基础任务，'
        + '并在沟通协作、时间管理和细节把控上持续改进。';
  if (themeText) text += '我的实习主题是：' + themeText + '。';
  text += '撰写实习报告时，请始终以该岗位实习生的第一人称视角，围绕我的实际工作内容、'
        + '收获与问题展开，避免通用套话，不要脱离我的身份和主题。';
  return text;
}

function syncIdentityFromRole(force){
  const roleEl = $('rep_role');
  const identityEl = $('rep_identity');
  if (!roleEl || !identityEl) return;
  if (!roleEl.value.trim()) return;
  const current = identityEl.value.trim();
  const generated = buildIdentityPrompt(roleEl.value, $('rep_theme').value);
  // 用户手动改过身份提示词时，输入角色不再自动覆盖，除非点「按角色重新生成」。
  if (!force && current && current !== IDENTITY_AUTO_VALUE.trim()) return;
  identityEl.value = generated;
  IDENTITY_AUTO_VALUE = generated;
}

async function openIdentityPreview(){
  const roleEl = $('rep_role');
  if (!roleEl || !roleEl.value.trim()) {
    toast('请先填写岗位角色', false);
    if (roleEl) roleEl.focus();
    return;
  }
  const modal = $('identityModal');
  const preview = $('identityPreviewText');
  const applyBtn = $('identityApplyBtn');
  const theme = $('rep_theme').value;
  modal.classList.add('show');
  preview.disabled = true;
  if (applyBtn) applyBtn.disabled = true;
  preview.value = '正在调用 AI 生成身份提示词，请稍候……';
  try {
    const res = await fetch('/api/report/identity', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ role: roleEl.value, theme: theme })
    });
    const data = await res.json();
    if (data.ok && data.identity) {
      preview.value = data.identity;
    } else {
      // AI 不可用时退回本地模板，仍然让用户可以修改后使用。
      preview.value = buildIdentityPrompt(roleEl.value, theme);
      toast(data.error || 'AI 生成失败，已填入本地模板', false);
    }
  } catch (err) {
    preview.value = buildIdentityPrompt(roleEl.value, theme);
    toast('AI 生成失败: ' + err, false);
  } finally {
    preview.disabled = false;
    if (applyBtn) applyBtn.disabled = false;
    preview.focus();
  }
}

function closeIdentityPreview(){
  $('identityModal').classList.remove('show');
}

function applyIdentityPreview(){
  const text = $('identityPreviewText').value.trim();
  if (!text) { toast('身份提示词不能为空', false); return; }
  $('rep_identity').value = text;
  // 记录本次自动生成的基准值：内容与基准一致时，改角色仍会自动跟随。
  IDENTITY_AUTO_VALUE = buildIdentityPrompt($('rep_role').value, $('rep_theme').value);
  closeIdentityPreview();
  toast('已应用身份提示词，记得点「保存配置」');
}

function syncWeekendOptions(){
  const skipEl = $('rep_skip_weekend');
  const reportWrap = $('wrap_weekend_report');
  const themeWrap = $('wrap_weekend_theme');
  if (!skipEl) return;
  const skipWeekend = skipEl.checked;
  if (reportWrap) reportWrap.style.display = skipWeekend ? '' : 'none';
  const weekendReport = skipWeekend && $('rep_weekend_report').checked;
  if (themeWrap) themeWrap.style.display = weekendReport ? '' : 'none';
  if (!skipWeekend) $('rep_weekend_report').checked = false;
}

function applyConfigToForm(cfg){
  $('configPath').textContent = '配置文件: ' + cfg.path;
  const map = {
    acc_school_id: cfg.account.school_id, acc_account: cfg.account.account,
    acc_password: cfg.account.password, acc_address: cfg.account.address,
    acc_address_name: cfg.account.address_name, acc_longitude: cfg.account.longitude,
    acc_latitude: cfg.account.latitude,
    ntf_push_url: cfg.notification.push_url, ntf_device_key: cfg.notification.device_key,
    ntf_group: cfg.notification.group,
    rep_api_key: cfg.report.api_key, rep_model: cfg.report.model,
    rep_base_url: cfg.report.base_url,
    rep_role: cfg.report.role, rep_identity: cfg.report.identity,
    rep_theme: cfg.report.theme, rep_theme_day: cfg.report.theme_day,
    rep_internship_start: cfg.report.internship_start,
    rep_theme_week: cfg.report.theme_week, rep_theme_month: cfg.report.theme_month,
    rep_weekend_theme: cfg.report.weekend_theme,
    api_app_version: cfg.api.app_version, api_platform: cfg.api.platform,
    api_system_version: cfg.api.system_version, api_device_model: cfg.api.device_model,
    api_uuid: cfg.api.uuid, api_registration_id: cfg.api.registration_id,
    api_user_agent: cfg.api.user_agent, api_tls_impersonate: cfg.api.tls_impersonate,
    rt_proxy: cfg.runtime && cfg.runtime.proxy,
  };
  for (const [id, value] of Object.entries(map)) {
    if ($(id)) $(id).value = value ?? '';
  }
  // 身份提示词：记住"自动生成"的基准值；若配置里为空则按角色补一份，用户保存前还能改。
  IDENTITY_AUTO_VALUE = buildIdentityPrompt(cfg.report.role, cfg.report.theme);
  if (!$('rep_identity').value.trim() && $('rep_role').value.trim()) {
    $('rep_identity').value = IDENTITY_AUTO_VALUE;
  }
  $('ntf_enabled').checked = !!cfg.notification.enabled;
  $('ntf_force_push').checked = !!cfg.notification.force_push;
  $('rep_skip_weekend').checked = !!cfg.report.skip_weekend;
  $('rep_weekend_report').checked = !!cfg.report.weekend_report;
  syncWeekendOptions();
  $('acc_coord_jitter').checked = !!cfg.account.coordinate_jitter;
  $('sch_enabled').checked = !!cfg.schedule.enabled;
  $('sch_catchup').value = cfg.schedule.catch_up_minutes ?? 30;

  currentSchool = (cfg.account.school_id && cfg.account.school_name)
    ? { id: cfg.account.school_id.trim(), name: cfg.account.school_name.trim() }
    : null;
  updateSchoolHint();
  fillSignTypeOptions($('sign_target_type'), cfg.sign.target_type, cfg.sign.remark);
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
    empty.textContent = '暂无任务，点击「+ 添加任务」开始配置。';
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
  q('.t-window').value = task.window || '';
  q('.t-month-day').value = task.month_day ?? 0;
  q('.t-action').value = task.action || 'sign';
  q('.t-enabled').checked = task.enabled !== false;
  fillSignTypeOptions(q('.t-sign-type'), task.sign_type || '', task.remark || '');
  q('.t-business').value = task.business_type || 'day';
  q('.t-theme').value = task.theme || '';
  q('.t-role').value = task.role || '';
  q('.t-image').value = task.image || '';
  q('.t-content-file').value = task.content_file || '';
  q('.t-dryrun').checked = !!task.dry_run;
  q('.t-reference').checked = !!task.reference_history;
  q('.t-skip-holidays').checked = task.skip_holidays !== false;
  const days = new Set((task.weekday || []).map(String));
  node.querySelectorAll('.t-day').forEach(cb => { cb.checked = days.has(cb.value); });

  // 周报只允许选一天：勾选某天时自动取消其他天。
  const dayBoxes = Array.from(node.querySelectorAll('.t-day'));
  dayBoxes.forEach(cb => {
    cb.addEventListener('change', () => {
      const isWeekly = q('.t-action').value === 'report' && q('.t-business').value === 'week';
      if (isWeekly && cb.checked) {
        dayBoxes.forEach(other => { if (other !== cb) other.checked = false; });
      }
    });
  });

  const toggle = () => {
    const action = q('.t-action').value;
    const isSign = action === 'sign';
    const business = q('.t-business').value;
    const isMonthly = !isSign && business === 'month';
    q('.t-sign-fields').style.display = isSign ? '' : 'none';
    q('.t-report-fields').style.display = isSign ? 'none' : '';
    // 报告任务不使用「周末及节假日不打卡」：报告按周/按月选择执行日。
    q('.t-skip-holidays-wrap').style.display = isSign ? '' : 'none';
    // 日报/周报按星期选择；月报按每月几号。
    q('.t-weekday-field').style.display = isMonthly ? 'none' : '';
    q('.t-month-day-field').style.display = isSign || isMonthly ? '' : 'none';
    const weekdayLabel = q('.t-weekday-label');
    if (isSign) {
      weekdayLabel.textContent = '执行日（不勾选 = 每天）：';
    } else if (business === 'week') {
      weekdayLabel.textContent = '每周哪一天生成（单选，不勾选默认周五）：';
    } else {
      weekdayLabel.textContent = '每周哪几天生成（不勾选 = 每天）：';
    }
    const monthDayLabel = q('.t-month-day-label');
    if (monthDayLabel) {
      monthDayLabel.textContent = isMonthly ? '每月几号执行（-1=月末）' : '每月执行日（0=不限，-1=月末）';
    }
    if (!isSign && business === 'week') {
      // 周报只能选一天：没有勾选时默认周五，多选时只保留第一个。
      const checked = Array.from(node.querySelectorAll('.t-day:checked'));
      if (checked.length === 0) {
        const friday = node.querySelector('.t-day[value="5"]');
        if (friday) friday.checked = true;
      } else if (checked.length > 1) {
        checked.slice(1).forEach(cb => { cb.checked = false; });
      }
    }
    if (isMonthly) {
      node.querySelectorAll('.t-day').forEach(cb => { cb.checked = false; });
    }
    if (!isSign) {
      q('.t-skip-holidays').checked = false;
    }
    badge.textContent = isSign ? '签到' : '报告';
    badge.className = 'task-badge ' + (isSign ? 'badge-sign' : 'badge-report');
  };
  q('.t-action').addEventListener('change', toggle);
  q('.t-business').addEventListener('change', toggle);
  toggle();
  return node;
}

function addTask(){
  const container = $('tasks');
  const empty = container.querySelector('.empty');
  if (empty) empty.remove();
  container.appendChild(buildTaskCard({time:'22:00', action:'report', business_type:'day', skip_holidays:false}));
  updateTaskCount();
}

function collectTasks(){
  return Array.from(document.querySelectorAll('#tasks .task')).map(node => {
    const q = sel => node.querySelector(sel);
    const signSelect = q('.t-sign-type');
    const action = q('.t-action').value;
    const isSign = action === 'sign';
    const business = q('.t-business').value;
    const isMonthly = !isSign && business === 'month';
    const selectedDays = Array.from(node.querySelectorAll('.t-day:checked')).map(cb => parseInt(cb.value, 10));
    const weekday = isMonthly
      ? []
      : (business === 'week' && selectedDays.length > 1 ? [selectedDays[0]] : selectedDays);
    return {
      name: q('.t-name').value.trim(),
      enabled: q('.t-enabled').checked,
      // 报告任务不参与周末/节假日跳过，统一写 false。
      skip_holidays: isSign ? q('.t-skip-holidays').checked : false,
      time: q('.t-time').value || '07:00',
      window: q('.t-window').value.trim(),
      // 月报按「每月几号」执行，不使用星期；日报按星期，周报只取一天。
      weekday,
      month_day: isSign || isMonthly ? parseInt(q('.t-month-day').value || '0', 10) : 0,
      action,
      sign_type: signSelect.value.trim(),
      remark: ((signSelect.selectedOptions[0] && signSelect.selectedOptions[0].dataset.key) || '').trim(),
      business_type: q('.t-business').value,
      role: q('.t-role').value.trim(),
      theme: q('.t-theme').value.trim(),
      image: q('.t-image').value.trim(),
      content_file: q('.t-content-file').value.trim(),
      dry_run: q('.t-dryrun').checked,
      reference_history: q('.t-reference').checked,
    };
  }).filter(task => task.name || task.sign_type || task.theme);
}

function collectConfig(){
  const signSelect = $('sign_target_type');
  const schoolId = $('acc_school_id').value.trim();
  return {
    account: {
      school_name: (currentSchool && currentSchool.id === schoolId) ? currentSchool.name : '',
      school_id: schoolId, account: $('acc_account').value,
      password: $('acc_password').value, address: $('acc_address').value,
      address_name: $('acc_address_name').value, longitude: $('acc_longitude').value,
      latitude: $('acc_latitude').value,
      coordinate_jitter: $('acc_coord_jitter').checked,
    },
    sign: {
      target_type: signSelect.value.trim(),
      remark: ((signSelect.selectedOptions[0] && signSelect.selectedOptions[0].dataset.key) || '').trim(),
    },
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
    runtime: {
      proxy: $('rt_proxy').value.trim(),
    },
    report: {
      base_url: $('rep_base_url').value,
      api_key: $('rep_api_key').value, model: $('rep_model').value,
      role: $('rep_role').value,
      identity: $('rep_identity').value,
      theme: $('rep_theme').value,
      internship_start: $('rep_internship_start').value,
      theme_day: $('rep_theme_day').value, theme_week: $('rep_theme_week').value,
      theme_month: $('rep_theme_month').value,
      skip_weekend: $('rep_skip_weekend').checked,
      weekend_report: $('rep_weekend_report').checked,
      weekend_theme: $('rep_weekend_theme').value,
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

/* ==================== 报告补写 ==================== */
const BF_TYPES = [['day', '日报'], ['week', '周报'], ['month', '月报']];
let BF_TIMER = null;
let BF_DRAFTS = null;
let BF_DISMISSED = 0;

function bfEscape(text){
  return String(text == null ? '' : text).replace(/[&<>"']/g, c => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]
  ));
}

function bfSelectedItems(){
  return Array.from(document.querySelectorAll('.bf-item:checked')).map(el => ({
    type: el.dataset.type,
    start: el.dataset.start,
    end: el.dataset.end,
    label: el.dataset.label
  }));
}

function bfUpdateSelection(){
  const count = bfSelectedItems().length;
  const btn = $('bfPreviewBtn');
  if (btn) {
    btn.disabled = count === 0;
    btn.textContent = '生成预览（' + count + ' 篇）';
  }
}

function bfSelectAll(checked){
  document.querySelectorAll('.bf-item').forEach(el => { el.checked = checked; });
  bfUpdateSelection();
}

function bfRenderStats(scan){
  const stats = $('bfStats');
  const lists = $('bfLists');
  if (!scan) { stats.innerHTML = ''; lists.innerHTML = ''; return; }
  const counts = scan.counts || {};
  const submitted = scan.submitted || {};
  stats.innerHTML = BF_TYPES.map(([key, label]) => {
    const missing = counts[key] || 0;
    const done = submitted[key] || 0;
    return '<div class="field" style="border:1px solid var(--border-2);border-radius:8px;padding:14px">'
      + '<div class="t">' + label + '缺失</div>'
      + '<div style="font-size:30px;font-weight:600;line-height:1.2">' + missing
      + '<span style="font-size:13px;font-weight:400;color:var(--text-3)"> 篇待补</span></div>'
      + '<div class="hint" style="margin-top:4px">已提交 ' + done + ' 篇</div>'
      + '</div>';
  }).join('');
  lists.innerHTML = BF_TYPES.map(([key, label]) => {
    const items = (scan.items || {})[key] || [];
    const pills = items.length
      ? items.map(it => '<label class="day-pill" style="margin:3px 4px 0 0" title="勾选后可生成预览">'
          + '<input type="checkbox" class="bf-item" data-type="' + key + '" data-start="' + it.start
          + '" data-end="' + it.end + '" data-label="' + bfEscape(it.label) + '" onchange="bfUpdateSelection()">'
          + '<span>' + bfEscape(it.label) + '</span></label>').join('')
      : '<span class="hint">没有缺失</span>';
    return '<div style="border:1px solid var(--border-2);border-radius:8px;padding:12px;max-height:340px;overflow:auto">'
      + '<div style="font-weight:600;margin-bottom:8px">' + label + '缺失（' + items.length + '）</div>'
      + pills + '</div>';
  }).join('');
  const covered = scan.covered || {};
  const weekList = covered.week || [];
  const monthList = covered.month || [];
  const parts = [];
  if (weekList.length) parts.push('<b>周报</b> ' + weekList.join('、'));
  if (monthList.length) parts.push('<b>月报</b> ' + monthList.join('、'));
  const coveredEl = $('bfCovered');
  if (coveredEl) {
    coveredEl.innerHTML = parts.length
      ? ('已提交周期：' + parts.join('；'))
      : '已提交周期：（暂无）';
  }
  bfUpdateSelection();
}

function bfLog(text){ $('bfLog').textContent = text || '（暂无日志）'; }

function bfSummaryText(summary){
  if (!summary) return '';
  const lines = [];
  lines.push('总数 ' + (summary.total || 0) + ' | 成功 ' + (summary.success || 0)
    + ' | 失败 ' + (summary.failed || 0) + ' | 跳过 ' + (summary.skipped || 0));
  (summary.details || []).forEach(item => {
    lines.push((item.ok ? '[OK] ' : '[FAIL] ') + item.label + ' ' + (item.message || ''));
  });
  return lines.join('\n');
}

function bfApplyJob(job){
  if (!job) return false;
  const busy = ['scanning', 'previewing', 'submitting', 'running'].indexOf(job.phase) >= 0;
  const scanBtn = $('bfScanBtn');
  if (scanBtn) scanBtn.disabled = busy;
  const previewBtn = $('bfPreviewBtn');
  if (previewBtn) previewBtn.disabled = busy || bfSelectedItems().length === 0;
  const pct = job.total ? Math.round(job.done / job.total * 100) : 0;
  const suffix = job.total ? '（' + job.done + '/' + job.total + '，' + pct + '%）' : '';
  const parts = [job.message || ''];
  if (suffix) parts.push(suffix);
  if (job.started_at) parts.push('开始于 ' + job.started_at);
  $('bfProgress').textContent = parts.filter(Boolean).join(' ');
  if (job.scan) bfRenderStats(job.scan);
  if (job.phase === 'error') bfLog('执行失败: ' + (job.error || '未知错误'));
  else if (job.summary) bfLog(bfSummaryText(job.summary));
  else if (job.phase === 'done' && !job.draft_count) bfLog(job.message || '');
  const reopen = $('bfReopenBtn');
  if (reopen) reopen.style.display = job.draft_count > 0 ? '' : 'none';
  if (job.phase === 'done' && job.draft_count > 0 && !BF_DRAFTS && job.draft_count !== BF_DISMISSED) {
    bfLoadDraftsAndShow();
  }
  return busy;
}

async function bfPoll(){
  try {
    const res = await fetch('/api/backfill/status');
    const data = await res.json();
    const busy = data.ok ? bfApplyJob(data.job) : false;
    if (!busy && BF_TIMER) { clearInterval(BF_TIMER); BF_TIMER = null; }
  } catch (err) { /* 网络抖动时继续轮询 */ }
}

function bfStartPolling(){
  bfPoll();
  if (!BF_TIMER) BF_TIMER = setInterval(bfPoll, 2000);
}

async function startBackfillScan(){
  try {
    const res = await fetch('/api/backfill/scan', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    const data = await res.json();
    if (!data.ok) { toast(data.message || '启动失败', false); return; }
    toast('开始扫描缺失报告');
    bfLog('正在登录并读取报告列表与签到记录……');
    bfStartPolling();
  } catch (err) { toast('启动失败: ' + err, false); }
}

async function startBackfillPreview(){
  const items = bfSelectedItems();
  if (!items.length) { toast('请先勾选要补写的日期', false); return; }
  BF_DISMISSED = 0;
  try {
    const res = await fetch('/api/backfill/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items })
    });
    const data = await res.json();
    if (!data.ok) { toast(data.message || '启动失败', false); return; }
    toast('正在生成 ' + items.length + ' 篇报告内容');
    bfLog('正在生成报告内容，完成后会弹出预览……');
    bfStartPolling();
  } catch (err) { toast('启动失败: ' + err, false); }
}

/* ---------- 手动指定周期（可重写已有报告） ---------- */
function bfParseDate(text){
  const parts = String(text || '').split('-').map(Number);
  return new Date(parts[0], parts[1] - 1, parts[2]);
}

function bfFormatDate(d){
  const pad = n => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
}

function bfWeekStart(d){
  const copy = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const offset = (copy.getDay() + 6) % 7;
  copy.setDate(copy.getDate() - offset);
  return copy;
}

function bfBuildManualItems(type, startText, endText){
  const start = bfParseDate(startText);
  const end = endText ? bfParseDate(endText) : start;
  const items = [];
  if (type === 'day') {
    for (let d = new Date(start); d <= end; d.setDate(d.getDate() + 1)) {
      const s = bfFormatDate(d);
      items.push({ type: 'day', start: s, end: s, label: s });
    }
  } else if (type === 'week') {
    for (let d = bfWeekStart(start); d <= end; d.setDate(d.getDate() + 7)) {
      const ws = bfFormatDate(d);
      const we = bfFormatDate(new Date(d.getFullYear(), d.getMonth(), d.getDate() + 6));
      items.push({ type: 'week', start: ws, end: we, label: ws + ' ~ ' + we });
    }
  } else {
    let d = new Date(start.getFullYear(), start.getMonth(), 1);
    while (d <= end) {
      const ms = bfFormatDate(d);
      const me = bfFormatDate(new Date(d.getFullYear(), d.getMonth() + 1, 0));
      items.push({ type: 'month', start: ms, end: me, label: ms.slice(0, 7) });
      d = new Date(d.getFullYear(), d.getMonth() + 1, 1);
    }
  }
  return items;
}

async function startManualBackfill(){
  const type = $('bfManualType').value;
  const start = $('bfManualStart').value;
  const end = $('bfManualEnd').value;
  if (!start) { toast('请选择开始日期', false); return; }
  if (end && end < start) { toast('结束日期不能早于开始日期', false); return; }
  const items = bfBuildManualItems(type, start, end);
  if (!items.length) { toast('没有可生成的时间段', false); return; }
  BF_DISMISSED = 0;
  try {
    const res = await fetch('/api/backfill/preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items })
    });
    const data = await res.json();
    if (!data.ok) { toast(data.message || '启动失败', false); return; }
    toast('正在生成 ' + items.length + ' 篇预览');
    bfLog('正在生成手动指定周期的报告内容，完成后会弹出预览……');
    bfStartPolling();
  } catch (err) { toast('启动失败: ' + err, false); }
}

async function bfLoadDraftsAndShow(){
  try {
    const res = await fetch('/api/backfill/drafts');
    const data = await res.json();
    if (!data.ok || !data.drafts || !data.drafts.length) return;
    BF_DRAFTS = data.drafts;
    bfRenderDrafts(data.drafts);
    $('bfModal').classList.add('show');
    bfLog('已生成 ' + data.drafts.length + ' 篇报告，等待确认提交。');
  } catch (err) { toast('读取预览失败: ' + err, false); }
}

function bfRenderDrafts(drafts){
  $('bfDraftList').innerHTML = drafts.map((draft, index) => {
    const sections = (draft.sections || []).map((section, sIndex) => (
      '<label class="field" style="margin-top:8px">'
      + '<span class="t">' + bfEscape(section.title) + '</span>'
      + '<textarea class="bf-draft-text" data-draft="' + index + '" data-section="' + sIndex
      + '" rows="3" style="width:100%;resize:vertical;padding:8px;border:1px solid var(--border);border-radius:6px;font:inherit">'
      + bfEscape(section.content) + '</textarea>'
      + '</label>'
    )).join('');
    const sourceLabel = draft.source === 'ai' ? 'AI 生成' : '模板生成';
    return '<div style="border:1px solid var(--border-2);border-radius:8px;padding:12px">'
      + '<div style="display:flex;justify-content:space-between;align-items:center">'
      + '<b>' + bfEscape(draft.type_label || draft.type) + ' · ' + bfEscape(draft.label) + '</b>'
      + '<span class="chip">' + sourceLabel + '</span></div>'
      + sections + '</div>';
  }).join('');
  $('bfConfirmBtn').textContent = '确认提交（' + drafts.length + ' 篇）';
}

function closeBfModal(){
  if (BF_DRAFTS) BF_DISMISSED = BF_DRAFTS.length;
  $('bfModal').classList.remove('show');
  BF_DRAFTS = null;
  $('bfDraftList').innerHTML = '';
}

async function confirmBackfillDrafts(){
  if (!BF_DRAFTS) return;
  const drafts = BF_DRAFTS.map((draft, index) => {
    const sections = (draft.sections || []).map((section, sIndex) => {
      const el = document.querySelector('.bf-draft-text[data-draft="' + index + '"][data-section="' + sIndex + '"]');
      return { ...section, content: el ? el.value : section.content };
    });
    return { ...draft, sections };
  });
  const btn = $('bfConfirmBtn');
  btn.disabled = true;
  btn.textContent = '提交中…';
  try {
    const res = await fetch('/api/backfill/submit', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ drafts })
    });
    const data = await res.json();
    if (!data.ok) { toast(data.message || '提交失败', false); return; }
    toast('开始提交 ' + drafts.length + ' 篇报告');
    closeBfModal();
    bfLog('正在提交报告……');
    bfStartPolling();
  } catch (err) {
    toast('提交失败: ' + err, false);
  } finally {
    btn.disabled = false;
    btn.textContent = '确认提交';
  }
}

async function stopBackfill(){
  try {
    const res = await fetch('/api/backfill/stop', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
    const data = await res.json();
    toast(data.message || (data.ok ? '已请求停止' : '当前没有任务'), data.ok);
  } catch (err) { toast('请求失败: ' + err, false); }
}

/* 初始化 */
$('schoolModal').addEventListener('click', e => { if (e.target === e.currentTarget) closeSchoolPicker(); });
$('bfModal').addEventListener('click', e => { if (e.target === e.currentTarget) closeBfModal(); });
$('identityModal').addEventListener('click', e => { if (e.target === e.currentTarget) closeIdentityPreview(); });
$('acc_school_id').addEventListener('input', updateSchoolHint);
loadConfig();
switchPanel('account');
loadSignTypes();
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# 登录页
# ---------------------------------------------------------------------------
# 独立于主页面，不依赖主页面脚本；登录成功后跳回首页。
LOGIN_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>登录 · 习讯云管理台</title>
<style>
  :root{
    --primary:#1677ff; --primary-hover:#4096ff; --primary-active:#0958d9;
    --error:#ff4d4f; --text:#1f2329; --text-2:#4e5969; --text-3:#86909c;
    --border:#d9d9d9; --bg:#f5f7fa; --card:#ffffff; --radius:8px;
  }
  *{box-sizing:border-box}
  html,body{height:100%}
  body{
    margin:0;display:grid;place-items:center;background:var(--bg);color:var(--text);
    font:14px/1.5715 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Hiragino Sans GB","Microsoft YaHei",sans-serif;
    -webkit-font-smoothing:antialiased;padding:24px;
  }
  .login-card{
    width:100%;max-width:360px;background:var(--card);border:1px solid #f0f0f0;
    border-radius:var(--radius);padding:32px 28px 26px;box-shadow:0 4px 20px rgba(0,0,0,.05);
  }
  .brand{display:flex;align-items:center;gap:10px;margin-bottom:6px}
  .logo{
    width:34px;height:34px;border-radius:6px;display:grid;place-items:center;
    color:#fff;font-size:16px;font-weight:600;background:var(--primary);flex:none;
  }
  .brand h1{margin:0;font-size:16px;font-weight:600}
  .sub{margin:0 0 22px;color:var(--text-3);font-size:12.5px}
  label{display:block;font-size:13px;color:var(--text-2);margin-bottom:6px}
  input[type=password]{
    width:100%;height:36px;padding:0 11px;font-size:14px;color:var(--text);
    border:1px solid var(--border);border-radius:6px;outline:none;
    transition:border-color .15s,box-shadow .15s;font-family:inherit;
  }
  input[type=password]:focus{border-color:var(--primary);box-shadow:0 0 0 2px rgba(22,119,255,.1)}
  .btn{
    width:100%;height:36px;margin-top:18px;border:1px solid transparent;border-radius:6px;
    background:var(--primary);color:#fff;font-size:14px;font-family:inherit;cursor:pointer;
    transition:background .15s;
  }
  .btn:hover{background:var(--primary-hover)}
  .btn:active{background:var(--primary-active)}
  .btn:disabled{opacity:.6;cursor:not-allowed}
  .err{
    display:none;margin-top:12px;padding:8px 10px;border-radius:6px;
    background:#fff2f0;border:1px solid #ffccc7;color:var(--error);font-size:12.5px;
  }
  .err.show{display:block}
  .tip{margin-top:18px;color:var(--text-3);font-size:12px;line-height:1.6}
  .tip code{background:#f2f3f5;border-radius:4px;padding:1px 5px;font-size:11.5px}
</style>
</head>
<body>
<form class="login-card" id="loginForm" autocomplete="off">
  <div class="brand">
    <span class="logo">习</span>
    <h1>习讯云管理台</h1>
  </div>
  <p class="sub">请输入访问密码后继续</p>
  <label for="password">访问密码</label>
  <input type="password" id="password" name="password" autofocus autocomplete="current-password" placeholder="请输入密码">
  <button class="btn" id="loginBtn" type="submit">登录</button>
  <div class="err" id="errBox"></div>
  <div class="tip">默认密码为 <code>admin</code>；可通过启动参数 <code>--password</code>、环境变量 <code>XIXUNYUN_WEBUI_PASSWORD</code> 或配置文件的 <code>webui.password</code> 修改。</div>
</form>
<script>
const form = document.getElementById('loginForm');
const pwd = document.getElementById('password');
const btn = document.getElementById('loginBtn');
const errBox = document.getElementById('errBox');

function showError(text){
  errBox.textContent = text;
  errBox.classList.add('show');
}

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  errBox.classList.remove('show');
  const value = pwd.value;
  if (!value) { showError('请输入密码'); return; }
  btn.disabled = true;
  btn.textContent = '登录中…';
  try {
    const res = await fetch('/api/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password: value }),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.ok) {
      location.replace('/');
      return;
    }
    showError(data.error || '密码错误');
    pwd.select();
  } catch (err) {
    showError('请求失败: ' + err);
  } finally {
    btn.disabled = false;
    btn.textContent = '登录';
  }
});
</script>
</body>
</html>
"""
