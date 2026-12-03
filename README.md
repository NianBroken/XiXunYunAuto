# 习讯云自动签到

## 简介

这是一个为“习讯云”App 实现每日自动签到的项目，支持本地 Python 运行，也提供 Debian 一键部署（服务器常驻后即使电脑关机也能照常签到）。程序运行后，会向手机推送签到结果。

请求结构已按 `ProxyPin10-7_21_04_55.har`（iOS 客户端 4.6.76 抓包）逐字段核对对齐，
核对与修复明细见 [docs/HAR核对记录.md](./docs/HAR核对记录.md)。

部署到服务器（Debian）并启用常驻调度后，即使电脑或手机没有网络、处于关机状态，程序仍然能够每天自动完成签到。

## 目前支持的功能

1. 自动获取签到的地址、经纬度等信息，支持自定义签到地址与经纬度，并可开启**经纬度随机微小偏移**（±约 3 米，让每次签到坐标略有不同）。

2. 根据设定的签到信息自动发起签到，并校验签到结果。

3. 手机推送签到与报告结果（Bark）。

4. 每日任务时间表（`scheduler.py`）：到点签到上班/下班/其他类型，到点发送 AI 日报/周报/月报。

5. 本地 Web 管理界面（`webui.py`）：可视化编辑账号登录信息、签到信息、推送与报告配置、时间表。

6. 本地状态自查（`query_status.py`）与 AI 实习报告工具（`ai_report.py`，OpenAI 兼容接口）。

7. 报告补写（`report_backfill.py` + Web「报告补写」页）：从首次签到日到今天逐日核对日报是否已提交
   （周末按配置计入或排除），并统计缺失的周报 / 月报；勾选日期后先生成预览、核对内容，再确认提交。
   接口定义见 [docs/报告接口逆向记录.md](./docs/报告接口逆向记录.md)。

## 本地运行（推荐）

### 环境要求

- Python 3.10 或更高版本（Windows / macOS / Linux 均可）。

### 运行步骤

1. 获取本项目代码：

   ```bash
   git clone https://github.com/NianBroken/XiXunYunAuto.git
   cd XiXunYunAuto
   ```

2. 安装依赖：

   ```bash
   python -m pip install -r requirements.txt
   ```

3. 准备配置文件并填写账号信息（**仓库不含 `config/config.json`**，首次运行前先复制模板）：

   ```bash
   cp config/config.template.json config/config.json
   ```

   然后编辑 `config/config.json`，填写以下字段即可：

   | 字段 | 说明 |
   | ---- | ---- |
   | `account.school_name.value` | 学校全称（与下方 `school_id` 二选一） |
   | `account.school_id.value` | 学校 ID（填写后跳过学校查询接口） |
   | `account.account.value` | 习讯云账号 |
   | `account.password.value` | 习讯云密码 |

   地址、经纬度和签到类型默认留空即可：程序会自动从签到查询接口获取首次签到位置，
   并在 `mark_list` 中自动匹配 `sign.target_type`（默认“上班”）。
   需要固定地点或类型时，再填写 `account.address` / `account.longitude` / `account.latitude` /
   `sign.remark` 等字段。

4. 运行签到：

   ```bash
   python main.py
   ```

   Windows 用户也可以直接双击 `run_local.bat`（会自动安装依赖并执行）。

   **Windows 一键常驻（网页 + 每日定时任务）**：双击 `start_all.bat`，会打开两个可见窗口
   （`XiXunYun-WebUI` 与 `XiXunYun-Scheduler`），前者提供管理台，后者按时间表自动签到；
   关闭 `stop_all.bat` 即可全部停止。不写注册表、不设开机自启、不隐藏窗口。

   ```bat
   start_all.bat            :: 启动（默认 8787 端口）
   start_all.bat 8888       :: 换端口
   stop_all.bat             :: 停止全部
   ```

