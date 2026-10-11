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
| systemd 单元 | `xixunyun-webui.service`、`xixunyun-scheduler.service`（默认不启用） |

说明：

- 要求 python3 ≥ 3.10；缺少 `python3-venv` / `python3-pip` 时脚本会自动 `apt-get install`；
- 安装过程需要网络（pip 拉取 curl_cffi、cryptography 依赖）；
- 配置目录归属执行 sudo 的用户（权限 700/600），安装后可直接用 `xxy webui` 编辑配置。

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
| `xxy report --help` | AI 实习报告工具 |

## 四、定时与常驻（两种方式任选）

方式 A：启用内置 systemd 服务（推荐）

```bash
sudo systemctl enable --now xixunyun-scheduler.service   # 常驻调度器
sudo systemctl enable --now xixunyun-webui.service       # 管理界面
systemctl status xixunyun-scheduler.service
```

方式 B：使用你自己的 cron（每分钟检查一次，到期自动执行）

```cron
* * * * * /usr/local/bin/xxy scheduler once >> /var/log/xxy-scheduler.log 2>&1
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

## 六、卸载

```bash
sudo bash deploy.sh uninstall           # 卸载程序，保留配置 /etc/xixunyun
sudo bash deploy.sh uninstall --purge   # 卸载并删除配置
bash deploy.sh status                   # 查看安装状态
```

## 七、备注

- 管理界面只监听 `127.0.0.1`；如需远程访问请使用 SSH 隧道或反向代理，并注意配置文件内含账号密码；
- HAR 抓包文件与本地状态文件（设备指纹 / 调度状态 / 报告历史）不会进入分发包；
- 手动编辑配置：`nano /etc/xixunyun/config.json`，或用 `xxy webui` 界面编辑。
