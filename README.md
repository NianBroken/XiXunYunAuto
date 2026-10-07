# 习讯云自动签到

<img src="./img/001.png" style="zoom:60%;" />

## 简介

这是一个为“习讯云”App 实现每日自动签到的项目，**本地 Python 运行优先**，也支持 GitHub Actions 云端运行。程序运行后，会向手机推送签到结果。

请求结构已按 `ProxyPin10-7_21_04_55.har`（iOS 客户端 4.6.76 抓包）逐字段核对对齐，
核对与修复明细见 [docs/HAR核对记录.md](./docs/HAR核对记录.md)。

在 GitHub Actions 云端运行时，即使电脑或手机没有网络，或者处于关机状态，程序仍然能够每天自动完成签到。

## 目前支持的功能

1. 自动获取签到的地址、经纬度等信息，支持自定义签到地址与经纬度，并可开启**经纬度随机微小偏移**（±约 3 米，让每次签到坐标略有不同）。

2. 根据设定的签到信息自动发起签到，并校验签到结果。

3. 向手机推送签到结果（Bark）。

4. 每日任务时间表（`scheduler.py`）：到点签到上班/下班/其他类型，到点发送 AI 日报/周报/月报。

5. 本地 Web 管理界面（`webui.py`）：可视化编辑账号登录信息、签到信息、推送与报告配置、时间表。

6. 本地状态自查（`query_status.py`）与 AI 实习报告工具（`ai_report.py`，OpenAI 兼容接口）。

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

3. 编辑 `config/config.json`，填写账号信息（**只需要填这几个字段即可**）：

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
| `time` | 执行时间，`HH:MM` |
| `weekday` | 执行日数组：`[]`=每天，`1`=周一 … `7`=周日（如 `[7]` 仅周日，用于「每周什么时候发」） |
| `month_day` | 每月执行日：`0`=不限，`-1`=每月最后一天，`1-31`=几号（超出当月天数按最后一天；用于「每月什么时候发」） |
| `action` | `sign` 签到 / `report` 报告 |
| `sign_type` / `remark` | 签到类型文本 / 直接指定的签到值（remark 优先） |
| `business_type` | 报告类型：`day` 日报 / `week` 周报 / `month` 月报 |
| `role` / `theme` | 报告岗位角色 / 该任务单独的 AI 主题（覆盖配置里的分类型主题） |
| `reference_history` | 参考历史报告续写（可选，默认关闭）：日报←前几日日报；周报←本周日报；月报←本月日+周报 |
| `image` / `content_file` / `dry_run` | 报告附件 / 内容文件（填写后跳过 AI） / 只生成不提交 |

```bash
python scheduler.py list                     # 查看时间表
python scheduler.py daemon                   # 常驻到点执行（systemd / nohup）
python scheduler.py once                     # cron 模式单次检查（每分钟执行）
python scheduler.py run --task "上班签到"     # 手动补跑指定任务
```

### 4. 本地 Web 管理界面（webui.py）

```bash
python webui.py                # 默认 http://127.0.0.1:8787
python webui.py --port 9000    # 自定义端口
```

页面左侧为导航菜单（账号与签到 / 推送与报告 / 任务时间表 / 快捷操作 / 高级设置），
可管理账号登录信息、签到信息、推送与报告配置、每日任务时间表；
**学校支持搜索选择（自动解析学校 ID）**，签到类型为下拉选择（可从账号一键同步）；
并提供「测试推送」「状态查询」「查看调度器执行记录」按钮。
只监听本机回环地址（配置里包含账号密码，请勿暴露到公网）。

## Debian 部署（安装 / 更新 / 卸载）

```bash
# 1. 打包（任意电脑，默认包含当前配置）
python packaging/build_package.py

# 2. 传到 Debian 服务器
tar xzf dist/xixunyun-*.tar.gz && cd xixunyun-*
sudo bash deploy.sh install     # 安装 → 生成 xxy 命令 + systemd 单元
sudo bash deploy.sh update      # 更新（保留配置）
sudo bash deploy.sh uninstall   # 卸载（保留配置；--purge 连配置一起删）
```

详见 [docs/Debian部署.md](./docs/Debian部署.md)。

## 推送服务

