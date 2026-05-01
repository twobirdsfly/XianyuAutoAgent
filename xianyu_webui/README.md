# Xianyu AutoAgent WebUI

这是基于根目录正式项目的新 WebUI 子项目。它不会改变原有 `python main.py` 的运行方式；WebUI 运行时会把自己的 `.env`、`prompts/`、`data/`、`logs/` 和 `runtime/` 都放在 `xianyu_webui/` 目录下。

## 功能

- 单管理员登录鉴权，适合放到公网 HTTPS 后面使用
- HttpOnly 会话 Cookie、CSRF 校验、登录失败限流、安全响应头
- 在线编辑模型配置、闲鱼 Cookie 和机器人运行参数
- 在线编辑四类 prompt
- 关键词规则支持固定回复、指定大模型回复方向、发送图片
- 商品话术库支持按 item_id 维护独立商品配置，运行时按 `price`、`tech`、`default` 只注入对应话术
- 会话工作台支持人工接管、文本代发、本地浏览/拖拽上传图片
- 启动、停止、重启机器人后台进程
- 查看机器人日志

## 初始化

```bash
cd xianyu_webui
copy .env.example .env
```

启动 WebUI 后会自动生成 `WEBUI_SECRET_KEY` 和默认管理员密码哈希。首次部署默认账号为：

```text
admin / changepassword
```

默认密码只允许完成首次登录；登录后会强制进入修改密码页，改密成功前不能进入控制台或调用配置 API。

然后在控制台的「运行配置」页补齐机器人配置：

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

如需把 WebUI 本地上传的图片发送给买家，请配置公网可访问的图片基地址：

```env
WEBUI_PUBLIC_BASE_URL=https://你的公网域名
```

未配置时，本地上传图片仍可在 WebUI 中预览和保存规则，但机器人不会把相对路径图片发给买家。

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

默认暴露 `8080`。部署完成后访问 WebUI，使用 `admin / changepassword` 完成一次登录并立即修改密码。生产建议通过 Nginx/Caddy/Traefik 做 HTTPS 和域名接入，不要裸 HTTP 暴露到公网。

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
