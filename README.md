# Xianyu AutoAgent

Xianyu AutoAgent 是一个面向闲鱼卖家场景的自动化客服系统。项目由两部分组成：

- 机器人运行时：连接闲鱼消息 WebSocket，读取商品信息，调用 OpenAI-compatible 大模型生成回复，并把上下文写入本地 SQLite。
- WebUI 控制台：提供配置、提示词、关键词规则、商品话术、会话接管、图片发送、记忆治理和日志查看能力。

本文档重点说明技术框架、目录结构、部署方式和 WebUI 使用流程。

## 技术框架

| 层级 | 技术 | 说明 |
| --- | --- | --- |
| 机器人主进程 | Python asyncio, websockets | 连接闲鱼 WebSocket，接收买家消息，发送文本/图片回复，处理心跳和重连 |
| 大模型调用 | OpenAI Python SDK | 兼容 OpenAI API 协议，可接入通义千问、DeepSeek 或其他兼容服务 |
| 闲鱼接口 | `XianyuApis.py`, requests | 获取 token、商品详情、图片发送参数等 |
| 上下文与状态 | SQLite | 保存消息、商品缓存、议价次数、会话接管状态、WebUI 出站队列 |
| WebUI 后端 | FastAPI, Uvicorn | 登录鉴权、配置管理、Prompt 管理、规则管理、商品话术、记忆治理、上传图片 |
| WebUI 前端 | 原生 HTML/CSS/JavaScript | 无前端构建链，静态文件由 FastAPI 直接提供 |
| 日志 | loguru | 机器人和 WebUI 运行日志 |
| 配置 | python-dotenv | `.env` 管理模型、闲鱼 Cookie、WebUI 安全配置和运行参数 |

## 运行架构

```mermaid
flowchart LR
  Seller["卖家 / 管理员"] --> WebUI["WebUI 控制台<br>FastAPI + Static UI"]
  WebUI --> Env["xianyu_webui/.env"]
  WebUI --> Prompts["xianyu_webui/prompts"]
  WebUI --> Rules["keyword_rules.json"]
  WebUI --> Profiles["product_profiles.json"]
  WebUI --> DB["chat_history.db"]
  WebUI --> Queue["outbound_commands"]

  Bot["机器人主进程<br>main.py"] --> XianyuWS["闲鱼 WebSocket"]
  Bot --> XianyuAPI["闲鱼 HTTP API"]
  Bot --> LLM["OpenAI-compatible LLM"]
  Bot --> DB
  Bot --> Rules
  Bot --> Profiles
  Bot --> Queue
  Queue --> Bot
```

WebUI 启动机器人时，会在 `xianyu_webui/` 目录作为工作目录运行根目录 `main.py`。因此 WebUI 模式下使用的是：

- `xianyu_webui/.env`
- `xianyu_webui/prompts/`
- `xianyu_webui/data/chat_history.db`
- `xianyu_webui/data/keyword_rules.json`
- `xianyu_webui/data/product_profiles.json`
- `xianyu_webui/logs/`
- `xianyu_webui/runtime/`

根目录直接运行 `python main.py` 时，则使用根目录 `.env`、`prompts/`、`data/` 和 `logs/`。

## 目录结构

```text
.
  main.py                         机器人入口，负责闲鱼 WebSocket、消息处理和自动回复
  XianyuAgent.py                  意图分类和专家回复封装
  XianyuApis.py                   闲鱼 HTTP API 封装
  context_manager.py              SQLite 上下文、商品缓存、接管状态、出站队列
  prompts/                        根运行模式的默认 Prompt 模板
  local_test/                     本地隔离测试入口
  tests/                          单元测试
  xianyu_webui/
    app/                          FastAPI 后端
      main.py                     WebUI API 路由和静态文件服务
      auth.py                     登录会话、密码哈希、CSRF
      agent_runner.py             启动/停止/重启机器人进程
      config_store.py             WebUI 配置读写
      memory_store.py             记忆治理、会话列表、出站队列
      rule_store.py               关键词规则存储
      product_store.py            商品话术和商品目录
    static/                       WebUI 前端页面、JS、CSS、上传图片目录
    prompts/                      WebUI 运行态 Prompt
    data/                         SQLite、关键词规则、商品话术
    logs/                         运行日志
    runtime/                      PID、测试截图等运行态文件
    scripts/create_admin.py       可选生成 WebUI 管理员密码哈希
```

