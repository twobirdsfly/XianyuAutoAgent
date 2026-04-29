# 本地测试环境

这个目录用于和正式项目隔离的本地对话测试。

## 目录说明

- `.env.example`：本地测试模型配置示例
- `config.json.example`：本地商品与会话配置示例
- `create_config.py`：交互式生成 `config.json`
- `prompts/`：本地测试专用 prompt
- `data/`：本地测试数据库目录
- `run_chat.py`：本地对话测试入口
- `run_local.py`：`run_chat.py` 的简化入口

## 使用方式

1. 复制 `.env.example` 为 `.env`
2. 运行交互式配置脚本：

```bash
python local_test/create_config.py
```

3. 启动本地测试：

```bash
python local_test/run_local.py
```
