# Xianyu AutoAgent WebUI

这是基于根目录正式项目的新 WebUI 子项目。它不会改变原有 `python main.py` 的运行方式；WebUI 运行时会把自己的 `.env`、`prompts/`、`data/`、`logs/` 和 `runtime/` 都放在 `xianyu_webui/` 目录下。

## 功能

- 单管理员登录鉴权，适合放到公网 HTTPS 后面使用
- HttpOnly 会话 Cookie、CSRF 校验、登录失败限流、安全响应头
- 在线编辑模型配置、闲鱼 Cookie 和机器人运行参数
- 在线编辑四类 prompt
- 启动、停止、重启机器人后台进程
- 查看机器人日志

## 初始化

```bash
cd xianyu_webui
python scripts/create_admin.py
copy .env.example .env
```

把 `create_admin.py` 输出的 `WEBUI_SECRET_KEY` 和 `WEBUI_ADMIN_PASSWORD_HASH` 填到 `.env`，然后补齐机器人配置：

```env
API_KEY=你的模型Key
COOKIES_STR=闲鱼网页版复制的完整 Cookie
MODEL_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
MODEL_NAME=qwen-max
```

公网部署时必须设置：

```env
WEBUI_COOKIE_SECURE=true
```

并放在 HTTPS 反向代理后面。

## 本地运行

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8080
```

访问：

```text
http://127.0.0.1:8080
```

## Docker Compose 部署

```bash
cd xianyu_webui
copy .env.example app.env
copy compose.env.example .env
docker compose up -d --build
docker logs -f xianyu-webui
```

默认暴露 `8080`。生产建议通过 Nginx/Caddy/Traefik 做 HTTPS 和域名接入，不要裸 HTTP 暴露到公网。

## 目录说明

```text
xianyu_webui/
  app/              FastAPI 后端
  static/           Web UI 静态资源
  scripts/          管理员密码哈希生成脚本
  prompts/          WebUI 运行态 prompt
  data/             WebUI 运行态 SQLite 数据
  logs/             机器人运行日志
  runtime/          pid 等运行态文件
```

机器人进程启动时实际执行上层正式项目的 `main.py`，但工作目录是 `xianyu_webui/`。因此它会读取 `xianyu_webui/.env`，并把聊天历史写入 `xianyu_webui/data/chat_history.db`。