5. 配置每日任务时间表（几点签到上班 / 下班、几点发日报 / 周报）：

   时间表保存在 `config/config.json` 的 `schedule` 区块（默认已带「7:00 上班」「21:00 下班」两个任务），
   也可以直接用 Web 管理界面编辑（见下文）。任务由 `scheduler.py` 执行：

   ```bash
   # 方式一（推荐，Linux 常驻）：进程自己到点触发，交给 systemd / screen / nohup 常驻
   python scheduler.py daemon

   # 方式二：交给你自己创建的系统 cron（每分钟检查一次，到期自动执行）
   * * * * * cd /path/to/XiXunYunAuto && python scheduler.py once >> logs/scheduler.log 2>&1

   # 方式三：手动补跑指定任务
   python scheduler.py run --task "上班签到"
   ```

   - 每个任务每天只自动执行一次（记录在 `config/scheduler_state.json`）；
   - 错过计划时间后，在 `schedule.catch_up_minutes`（默认 30 分钟）窗口内自动补跑；
   - 查看当前时间表：`python scheduler.py list`；
   - 也可以给每个任务单独写 cron：`0 7 * * * cd /path/to/XiXunYunAuto && python scheduler.py run --task "上班签到"`。

### 本地环境变量（可选）

本地运行时同样支持字段级环境变量覆盖（JSON 留空时生效），例如：

```powershell
$env:XIXUNYUN_ACCOUNT = "2971802058"
$env:XIXUNYUN_PASSWORD = "Y3xhaCkb5PZ4"
$env:XIXUNYUN_NOTIFICATION_ENABLED = "true"
$env:XIXUNYUN_PUSH_DEVICE_KEY = "J65KWMBfyDh3YPLpcvm8"
python main.py
```

> 可选：如需调整模拟客户端的接口参数（版本号、平台、UA、TLS 指纹等）或手动指定签到类型值，
> 可通过 `XIXUNYUN_APP_VERSION`、`XIXUNYUN_API_PLATFORM`、`XIXUNYUN_API_SYSTEM`、
> `XIXUNYUN_API_MODEL`、`XIXUNYUN_API_UUID`、`XIXUNYUN_API_REGISTRATION_ID`、
> `XIXUNYUN_API_USER_AGENT`、`XIXUNYUN_API_TLS_IMPERSONATE`、`XIXUNYUN_SIGN_REMARK` 覆盖，
> 或直接修改 `config/config.json` 的 `api` 与 `sign` 区块（默认值已按 HAR 对齐，一般无需修改）。

## 本地工具

### 1. 状态自查（不发起签到）

只做登录 + 签到主页查询，用于核对账号是否可登录、今天是否已签到、
签到类型 `mark_list`（key → value）映射以及签到资源信息：

```bash
python query_status.py
```

输出示例（节选）：

```text
今日是否已签到: 是
本月签到次数  : 14
连续签到天数  : 38
签到类型映射（mark_list，key -> value）：
  0 -> 上班
  8 -> 下班
```

### 2. AI 实习报告（日报/周报/月报）

流程与 `xixunyunsign` 的自动报告命令一致：登录 → 上传图片附件 → AI 生成内容 → 提交报告。

AI 内容生成使用 **OpenAI 兼容接口**（`{base_url}/chat/completions`），可对接 OpenAI、DeepSeek、
OneAPI、各类中转或自建服务，只需在配置里填 `report.base_url` / `report.api_key` / `report.model`。

```bash
# 月报（AI 生成，带主题）
python ai_report.py --role "Java 后端开发实习生" --theme "物流管理系统后端开发" --month 2 \
  --start-date 2026/09/01 --end-date 2026/09/30 \
  --image ./report.jpg --model gpt-4o-mini

# 使用中转/自建接口（命令行临时覆盖）
python ai_report.py --base-url https://your-relay.example.com/v1 --api-key sk-xxx --model deepseek-chat

# 周报：参考本周日报来写（--reference-history 开启）
python ai_report.py --business-type week --reference-history

# 日报（日期省略时自动取当天；参考前几日日报续写）
python ai_report.py --role "测试实习生" --business-type day --theme "接口自动化测试" --reference-history

# 只生成和打印载荷，不真正提交
python ai_report.py --role "测试实习生" --dry-run
```

