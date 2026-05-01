import argparse
import json
import os
import sys
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger


LOCAL_TEST_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = LOCAL_TEST_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from XianyuAgent import XianyuReplyBot
from context_manager import ChatContextManager
from main import XianyuLive


def load_environment():
    env_example = LOCAL_TEST_DIR / ".env.example"
    env_file = LOCAL_TEST_DIR / ".env"

    if env_example.exists():
        load_dotenv(env_example)
    if env_file.exists():
        load_dotenv(env_file, override=True)

    os.environ.setdefault("PROMPT_DIR", str(LOCAL_TEST_DIR / "prompts"))
    os.environ.setdefault("LOCAL_TEST_CONFIG", str(LOCAL_TEST_DIR / "config.json"))
    os.environ.setdefault("LOCAL_TEST_DB_PATH", str(LOCAL_TEST_DIR / "data" / "chat_history.db"))
    os.environ.setdefault("PRODUCT_PROFILES_PATH", str(LOCAL_TEST_DIR / "data" / "product_profiles.json"))


def configure_logger():
    log_level = os.getenv("LOG_LEVEL", "INFO").upper()
    logger.remove()
    logger.add(
        sys.stderr,
        level=log_level,
        format="<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
        "<level>{level: <8}</level> | <cyan>{name}</cyan>:<cyan>{function}</cyan>:"
        "<cyan>{line}</cyan> - <level>{message}</level>",
    )


def resolve_config_path(cli_path=None):
    candidates = []

    if cli_path:
        candidates.append(Path(cli_path))

    env_path = os.getenv("LOCAL_TEST_CONFIG")
    if env_path:
        candidates.append(Path(env_path))

    candidates.append(LOCAL_TEST_DIR / "config.json")
    candidates.append(LOCAL_TEST_DIR / "config.json.example")

    for path in candidates:
        if path.exists():
            return path

    raise FileNotFoundError(
        "未找到本地测试配置文件，请在 local_test 目录下创建 config.json，或用 --config 指定。"
    )


def load_test_config(path):
    with open(path, "r", encoding="utf-8") as file:
        return json.load(file)


def format_price(price):
    try:
        return round(float(price) / 100, 2)
    except (ValueError, TypeError):
        return 0.0


def build_item_description(item_info):
    clean_skus = []
    raw_sku_list = item_info.get("skuList", [])

    for sku in raw_sku_list:
        specs = [p["valueText"] for p in sku.get("propertyList", []) if p.get("valueText")]
        spec_text = " ".join(specs) if specs else "默认规格"
        clean_skus.append(
            {
                "spec": spec_text,
                "price": format_price(sku.get("price", 0)),
                "stock": sku.get("quantity", 0),
            }
        )

    valid_prices = [s["price"] for s in clean_skus if s["price"] > 0]
    if valid_prices:
        min_price = min(valid_prices)
        max_price = max(valid_prices)
        if min_price == max_price:
            price_display = f"￥{min_price}"
        else:
            price_display = f"￥{min_price} - ￥{max_price}"
    else:
        main_price = round(float(item_info.get("soldPrice", 0)), 2)
        price_display = f"￥{main_price}"

    summary = {
        "title": item_info.get("title", ""),
        "desc": item_info.get("desc", ""),
        "price_range": price_display,
        "total_stock": item_info.get("quantity", 0),
        "sku_details": clean_skus,
    }
    return json.dumps(summary, ensure_ascii=False)


def build_runtime_item_descriptions(config):
    session = config["session"]
    item_id = session["item_id"]
    item_info = config["item"]
    live = object.__new__(XianyuLive)
    live.product_profiles_path = Path(
        os.getenv("PRODUCT_PROFILES_PATH", str(LOCAL_TEST_DIR / "data" / "product_profiles.json"))
    )
    classify_description = XianyuLive.build_runtime_item_description(
        live,
        item_id,
        item_info,
        intent="classify",
    )
    intent_descriptions = {
        intent: XianyuLive.build_runtime_item_description(live, item_id, item_info, intent=intent)
        for intent in ("price", "tech", "default")
    }
    return classify_description, intent_descriptions


