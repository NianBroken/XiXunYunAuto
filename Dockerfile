# 习讯云自动签到 · 容器镜像
#
# 设计要点（针对「容器里莫名产生垃圾 / 占用内存」）：
#   1. PYTHONDONTWRITEBYTECODE=1：运行期不生成 .pyc，程序目录保持干净；
#   2. 只装运行必需的依赖，装完立刻清 pip 缓存与 apt 列表，镜像层不残留；
#   3. 以非 root 用户运行，工作目录固定在 /data（挂载卷），产物不会写进镜像层；
#   4. 配置与运行产物都在 /data，删除容器不会丢数据，也不会在容器内堆积；
#   5. 日志走 stdout，由 compose 的日志轮转负责限额，不在容器内写日志文件。
FROM python:3.12-slim

# 关闭字节码缓存与输出缓冲；固定时区，保证调度时间计算正确。
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    TZ=Asia/Shanghai \
    XIXUNYUN_CONFIG_PATH=/data/config.json

# tzdata 是 zoneinfo 解析 Asia/Shanghai 的前提；ca-certificates 用于 HTTPS 请求。
RUN apt-get update \
    && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        tzdata \
        ca-certificates \
    && rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/* \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime

WORKDIR /app

# 先装依赖再拷代码，充分利用构建缓存，减少重复构建产生的镜像层。
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt \
    && find /usr/local -type d -name "__pycache__" -prune -exec rm -rf {} + \
    && find /usr/local -type f -name "*.pyc" -delete

COPY . /app

# 非 root 运行；/data 是配置与产物的唯一写入位置。
# 顺手把脚本换行统一为 LF 并补执行位：在 Windows 上构建时工作副本可能是 CRLF，
# 带 CR 的 shebang 会让容器启动报 "/bin/sh^M: bad interpreter"。
RUN sed -i 's/\r$//' /app/docker/entrypoint.sh /app/docker/cleanup.sh /app/deploy.sh \
    && chmod +x /app/docker/entrypoint.sh /app/docker/cleanup.sh /app/deploy.sh \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin app \
    && mkdir -p /data/output \
    && chown -R app:app /data /app

USER app
WORKDIR /data

EXPOSE 8787

# 健康检查访问登录页：200 表示服务正常，302 表示已登录跳转，都视为健康。
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request,sys; \
code=urllib.request.urlopen('http://127.0.0.1:8787/login', timeout=4).status; \
sys.exit(0 if code in (200, 302) else 1)"

ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["webui"]