- 使用的账号即 `config/config.json` 中配置的账号；
- `--business-type` 支持 `day` 日报 / `week` 周报 / `month` 月报（默认 `month`）；
- **主题可分别设置**：`report.theme_day` / `report.theme_week` / `report.theme_month` 三个字段各管一类报告；
  命令行 `--theme` 或时间表任务里的 `theme` 优先级更高（任务级 > 分类型 > 通用）；
- `--base-url` / `--api-key` / `--model` 缺省时读取配置 `report` 区块
  （也可用环境变量 `OPENAI_BASE_URL` / `OPENAI_API_KEY` / `OPENAI_MODEL`）；
- **参考历史（可选，默认关闭）**：`--reference-history` 或任务里的 `reference_history=true` 时，
  日报参考前几日的日报、周报参考本周内的日报、月报参考本月内的日报+周报，避免每天内容雷同。
  历史内容来自本程序成功提交过的报告（自动保存在 `config/report_history.json`，保留最近 120 份）；
- 日期格式为 `2026/09/01`，省略时按报告类型自动推算（日报=当天，周报=本周一到周日，月报=当月）。

### 3. 每日任务时间表（scheduler.py）

在 `config/config.json` 的 `schedule` 区块（或用 Web 界面）定义每天几点做什么：

| 字段 | 说明 |
| ---- | ---- |
| `name` | 任务名称（唯一，用于去重与手动补跑） |
| `time` | 执行时间，`HH:MM`（未填 `window` 时生效） |
| `window` | 可选：**随机签到时间窗**（`HH:MM-HH:MM`，如 `07:00-09:00`）。填写后每天在窗口内随机挑一个时间执行一次（当天固定不变），`time` 仅作回退。默认上班 `07:00-09:00`、下班 `20:00-22:00` |
| `weekday` | 执行日数组：`[]`=每天，`1`=周一 … `7`=周日（如 `[7]` 仅周日，用于「每周什么时候发」） |
| `skip_holidays` | **周末及节假日不打卡**（默认 `true`）：按国务院放假安排跳过周末与法定节假日，但**调休上班日照常执行** |
| `month_day` | 每月执行日：`0`=不限，`-1`=每月最后一天，`1-31`=几号（超出当月天数按最后一天；用于「每月什么时候发」） |
| `action` | `sign` 签到 / `report` 报告 |
| `sign_type` / `remark` | 签到类型文本 / 直接指定的签到值（remark 优先） |
| `business_type` | 报告类型：`day` 日报 / `week` 周报 / `month` 月报 |
| `role` / `theme` | 报告岗位角色 / 该任务单独的 AI 主题（覆盖配置里的分类型主题） |
| `reference_history` | 参考历史报告续写（可选，默认关闭）：日报←前几日日报；周报←本周日报；月报←本月日+周报 |
| `image` / `content_file` / `dry_run` | 报告附件 / 内容文件（填写后跳过 AI） / 只生成不提交 |

> **节假日数据**：内置 2024–2026 年国务院办公厅放假安排（含调休上班日）。新一年的安排公布后，
> 可在配置文件同目录新建 `holidays.json` 增量补充，无需改代码：
> `{"holidays": ["2027-01-01"], "workdays": ["2027-01-09"]}`
> （`holidays`=额外休息日，`workdays`=周末但需上班的调休日）。
> 手动补跑 `scheduler.py run --task "任务名"` 不受该开关限制，节假日也能强制打卡。

```bash
python scheduler.py list                     # 查看时间表
python scheduler.py daemon                   # 常驻到点执行（systemd / nohup）
python scheduler.py once                     # cron 模式单次检查（每分钟执行）
python scheduler.py run --task "上班签到"     # 手动补跑指定任务
```

### 4. 本地 Web 管理界面（webui.py）

```bash
python webui.py                          # 默认 http://127.0.0.1:8787
python webui.py --port 9000              # 自定义端口
python webui.py --password 你的密码       # 自定义访问密码
XIXUNYUN_WEBUI_PASSWORD=你的密码 python webui.py   # 用环境变量提供密码
```