默认使用 [Bark](https://bark.day.app/#/tutorial) 推送服务。

已按你的 Bark 配置填写完成（device_key：`nnq4YQWBWe3GvThgHgTFsf`，group：习讯云，ttl：600）。
发送一条测试通知验证配置：

```powershell
python query_status.py --test-push
```

项目采用了较多模块化设计，因此可以通过手动修改 `messaging\notifier.py` 和 `config\config.json` 中的相关代码，或将 `messaging\notifier.py` 和 `config\config.json` 中的相关代码发送给 AI 辅助修改，快速自定义为任意推送服务。

签到成功或失败时，程序会向手机推送通知；程序本身发生异常时，也会向手机推送通知；重复签到时，不会向手机推送通知。

## GitHub Actions 云端运行

### 1. [Fork](https://github.com/NianBroken/XiXunYunAuto/fork "Fork") 本仓库

`Fork` → `Create fork`

### 2. 开启 工作流读写权限

`Settings` → `Actions` → `General` → `Workflow permissions` →`Read and write permissions` →`Save`

### 3. 添加 Secrets

`Settings` → `Secrets and variables` → `Actions` → `Secrets` → `Repository secrets` → `New repository secret` → `Add secret`

> 填写方式为：Name = Name，Secret = 例子。

> 通常情况下只需要添加以下字段，因为程序会自动获取账户首次签到时的详细地址、经纬度等信息。

> 地点名称是签到地址对应的坐标名称，因此不一定是公司名称。

> 若不需要向手机推送通知，可以不添加 `XIXUNYUN_NOTIFICATION_ENABLED` 和 `XIXUNYUN_PUSH_DEVICE_KEY`。

| Name                          | 例子                   | 说明           |
| ----------------------------- | ---------------------- | -------------- |
| XIXUNYUN_SCHOOL_NAME          | 清华大学               | 学校名称       |
| XIXUNYUN_ACCOUNT              | 2971802058             | 习讯云用户名   |
| XIXUNYUN_PASSWORD             | Y3xhaCkb5PZ4           | 习讯云密码     |
| XIXUNYUN_ADDRESS_NAME         | 中国科学院控股有限公司 | 地点名称       |
| XIXUNYUN_NOTIFICATION_ENABLED | true                   | 启用推送功能   |
| XIXUNYUN_PUSH_DEVICE_KEY      | J65KWMBfyDh3YPLpcvm8   | 推送服务 Key |

> 尚未完成首次签到时，需要添加以下字段。建议先在“习讯云”App 中完成一次手动签到，再使用上述字段，不建议优先使用下述字段。

> 经纬度的小数点后必须保留 6 位数字。

| Name                          | 例子                                         | 说明           |
| ----------------------------- | -------------------------------------------- | -------------- |
| XIXUNYUN_SCHOOL_NAME          | 清华大学                                     | 学校名称       |
| XIXUNYUN_ACCOUNT              | 2971802058                                   | 习讯云用户名   |
| XIXUNYUN_PASSWORD             | Y3xhaCkb5PZ4                                 | 习讯云密码     |
| XIXUNYUN_ADDRESS              | 北京市海淀区科学院南路2号融科资讯中心B座14层 | 详细地址       |
| XIXUNYUN_ADDRESS_NAME         | 中国科学院控股有限公司                       | 地点名称       |
| XIXUNYUN_LONGITUDE            | 123.123456                                   | 地点经度       |
| XIXUNYUN_LATITUDE             | 12.123456                                    | 地点纬度       |
| XIXUNYUN_NOTIFICATION_ENABLED | true                                         | 启用推送功能   |
| XIXUNYUN_PUSH_DEVICE_KEY      | J65KWMBfyDh3YPLpcvm8                         | 推送服务 Key |

> 可选：如需调整模拟客户端的接口参数（版本号、平台、UA、TLS 指纹等）或手动指定签到类型值，
> 可通过 `XIXUNYUN_APP_VERSION`、`XIXUNYUN_API_PLATFORM`、`XIXUNYUN_API_SYSTEM`、
> `XIXUNYUN_API_MODEL`、`XIXUNYUN_API_UUID`、`XIXUNYUN_API_REGISTRATION_ID`、
> `XIXUNYUN_API_USER_AGENT`、`XIXUNYUN_API_TLS_IMPERSONATE`、`XIXUNYUN_SIGN_REMARK` 覆盖，
> 或直接修改 `config/config.json` 的 `api` 与 `sign` 区块（默认值已按 HAR 对齐，一般无需修改）。

### 4. 开启 Actions

`Actions` → `I understand my workflows, go ahead and enable them` → `XiXunYunSignin` → `Enable workflow`

### 5. 运行 程序

`Actions` → `XiXunYunSignin` → `Run workflow`

_若程序正常运行且未报错，此后程序会在每天 UTC+8 的 08:00 自动执行签到。_

_找到 `.github\workflows\main.yml`，按照注释要求设置不同的 cron，即可修改自动签到时间。_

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