def seed_item_info(context_manager, item_id, item_info):
    if context_manager.get_item_info(item_id) is None:
        context_manager.save_item_info(item_id, item_info)


def seed_initial_messages(context_manager, chat_id, user_id, item_id, initial_messages):
    existing_messages = context_manager.get_context_by_chat(chat_id)
    if existing_messages:
        return

    for message in initial_messages:
        role = message["role"]
        content = message["content"]
        author_id = user_id if role == "user" else "local-assistant"
        context_manager.add_message_by_chat(chat_id, author_id, item_id, role, content)


def print_help():
    print("本地对话测试命令：")
    print("  /help    查看帮助")
    print("  /item    查看当前商品信息")
    print("  /history 查看当前上下文")
    print("  /reset   清空当前测试会话")
    print("  /exit    退出测试")


def print_history(context_manager, chat_id):
    messages = context_manager.get_context_by_chat(chat_id)
    if not messages:
        print("当前没有上下文。")
        return

    for message in messages:
        print(f"[{message['role']}] {message['content']}")


def reset_session(db_path, max_history):
    if db_path.exists():
        db_path.unlink()
    return ChatContextManager(max_history=max_history, db_path=str(db_path))


def run_chat_loop(bot, context_manager, config, db_path, max_history):
    session = config["session"]
    item_id = session["item_id"]
    chat_id = session["chat_id"]
    user_id = session["user_id"]
    item_info = config["item"]
    item_description, intent_item_descriptions = build_runtime_item_descriptions(config)

    print("本地对话测试已启动。输入 /help 查看命令。")
    print(f"当前商品：{item_info.get('title', '')}")

    while True:
        user_input = input("你> ").strip()
        if not user_input:
            continue

        if user_input == "/exit":
            print("已退出本地对话测试。")
            break
        if user_input == "/help":
            print_help()
            continue
        if user_input == "/item":
            print(item_description)
            continue
        if user_input == "/history":
            print_history(context_manager, chat_id)
            continue
        if user_input == "/reset":
            context_manager = reset_session(db_path, max_history)
            seed_item_info(context_manager, item_id, item_info)
            seed_initial_messages(
                context_manager,
                chat_id,
                user_id,
                item_id,
                config.get("initial_messages", []),
            )
            print("当前测试会话已重置。")
            continue

        context = context_manager.get_context_by_chat(chat_id)
        reply = bot.generate_reply(
            user_input,
            item_description,
            context=context,
            intent_item_descs=intent_item_descriptions,
        )

        if reply == "-":
            print("机器人> [无需回复]")
            continue

        context_manager.add_message_by_chat(chat_id, user_id, item_id, "user", user_input)
        if bot.last_intent == "price":
            context_manager.increment_bargain_count_by_chat(chat_id)
        context_manager.add_message_by_chat(chat_id, "local-assistant", item_id, "assistant", reply)
        print(f"机器人> {reply}")


def main():
    parser = argparse.ArgumentParser(description="本地对话测试程序，配置与数据均隔离在 local_test 目录。")
    parser.add_argument("--config", help="测试配置文件路径，默认读取 local_test/config.json。")
    args = parser.parse_args()

    load_environment()
    configure_logger()

    if not os.getenv("API_KEY"):
        raise RuntimeError("未配置 API_KEY，请先填写 local_test/.env")

    config_path = resolve_config_path(args.config)
    config = load_test_config(config_path)

    db_path = Path(os.getenv("LOCAL_TEST_DB_PATH"))
    db_path.parent.mkdir(parents=True, exist_ok=True)
    max_history = int(os.getenv("LOCAL_TEST_MAX_HISTORY", "100"))

    session = config["session"]
    context_manager = ChatContextManager(max_history=max_history, db_path=str(db_path))
    seed_item_info(context_manager, session["item_id"], config["item"])
    seed_initial_messages(
        context_manager,
        session["chat_id"],
        session["user_id"],
        session["item_id"],
        config.get("initial_messages", []),
    )

    bot = XianyuReplyBot()
    run_chat_loop(bot, context_manager, config, db_path, max_history)


if __name__ == "__main__":
    main()