## 环境要求

- Python 3.10+ 推荐
- 可访问闲鱼网页版并获取有效 Cookie
- OpenAI-compatible 大模型服务
- 可选：Docker Compose

根机器人依赖：

```bash
pip install -r requirements.txt
```

WebUI 依赖：

```bash
cd xianyu_webui
pip install -r requirements.txt
```

## WebUI 快速启动

1. 创建 WebUI 配置文件：

```bash
cd xianyu_webui
copy .env.example .env
```

首次启动 WebUI 时会自动生成 `WEBUI_SECRET_KEY` 和默认管理员密码哈希。部署完成后的默认登录账号为：

```text
admin / changepassword
```

默认密码只允许完成首次登录；登录后必须立即修改密码，改密前不能进入控制台或调用配置 API。随后在「运行配置」页补齐机器人配置，或直接编辑 `.env`：

```env
WEBUI_ADMIN_USERNAME=admin
WEBUI_PASSWORD_CHANGE_REQUIRED=true
WEBUI_COOKIE_SECURE=false
WEBUI_SESSION_HOURS=12

API_KEY=你的模型 API Key
MODEL_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
MODEL_NAME=qwen-max
COOKIES_STR=闲鱼网页版请求里的完整 Cookie 字符串

TOGGLE_KEYWORDS=。
SIMULATE_HUMAN_TYPING=False
LOG_LEVEL=INFO
MANUAL_MODE_TIMEOUT=3600
MESSAGE_EXPIRE_TIME=300000
HEARTBEAT_INTERVAL=15
HEARTBEAT_TIMEOUT=5
TOKEN_REFRESH_INTERVAL=3600
TOKEN_RETRY_INTERVAL=300
WEBUI_PUBLIC_BASE_URL=
```

2. 启动 WebUI：

```bash
python -m uvicorn app.main:app --host 127.0.0.1 --port 8080
```

访问：

```text
http://127.0.0.1:8080
```

3. 用 `admin / changepassword` 登录并修改密码，然后在 WebUI 顶部点击“启动”，由控制台启动机器人进程。

## Docker Compose 部署

```bash
cd xianyu_webui
copy .env.example app.env
copy compose.env.example .env
```

可以先不手写 WebUI 安全项，服务会自动生成默认管理员配置。启动后用 `admin / changepassword` 完成一次登录并强制改密，然后在「运行配置」页补齐模型配置和闲鱼 Cookie：

```bash
docker compose up -d --build
docker logs -f xianyu-webui
```

默认端口由 `xianyu_webui/.env` 中的 `WEBUI_HOST_PORT` 控制，默认是 `8080`。

生产环境建议：

- 放在 Nginx、Caddy 或 Traefik 等 HTTPS 反向代理后面
- 设置 `WEBUI_COOKIE_SECURE=true`
- 不要把裸 HTTP WebUI 直接暴露到公网
- 妥善保管 `.env`、`data/` 和 `logs/`

## WebUI 使用指南

### 1. 顶部运行控制

顶部状态栏显示机器人进程状态，并提供：

- 启动：启动后台机器人进程
- 重启：停止后重新启动
- 停止：停止后台机器人进程
- 退出：退出 WebUI 登录会话

机器人启动前，WebUI 会检查必填配置：

- `API_KEY`
- `COOKIES_STR`
- `MODEL_BASE_URL`
- `MODEL_NAME`

