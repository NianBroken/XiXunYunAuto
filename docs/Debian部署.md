# Debian 部署指南（安装 / 更新 / 卸载）

本项目提供一键打包脚本与部署脚本，可在 Debian 11/12（或 Ubuntu 20.04+）上完成安装、更新、卸载。

## 一、打包（在任意一台电脑上执行）

```bash
python packaging/build_package.py              # 默认包含 config/config.json（内含账号密码，勿外传）
python packaging/build_package.py --no-config  # 不含配置，安装后从模板开始填写
python packaging/build_package.py --format zip # 只生成 zip（也可 --format tar.gz / both）
```

产物位于 `dist/`（默认同时生成两种格式）：

| 文件 | 说明 |
| ---- | ---- |
| `xixunyun-<日期-时间>.zip` | zip 分发包（Windows 上方便传输、直接双击解压） |
| `xixunyun-<日期-时间>.tar.gz` | tar.gz 分发包 |

## 二、安装（在 Debian 上执行）

```bash
# 解压（zip 或 tar.gz 任选其一）
unzip xixunyun-*.zip            # Debian 未安装 unzip 时先执行: apt-get install -y unzip
# 或（无需 unzip）: python3 -m zipfile -e xixunyun-*.zip .
# 或: tar xzf xixunyun-*.tar.gz

cd xixunyun-*
sudo bash deploy.sh install
```

安装内容：

| 内容 | 位置 |
| ---- | ---- |
| 程序目录（含独立 venv） | `/opt/xixunyun` |
| 命令入口 | `/usr/local/bin/xxy` |
| 配置文件 | `/etc/xixunyun/config.json`（已存在的配置不会被覆盖） |
| systemd 单元 | `xixunyun-webui.service`、`xixunyun-scheduler.service` |
| 自动签到 | **安装时自动启用**：有 systemd 则启用 `xixunyun-scheduler.service`；无 systemd 则写入 `/etc/cron.d/xixunyun` |

说明：

- 要求 python3 ≥ 3.10；缺少 `python3-venv` / `python3-pip` / `tzdata` 时脚本会自动 `apt-get install`；
- 安装过程需要网络（pip 拉取 curl_cffi、cryptography、tzdata 依赖）；
- 配置目录归属执行 sudo 的用户（权限 700/600），安装后可直接用 `xxy webui` 编辑配置；
- 安装完自动签到就已生效，可用 `xxy doctor` 确认（详见第八节）。

## 三、常用命令（安装后）

| 命令 | 说明 |
| ---- | ---- |
| `xxy sign` | 手动签到一次 |
| `xxy status` | 查看签到状态（不签到） |
| `xxy push-test` | 发送测试推送 |
| `xxy webui` | 启动管理界面 `http://127.0.0.1:8787` |
| `xxy scheduler list` | 查看时间表 |
| `xxy scheduler daemon` | 常驻调度（到点自动执行） |
| `xxy scheduler once` | 单次检查（cron 每分钟模式） |
| `xxy scheduler run --task "上班签到"` | 手动补跑指定任务 |
| `xxy netcheck` | 自检出口 IP 与登录接口地域限制 |
| `xxy doctor` | 诊断「为什么没有自动签到」 |
| `xxy report --help` | AI 实习报告工具 |

## 四、定时与常驻

`deploy.sh install` 已经自动配置好自动签到，**无需手动开启**：

- 有 systemd 的机器：启用 `xixunyun-scheduler.service`（常驻进程，进程内自行到点触发）；
- 无 systemd 的容器/精简环境：写入 `/etc/cron.d/xixunyun`，每分钟执行一次 `xxy scheduler once`。

管理界面按需开启：

```bash
sudo systemctl enable --now xixunyun-webui.service       # 管理界面（可选）
```

关闭 / 恢复自动签到：

```bash
sudo systemctl disable --now xixunyun-scheduler.service  # 关闭
sudo systemctl enable  --now xixunyun-scheduler.service  # 恢复
```

如果你更喜欢自己的 cron（注意要用**绝对路径**，cron 的 PATH 里通常没有 `/usr/local/bin`）：

```cron
* * * * * /usr/local/bin/xxy scheduler once >> /var/log/xixunyun-scheduler.log 2>&1
```

## 五、更新

```bash
# 将新版本分发包传到服务器后
tar xzf xixunyun-新版本.tar.gz
cd xixunyun-新版本
sudo bash deploy.sh update                 # 保留 /etc/xixunyun/config.json
sudo bash deploy.sh update --sync-config   # 用包内配置覆盖（旧配置自动备份为 config.json.bak）
```

更新会自动重启正在运行的服务（systemd 方式）。

## 七、卸载

```bash
sudo bash deploy.sh uninstall           # 卸载程序，保留配置 /etc/xixunyun
sudo bash deploy.sh uninstall --purge   # 卸载并删除配置
bash deploy.sh status                   # 查看安装状态
```

## 八、排查：部署后不自动签到

先跑一键诊断：

```bash
xxy doctor          # 等价于 bash /opt/xixunyun/deploy.sh doctor
```

它会依次检查：**有没有触发者在跑**（systemd 服务状态 / cron 文件）、**配置是否启用了任务**、**今日是否已执行**，并直接给出修复命令。

常见原因与处理：

| 现象 | 原因 | 处理 |
| ---- | ---- | ---- |
| `doctor` 提示「没有任何自动触发者」 | 服务被禁用，或没有配置 cron | `sudo bash deploy.sh update`（会自动补齐），或 `sudo systemctl enable --now xixunyun-scheduler.service` |
| 服务 `active` 但日志报时区异常 | 精简系统缺 `tzdata` | `sudo apt-get install -y tzdata`，再 `sudo bash deploy.sh update` |
| 到了时间但没签到，日志有「已超过补跑窗口」 | 调度器启动时今天的窗口已经过了（默认补跑窗口 30 分钟） | 手动补签：`xxy scheduler run --task "上班签到"`；或把 `catch_up_minutes` 调大 |
| 手动 `xxy scheduler once` 能签到，但没人自动跑 | 自己写的 cron 用了 `xxy` 而非绝对路径 | cron 里改成 `/usr/local/bin/xxy` |
| 登录报「返回的不是合法 JSON 响应 / HTTP 403」 | 出口 IP 在境外，被服务端「境外禁止访问」规则拦截 | `xxy netcheck` 确认后配置 `runtime.proxy` 走境内代理，或把程序放到境内服务器 |
| 时间对不上（差 8 小时） | 调度基于配置时区 `runtime.timezone`（默认 `Asia/Shanghai`），与服务器时区无关 | 确认 `/etc/xixunyun/config.json` 中 `runtime.timezone` 正确 |

查看实时日志：

```bash
journalctl -u xixunyun-scheduler.service -f          # systemd 模式
tail -f /var/log/xixunyun-scheduler.log               # cron 模式
```

## 九、备注

- 管理界面只监听 `127.0.0.1`；如需远程访问请使用 SSH 隧道或反向代理，并注意配置文件内含账号密码；
- HAR 抓包文件与本地状态文件（设备指纹 / 调度状态 / 报告历史）不会进入分发包；
- 手动编辑配置：`nano /etc/xixunyun/config.json`，或用 `xxy webui` 界面编辑。
