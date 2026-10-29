# Docker 部署与容器垃圾治理

本文说明如何用 Docker 运行本项目，以及「容器里莫名其妙长出垃圾、内存/磁盘被占用」
的成因与治理方式。

## 一、快速开始

```bash
# 1. 准备数据目录（容器以 uid 10001 运行，目录必须可写）
mkdir -p data
sudo chown -R 10001:10001 data

# 2. 准备配置（首次可用模板，或直接放已有配置）
cp config/config.template.json data/config.json

# 3. 启动（务必修改默认密码）
XIXUNYUN_WEBUI_PASSWORD='你的密码' docker compose up -d --build

# 4. 查看状态
docker compose ps
docker compose logs -f webui
curl -I http://127.0.0.1:8787/login
```

管理台默认只绑定宿主机 `127.0.0.1:8787`。需要局域网访问时，把 `docker-compose.yml`
中的端口改成 `"8787:8787"`，并先修改默认密码。

目录约定：

| 路径 | 说明 |
| ---- | ---- |
| `./data/config.json` | 配置文件（账号、推送、时间表、`webui.password`） |
| `./data/scheduler_state.json` | 调度去重状态（自动生成） |
| `./data/output/raw_responses/` | 原始响应 TXT（仅当 `txt_raw_response_enabled=true` 时产生） |
| `./data/report_history.json` | 报告历史（最多 120 条，自动裁剪） |

容器内 `/app` 只放代码，运行产物全部写在 `/data`，因此删除容器不会丢数据，
也不会在镜像层里堆积文件。

## 二、垃圾从哪来（根因）

在容器里长期运行后出现的「莫名垃圾」，实际由六类来源叠加：

1. **原始响应 TXT 无上限**：每次运行写一个文件到 `output/raw_responses/`，
   旧实现永不清理，一年可积累数百个文件。
2. **每次运行删除字节码缓存**：旧版 `core/cleanup.py` 在结束时全树删除
   `__pycache__` / `*.pyc`，下一次运行又要重新编译 —— 删除和重建循环本身就是持续写入。
3. **误删挂载目录**：同一个全树扫描会删掉工作目录下**任何** `*.tmp` / `*.temp`，
   容器把宿主目录挂载进来时会波及宿主上其它程序。
4. **cron 日志无限追加**：无 systemd 的容器走 cron 路径，每分钟一条，
   日志文件没有轮转，一天 1440 条、长期不封顶。
5. **容器日志无轮转**：旧版 Web 服务每个请求都打印一行，Docker 默认 `json-file`
   驱动不限大小，日志写在 `/var/lib/docker/containers/*-json.log`，这是最容易被忽略的磁盘占用。
6. **镜像层与构建缓存**：反复 `docker build` 会产生新的悬空镜像层和构建缓存。

## 三、本次修复做了什么

| 问题 | 修复方式 |
| ---- | ---- |
| 原始响应无限堆积 | `output/raw_responses` 按 `raw_response_max_files`（默认 50 个）与 `raw_response_max_age_days`（默认 7 天）自动裁剪；单文件超过 2MB 截断 |
| 每次删除字节码缓存 | 默认不再删除；仅 `XIXUNYUN_CLEAN_BYTECODE=1` 时做有限深度清理 |
| 全树扫描误删 | 清理范围收敛为「本程序自己的产物目录」，不再递归整个工作目录 |
| cron 日志膨胀 | `deploy.sh` 写入 `/etc/logrotate.d/xixunyun`（5MB × 3 轮转），无 logrotate 时按 5MB 兜底裁剪 |
| 容器日志膨胀 | `docker-compose.yml` 限制 `max-size=10m`、`max-file=3`；Web 服务只记录失败请求 |
| 内存占用 | `mem_limit`（webui 384MB / scheduler 256MB）+ `pids_limit`；原始响应记录有 8MB 内存上限 |
| 状态文件膨胀/写坏 | `scheduler_state.json` 原子写入，并自动丢弃 30 天前的条目 |
| 镜像层残留 | `.dockerignore` 排除凭据、产物、缓存；依赖层清理 pip 缓存与 `.pyc` |

## 四、密码与访问控制

默认密码 `admin`，三种修改方式（优先级从高到低）：

```bash
# 1. 命令行（临时生效，适合排查）
docker compose run --rm webui webui --password 新密码

# 2. 环境变量（推荐，写进 .env 或 compose）
XIXUNYUN_WEBUI_PASSWORD='新密码' docker compose up -d

# 3. 配置文件（持久化）
#    编辑 data/config.json：
#    "webui": { "password": "新密码", "session_hours": 12 }
```

其他行为：

- 登录状态为 HMAC 签名 Cookie，默认 12 小时，修改密码会让所有旧会话立即失效；
- 同一来源连续 5 次密码错误锁定 5 分钟；
- 所有页面与接口都需要登录，未登录访问接口返回 401、访问页面跳转 `/login`；
- 响应头附带 `X-Frame-Options: DENY`、`nosniff`、CSP 等基础防护。

## 五、日常维护

```bash
# 应用侧：清理历史原始响应、临时文件、超大日志（默认预览，加 --yes 才执行）
docker compose exec webui python maintenance.py clean --dry-run
docker compose exec webui python maintenance.py clean

# Docker 侧：悬空镜像、构建缓存、停止的容器、超大容器日志（默认预览）
bash docker/cleanup.sh
bash docker/cleanup.sh --yes

# 查看占用
docker system df
docker compose logs --tail 50 webui
```

建议的定时任务（宿主机 crontab，每周一次）：

```cron
0 4 * * 0 cd /opt/xixunyun && bash docker/cleanup.sh --yes >> /var/log/xixunyun-docker-cleanup.log 2>&1
```

## 六、常见问题

**Q：容器启动后立刻退出？**
查看 `docker compose logs webui`。常见原因是 `./data` 权限不足（需 `chown 10001:10001`）
或配置文件不存在（入口脚本会自动从模板生成）。

**Q：访问 8787 端口没有响应？**
默认只绑定 `127.0.0.1`，需要远程访问请改端口映射，并确认已修改默认密码。

**Q：如何完全重置？**

```bash
docker compose down
rm -rf data/scheduler_state.json data/output     # 只删运行状态与产物
docker compose up -d
```

**Q：磁盘还是被 Docker 占满？**
先跑 `bash docker/cleanup.sh` 看预览，再决定是否 `--yes`。
注意 `docker volume prune` 会删除未挂载的数据卷，执行前确认没有其它业务在使用。