### 2. 会话工作台

会话页是日常客服入口：

- 左侧自动加载最近会话
- 右侧显示选中会话的消息内容
- 支持 AI 自动 / 人工接管切换
- 支持人工发送文本
- 支持发送图片 URL
- 支持本地浏览上传和拖拽上传图片

人工发送消息后，WebUI 会把消息写入 `outbound_commands` 队列。机器人进程通过闲鱼 WebSocket 代发，并把状态更新为 `pending`、`processing`、`sent` 或 `failed`。

如果买家需要访问 WebUI 本地上传图片，必须配置：

```env
WEBUI_PUBLIC_BASE_URL=https://你的公网域名
```

未配置时，本地上传图片可以在 WebUI 中保存和预览，但机器人不能把相对路径图片发给买家。

### 3. 关键词规则

关键词规则会在普通 LLM 回复前优先匹配。规则支持：

- 启用 / 停用
- 优先级
- 限定商品 ID
- 关键词列表
- 匹配方式：包含、完全等于、正则
- 动作：固定回复、指定方向回复、发送图片
- 指定专家：普通客服、议价专家、技术答疑

常见用法：

- 邮寄、自提、发货类关键词：指定普通客服方向，强调平台内下单和履约边界
- 砍价、最低价类关键词：指定议价专家方向，遵守商品底价策略
- 细节图、实拍图类关键词：发送预设图片

### 4. 商品话术

商品话术用于给不同商品维护独立提示信息。WebUI 会自动从运行数据中合并商品目录：

- `items` 商品缓存
- `messages` 中出现过的 `item_id`
- 已保存的商品话术配置

点击商品后，可以按默认模板生成草稿并维护：

- 商品卖点
- 成色 / 瑕疵 / 配件
- 价格策略
- 技术答疑边界
- 物流 / 自提 / 履约
- 售后 / 保修
- 风险与禁忌
- 常见问答
- 额外话术要求

运行时，分类阶段只接收商品共性信息用于分流；回复阶段会按 `price`、`tech`、`default` 只注入对应商品话术。商品专属配置优先级高于通用专家模板和通用商品描述，但不能覆盖全局安全规则。

### 5. 运行配置

运行配置页可在线编辑 `.env` 中的机器人参数。敏感字段留空保存时会保留原值。

常用字段：

| 字段 | 说明 |
| --- | --- |
| `API_KEY` | 模型服务商 API Key |
| `COOKIES_STR` | 闲鱼网页版 Cookie 原始字符串 |
| `MODEL_BASE_URL` | OpenAI-compatible 接口地址 |
| `MODEL_NAME` | 模型名称 |
| `TOGGLE_KEYWORDS` | 卖家发送该内容时切换人工 / AI 接管 |
| `SIMULATE_HUMAN_TYPING` | 是否按回复长度模拟人工输入延迟 |
| `LOG_LEVEL` | 日志级别 |
| `MANUAL_MODE_TIMEOUT` | 人工接管超时秒数 |
| `MESSAGE_EXPIRE_TIME` | 旧消息丢弃阈值，单位毫秒 |
| `WEBUI_PUBLIC_BASE_URL` | 本地上传图片对外访问基地址 |

修改配置后，建议重启机器人使运行时配置重新加载。

### 6. 提示词

提示词页支持在线编辑四类模板：

- `classify_prompt`：意图分类，只负责分类，不生成客服回复
- `default_prompt`：普通客服与履约售后的通用专家壳，具体承诺以商品话术里的履约和售后配置为准
- `price_prompt`：价格与成交条件的通用专家壳，具体底价、优惠和让步策略以商品话术里的价格策略为准
- `tech_prompt`：商品细节与专业答疑的通用专家壳，具体回答边界以商品话术里的技术答疑边界为准

保存后会写入 WebUI 运行态 `xianyu_webui/prompts/*.txt`。重启机器人后生效。

### 7. 记忆治理