页面左侧为导航菜单（账号与签到 / 推送与报告 / 任务时间表 / 快捷操作 / 高级设置），
可管理账号登录信息、签到信息、推送与报告配置、每日任务时间表；
**学校支持搜索选择（自动解析学校 ID）**，签到类型为下拉选择（可从账号一键同步）；
并提供「测试推送」「状态查询」「查看调度器执行记录」按钮。

**登录验证**：默认密码为 `admin`，访问任何页面或接口都需要先登录。
密码优先级为 `--password` > 环境变量 `XIXUNYUN_WEBUI_PASSWORD` > 配置文件 `webui.password` > 默认 `admin`。
登录状态使用 HMAC 签名 Cookie（默认 12 小时，可用 `--session-hours` 或 `webui.session_hours` 调整），
同一来源连续 5 次密码错误会被锁定 5 分钟。部署到非本机地址前请务必修改默认密码。

## Docker 部署

```bash
mkdir -p data && sudo chown -R 10001:10001 data   # 容器以 uid 10001 运行
cp config/config.template.json data/config.json   # 或用你已有的配置
XIXUNYUN_WEBUI_PASSWORD='你的密码' docker compose up -d --build
docker compose logs -f webui                       # 查看日志
```

`docker-compose.yml` 已内置针对「容器里莫名产生垃圾 / 占用内存」的约束：
容器日志按 10MB × 3 轮转、内存与进程数硬限制、数据统一落在 `./data` 卷、
运行期不生成 `.pyc`、临时文件放 tmpfs。详见 [docs/Docker部署.md](./docs/Docker部署.md)。

## Debian 部署（安装 / 更新 / 卸载）

```bash
# 1. 打包（任意电脑，默认同时生成 zip 与 tar.gz）
python packaging/build_package.py

# 2. 传到 Debian 服务器
unzip dist/xixunyun-*.zip && cd xixunyun-*    # 或 tar xzf dist/xixunyun-*.tar.gz
sudo bash deploy.sh install     # 安装 → 自动启用自动签到（systemd 服务，或 cron）
sudo bash deploy.sh update      # 更新（保留配置，并补齐自动触发）
sudo bash deploy.sh uninstall   # 卸载（保留配置；--purge 连配置一起删）
xxy doctor                      # 诊断「为什么没有自动签到」
```

详见 [docs/Debian部署.md](./docs/Debian部署.md)。

## GitHub Actions 云端运行（已停用）

> **当前状态：已关停。** 工作流已被禁用（`disabled_manually`），且文件里不再保留任何定时触发，
> 云端不会再自动签到。日常签到请使用本地 / Debian 运行（见上文）。
> 如需恢复云端：取消 `.github/workflows/main.yml` 里 `schedule` 的注释，并在 GitHub 上 Enable workflow。

仓库内置工作流 `.github/workflows/main.yml`，每天北京时间 **7:00（上班，remark=0）** 与
**21:00（下班，remark=8）** 自动签到；支持在 Actions 页面手动触发并选择类型。

- **所有凭据只存放在 Repository Secrets**，仓库文件中不含任何密钥；
- 常用 Secrets（名称 → 说明）：

  | Secret | 说明 |
  | ---- | ---- |
  | `XIXUNYUN_SCHOOL_ID` / `XIXUNYUN_SCHOOL_NAME` | 学校 ID / 学校名称（填一个即可） |
  | `XIXUNYUN_ACCOUNT` / `XIXUNYUN_PASSWORD` | 习讯云账号 / 密码 |
  | `XIXUNYUN_ADDRESS` / `XIXUNYUN_ADDRESS_NAME` / `XIXUNYUN_LONGITUDE` / `XIXUNYUN_LATITUDE` | 签到地点（留空则自动获取） |
  | `XIXUNYUN_NOTIFICATION_ENABLED` / `XIXUNYUN_PUSH_DEVICE_KEY` | 推送开关 / Bark device_key |
  | `OPENAI_BASE_URL` / `OPENAI_API_KEY` / `OPENAI_MODEL` | AI 报告接口（可选） |

