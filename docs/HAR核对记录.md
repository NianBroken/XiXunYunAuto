# HAR 核对与修复记录

本记录说明 `ProxyPin10-7_21_04_55.har`（2026-10-07 抓包，iOS 客户端 4.6.76）与代码的逐项核对结果，
以及本次按 HAR 事实完成的全部修改。同时对多个开源参考项目做了交叉验证。

## 一、HAR 关键条目

| 序号 | 请求 | 说明 |
| ---- | ---- | ---- |
| #19 | `POST https://api.xixunyun.com/login/api?platform=1&from=app&school_id=2186&version=4.6.76` | 账号登录 |
| #47/#69 | `GET https://api.xixunyun.com/signin40/homepage?...&entrance_year=2024&graduate_year=2027&month_date=2026-10` | 签到主页查询 |
| #68 | `POST https://api.xixunyun.com/signin_rsa?...&token=...` | 发起签到（核心） |
| #22 | `PUT https://api.xixunyun.com/login/jpushkey...` | 推送注册（本项目不依赖） |
| #14/#46 | `GET .../DeviceVersion/getDeviceVersion...` | 版本检查（本项目不依赖） |

响应体在 HAR 中未落盘（size=0），核对以**请求侧事实**为准；响应侧结构由多个开源参考项目交叉验证。

## 二、逐项核对与修改对照

| 项目 | HAR 真实请求 | 原代码 | 处理结果 |
| ---- | ---- | ---- | ---- |
| User-Agent | `saas/4.6.76 (iPhone; iOS 27.0; Scale/3.00)` | Android WebView UA | 改为按 `api.app_version` + `api.system_version` 自动拼接，可用 `api.user_agent` 覆盖 |
| 登录查询参数 | `platform=1&from=app&school_id=2186&version=4.6.76` | 仅 `version` | 补齐全部参数 |
| 登录表单 | `account/app_id/app_version/from/model/password/platform/registration_id/request_source/school_id/system/uuid/version` | 仅 `account/password/school_id/request_source` | 按 HAR 逐字段补齐；`uuid`、`registration_id` 已按 HAR 固定填写，留空时也会生成一次并持久化，不再每次随机 |
| 登录版本号 | `4.6.76` | 按年份推导得 `5.2.0` | 默认改为 HAR 验证过的 `4.6.76`，支持配置覆盖；填 `auto` 才走年份推导 |
| 签到主页查询 | `platform/school_id/from/token/version/entrance_year=2024/graduate_year=2027/month_date=2026-10` | 仅 `token` | 补齐全部参数；`entrance_year`/`graduate_year` 取自登录响应，缺失回退 `0` |
| `month_date` 格式 | `2026-10`（月份无前导零） | 未发送 | 新增 `current_month_text()`，格式 `YYYY-M` |
| signin_rsa 查询参数 | `platform/school_id/from/token/version` | 未发送（token 原在表单里） | 补齐 |
| signin_rsa 表单 | `address/address_name/change_sign_resource/city/from/latitude/longitude/origin_latitude/origin_longitude/platform/province/remark/school_id/sign_type/token/version` | `token/address/address_name/longitude/latitude/remark` | 逐字段补齐；新增省市提取与坐标明文格式化 |
| 经纬度加密 | 128 字节 RSA 密文（Base64 172 字符） | 公钥 + PKCS#1 v1.5 | 核对通过：与 `xixunyunsign`、`xixunyun-b`、`xixunyun-sign` 三个独立项目共用同一公钥 |
| `remark` 取值 | 抓包为 `8` | 由 `mark_list` 的 `key` 动态匹配 | 保留动态匹配,新增 `sign.remark` 手动指定兜底;实测学校 2186 的 mark_list: **0=上班、8=下班**、2=假期、3=请假、14=休息 |
| `sign_type` | `0` | 未发送 | 固定发送 `0`（对齐 HAR） |
| TLS 指纹 | iOS 客户端（NSURLSession） | `chrome124` | 默认改为 `safari_ios`，可用 `api.tls_impersonate` 覆盖 |

## 三、其他修复与优化

1. **本地运行支持**（`config/loader.py`）：
   原逻辑只有 GitHub Actions 环境才读取字段级环境变量，本地运行只能手改 JSON。
   现在本地与 Actions 统一支持「JSON → 整包 Secret JSON（仅 Actions）→ 环境变量」三级补值。
2. **重试日志 bug**（`core/retry.py`）：日志中硬编码“已达到最大执行次数 3 次”，
   与配置不符，已改为使用实际配置值。
3. **`signin40/homepage` 解析增强**（`main.py`）：缺少 `mark_list` 或匹配不到类型时，
   错误信息会提示可用类型与 `sign.remark` 兜底方式，不再直接中断。
4. **新增本地工具**：
   - `query_status.py`：只登录并查询签到状态，不发起签到，用于核对账号/类型映射/资源信息；
   - `ai_report.py`：AI 实习报告（周报/月报）生成与提交（见下文）；
   - `run_local.bat`：Windows 一键本地运行。

## 四、参考项目交叉验证

| 项目 | 语言 | 借鉴结论 |
| ---- | ---- | ---- |
| [Turris-Babel/xixunyunsign](https://github.com/Turris-Babel/xixunyunsign) | Go | 同公钥；`province/city` 提取；`change_sign_resource`/`comment` 字段；AI 报告全流程 |
| [lanzeweie/xixunyun-b](https://github.com/lanzeweie/xixunyun-b) | Python | `month_date` 无前导零；`remark` 0=上班/2=放假；`sign_resources_info` 字段路径 |
| [Womsxd/xixunyun-sign](https://github.com/Womsxd/xixunyun-sign) | Python | 同公钥；坐标可追加随机尾数后再加密（防雷同，本项目未启用，可按需加） |
| [NianBroken/XiXunYunAuto](https://github.com/NianBroken/XiXunYunAuto) | Python | 本仓库原始版本 |

> 注意：多个项目中出现过 `platform=android` 与 `platform=2` 的写法差异。
> 本项目按 HAR（iOS）默认 `platform=1`，如遇安卓端限制可通过 `api.platform` 切换实测。

## 附：账号实测验证（2026-10-07）

使用按 HAR 填写的 `config/config.json` 运行 `query_status.py`（只读，不发起签到）：

- 登录成功：账号 `240105252`（学校 2186，班级 24托育2），连续签到 38 天；
- 当日已签到：最近一条签到记录为 `2026-10-07 21:04:35`，与 HAR 抓包时间完全对应，
  说明 HAR 中 `remark=8`（下班）的签到请求已成功；
- `mid_sign_*` 签到资源：`山东省临沂市莒南县…G9区`（118.854597 / 35.177217），
  可作为地址留空时的自动兜底值。

## 五、AI 报告（周报/月报）流程来源

从 `xixunyunsign` 的 `experimental` 命令移植为 Python 版 `ai_report.py`：

1. **上传附件**：`POST https://api.xixunyun.com/file/form?token={token}`
   - multipart 字段：`addFile`（文件）、`input_name=addFile`、`business=report`
   - 响应：`data.uri`
2. **生成内容**：
   - Gemini：`POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}`
   - 提示词结构：角色 + 第 N 月 + “替换 content 返回” + 三段式 JSON 骨架
   - 无 Key 时使用内置离线模板
3. **提交报告**：`POST https://api.xixunyun.com/Reports/StudentOperator?token={token}`
   - 表单：`business_type`（month/week）、`start_date`、`end_date`、`content`、`attachment`

日期格式 `20xx/xx/xx`；未提供日期时按月（或最近 7 天）自动推算。