记忆治理页用于按会话物理清除模型上下文记忆：

- 自动加载最近会话
- 支持按 chat_id、用户 ID、商品 ID、消息内容搜索
- 显示消息数、议价次数、商品 ID、用户 ID 和最近消息时间
- 支持删除对应会话消息和议价计数
- 记录删除审计事件

删除是物理删除，操作前请确认会话。

### 8. 日志

日志页默认读取最近 200 行运行日志，用于排查：

- WebSocket 连接失败
- Cookie 失效
- Token 刷新失败
- LLM 调用失败
- 图片发送失败
- 关键词规则命中情况
- 出站消息队列失败原因

## 直接运行机器人

如果不使用 WebUI，也可以在根目录直接运行：

```bash
copy .env.example .env
pip install -r requirements.txt
python main.py
```

根目录 `.env` 需要至少包含：

```env
API_KEY=你的模型 API Key
COOKIES_STR=闲鱼网页版请求里的完整 Cookie 字符串
MODEL_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
MODEL_NAME=qwen-max
```

如需自定义提示词，可在根目录 `prompts/` 下创建：

```text
classify_prompt.txt
default_prompt.txt
price_prompt.txt
tech_prompt.txt
```

未创建时会读取对应 `*_prompt_example.txt` 模板。

## 本地隔离测试

不连接闲鱼平台时，可以使用 `local_test/` 做本地对话测试：

```bash
python local_test/create_config.py
python local_test/run_local.py
```

本地测试配置参考：

- `local_test/.env.example`
- `local_test/config.json.example`

## 数据文件说明

WebUI 模式下的主要数据文件：

| 文件 | 说明 |
| --- | --- |
| `xianyu_webui/data/chat_history.db` | 消息、商品缓存、议价次数、会话状态、出站队列、记忆审计 |
| `xianyu_webui/data/keyword_rules.json` | WebUI 关键词规则 |
| `xianyu_webui/data/product_profiles.json` | 商品专属话术 |
| `xianyu_webui/static/uploads/` | 本地上传图片 |
| `xianyu_webui/logs/` | 日志 |

这些文件属于运行态数据，默认不应提交到 Git。

## 安全与合规

- 本项目仅供学习、研究和自动化能力验证使用
- 不要引导买家离开平台交易
- 不要在提示词或规则中要求模型输出微信、QQ、支付宝、银行卡等线下联系方式
- 公网部署必须使用 HTTPS
- Cookie、API Key、数据库和日志都可能包含敏感信息，请勿公开
- 若闲鱼 Cookie 失效，需要重新从网页版复制 Cookie 并更新配置

## 常见问题

### WebUI 可以登录，但机器人启动失败

检查运行配置页是否缺少必填项，尤其是 `API_KEY`、`COOKIES_STR`、`MODEL_BASE_URL` 和 `MODEL_NAME`。

### 机器人没有回复买家

检查：

- 日志页是否有 WebSocket 连接错误
- Cookie 是否失效
- 当前会话是否处于人工接管
- 关键词规则是否命中但回复内容为空
- 消息是否超过 `MESSAGE_EXPIRE_TIME`

### 本地上传图片不能发给买家

配置 `WEBUI_PUBLIC_BASE_URL`，并确保该地址能被买家客户端访问。仅本机路径或内网地址不能作为买家可访问图片。

### 修改提示词后没有生效

提示词保存后需要重启机器人。WebUI 保存的是 `xianyu_webui/prompts/*.txt`，根目录直接运行时使用的是根目录 `prompts/*.txt`。

## 开发检查

常用检查命令：

```bash
python -m py_compile main.py XianyuAgent.py context_manager.py xianyu_webui/app/main.py xianyu_webui/app/memory_store.py xianyu_webui/app/product_store.py xianyu_webui/app/rule_store.py
python -m unittest tests.test_memory_store
node --check xianyu_webui/static/app.js
git diff --check
```