- **窗口内随机签到**：云端会在 0~15 分钟（可调）内随机等待再签到，避免时间过于规律；
  本地/Debian 调度器支持完整窗口随机（默认上班 07:00-09:00、下班 20:00-22:00）；
- 手动触发：`Actions` → `XiXunYunSignin` → `Run workflow`；
- **时段守卫（默认启用）**：同一时段今天已签到、当前时间不在窗口内
  （上班 06:00-12:00 / 下班 18:00-24:00）、或**今天签到次数已达上限（默认 2 次）**时自动跳过，
  避免定时任务被 GitHub 延迟或手动重跑造成**重复签到、占满每日名额**；
  手动运行勾选 `force=true` 可跳过守卫强制签到；
- 一键发布代码并把本地配置写入 Secrets：

  ```bash
  python packaging/deploy_to_github.py --sync-secrets
  ```

## 网络与地域限制（境外 IP 无法登录）

习讯云服务端对登录接口启用了「境外 IP 禁止访问」规则：从境外网络运行会拿到 HTTP 403 的
HTML 拦截页（正文含「405 境外禁止访问」），日志里表现为：

```
账号登录接口 返回的不是合法 JSON 响应（HTTP 403，响应开头: <!DOCTYPE html>...）
```

先自检出口 IP 与接口可达性：

```bash
python netcheck.py        # Windows/源码运行
xxy netcheck              # Debian 安装后
```

确认是境外出口后，任选一种方式改从境内出网：

| 方式 | 操作 |
| --- | --- |
| 境内服务器直接运行 | 在境内 Debian 上 `sudo bash deploy.sh install`，由 systemd 定时执行 |
| 借境内服务器出网（SSH 动态代理） | 本机执行 `ssh -D 1080 用户@境内服务器`，再设 `runtime.proxy = "socks5h://127.0.0.1:1080"` |
| 已有 HTTP / SOCKS 代理 | `runtime.proxy = "http://127.0.0.1:7890"` 或 `socks5://127.0.0.1:1080` |

配置位置：`config/config.json` → `runtime.proxy`（留空=直连），也可用环境变量
`XIXUNYUN_PROXY` 临时覆盖；Web 管理台的「高级设置 → 网络代理」可可视化填写。
代理只作用于习讯云接口请求，不影响 AI 报告调用。

## 推送服务

默认使用 [Bark](https://bark.day.app/#/tutorial) 推送服务。

在 `config/config.json` 的 `notification.request.body_fields.device_key` 填入你的 Bark device_key
（group / ttl 等常用参数已预填）。发送一条测试通知验证配置：

```powershell
python query_status.py --test-push
```

项目采用了较多模块化设计，因此可以通过手动修改 `messaging\notifier.py` 和 `config\config.json` 中的相关代码，或将 `messaging\notifier.py` 和 `config\config.json` 中的相关代码发送给 AI 辅助修改，快速自定义为任意推送服务。

签到成功或失败时，程序会向手机推送通知；程序本身发生异常时，也会向手机推送通知；重复签到时，不会向手机推送通知。

## HAR 核对记录

抓包文件 `ProxyPin10-7_21_04_55.har` 与代码的逐项核对结果、修复明细、
参考项目（`xixunyunsign`、`xixunyun-b`、`xixunyun-sign`）交叉验证结论，见：

- [docs/HAR核对记录.md](./docs/HAR核对记录.md)

## 许可证

`Copyright © 2026 NianBroken. All rights reserved.`

本项目采用 [Apache-2.0](https://www.apache.org/licenses/LICENSE-2.0 "Apache-2.0") 许可证。简而言之，你可以自由使用、修改和分享本项目的代码，但前提是在其衍生作品中必须保留原始许可证和版权信息，并且必须以相同的许可证发布所有修改过的代码。

## 恰饭

[Great-Firewall](https://nianbroken.github.io/Great-Firewall/) 好用的 VPN

[Ciii](https://ciii.klaio.top/) Codex 中转

[Aizex](https://aizex.klaio.top/) ChatGPT 镜像站

以上绝对都是性价比最高的。

## 其他

欢迎提交 `Issues` 和 `Pull requests`。
