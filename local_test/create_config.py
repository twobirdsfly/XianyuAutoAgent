import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path


LOCAL_TEST_DIR = Path(__file__).resolve().parent
OUTPUT_PATH = LOCAL_TEST_DIR / "config.json"


def prompt_text(label, meaning, default=None, allow_empty=False):
    while True:
        prompt = f"{label}\n含义: {meaning}"
        if default is not None:
            prompt += f"\n默认值: {default}"
        prompt += "\n> "

        value = input(prompt).strip()
        if not value:
            if default is not None:
                return default
            if allow_empty:
                return ""
            print("该项不能为空，请重新输入。\n")
            continue
        return value


def prompt_int(label, meaning, default=None, minimum=None):
    while True:
        raw = prompt_text(label, meaning, default=str(default) if default is not None else None)
        try:
            value = int(raw)
        except ValueError:
            print("请输入整数。\n")
            continue
        if minimum is not None and value < minimum:
            print(f"请输入不小于 {minimum} 的整数。\n")
            continue
        return value


def prompt_price_yuan_to_fen(label, meaning, default=None):
    while True:
        raw = prompt_text(label, meaning, default=str(default) if default is not None else None)
        try:
            value = Decimal(raw)
        except InvalidOperation:
            print("请输入合法金额，例如 2599 或 2599.00。\n")
            continue
        if value < 0:
            print("金额不能小于 0。\n")
            continue
        fen = int((value * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        return fen


def prompt_yes_no(label, meaning, default=True):
    default_text = "y" if default else "n"
    while True:
        raw = prompt_text(label, meaning, default=default_text).lower()
        if raw in {"y", "yes"}:
            return True
        if raw in {"n", "no"}:
            return False
        print("请输入 y 或 n。\n")


def collect_properties():
    properties = []
    print("\n开始填写当前 SKU 的规格项。至少建议填 1 项，例如颜色、容量。")
    while True:
        value_text = prompt_text(
            "请输入一个规格值",
            "会写入 propertyList[].valueText，并在运行时拼成模型看到的 SKU 规格文本。",
        )
        properties.append({"valueText": value_text})
        if not prompt_yes_no("是否继续添加这个 SKU 的下一个规格值？", "例如继续补充容量、颜色等。", default=False):
            break
    return properties


def collect_skus():
    skus = []
    print("\n开始填写 SKU 列表。")
    while True:
        print(f"\n正在填写第 {len(skus) + 1} 个 SKU")
        price = prompt_price_yuan_to_fen(
            "请输入 SKU 价格（元）",
            "你输入的是元，脚本会自动转换成配置文件里需要的“分”。",
        )
        quantity = prompt_int(
            "请输入 SKU 库存",
            "会写入 skuList[].quantity。",
            default=1,
            minimum=0,
        )
        properties = collect_properties()
        skus.append(
            {
                "price": price,
                "quantity": quantity,
                "propertyList": properties,
            }
        )
        if not prompt_yes_no("是否继续添加下一个 SKU？", "如果商品有多个规格组合，就继续添加。", default=False):
            break
    return skus


def collect_initial_messages():
    messages = []
    if not prompt_yes_no(
        "是否添加预置对话？",
        "预置对话适合模拟“已经聊过几轮”的场景。注意：只在该 chat_id 第一次建立历史时自动写入。",
        default=True,
    ):
        return messages

    while True:
        print(f"\n正在填写第 {len(messages) + 1} 条预置消息")
        role = prompt_text(
            "请输入消息角色",
            "可选值通常是 user 或 assistant。",
            default="assistant",
        )
        content = prompt_text(
            "请输入消息内容",
            "这条消息会作为初始上下文写入本地会话历史。",
        )
        messages.append({"role": role, "content": content})
        if not prompt_yes_no("是否继续添加下一条预置消息？", "可连续添加多条，形成完整上下文。", default=False):
            break
    return messages


def build_config():
    print("开始生成 local_test/config.json")
    print("脚本会逐项说明配置含义，并在最后写出配置文件。\n")

    chat_id = prompt_text(
        "请输入 session.chat_id",
        "会话 ID。相同 chat_id 会复用同一段上下文历史。切换场景但还用同一个 chat_id 时，通常需要 /reset。",
        default="local-test-chat",
    )
    user_id = prompt_text(
        "请输入 session.user_id",
        "本地买家 ID，只用于区分消息归属。",
        default="local-buyer-001",
    )
    item_id = prompt_text(
        "请输入 session.item_id",
        "本地商品 ID，会和商品信息绑定保存到本地数据库。",
        default="local-item-001",
    )

    title = prompt_text(
        "请输入 item.title",
        "商品标题，模型会把它当作核心商品信息。",
    )
    desc = prompt_text(
        "请输入 item.desc",
        "商品描述，建议写成色、配件、保修、发货等关键信息。",
    )
    sold_price = prompt_int(
        "请输入 item.soldPrice（元）",
        "主价格，直接按“元”填写，例如 2599。",
        default=0,
        minimum=0,
    )
    quantity = prompt_int(
        "请输入 item.quantity",
        "商品总库存。",
        default=1,
        minimum=0,
    )

    skus = collect_skus()
    initial_messages = collect_initial_messages()

    return {
        "session": {
            "chat_id": chat_id,
            "user_id": user_id,
            "item_id": item_id,
        },
        "item": {
            "title": title,
            "desc": desc,
            "soldPrice": sold_price,
            "quantity": quantity,
            "skuList": skus,
        },
        "initial_messages": initial_messages,
    }


def write_config(config):
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def print_summary(config):
    print("\n配置已生成：")
    print(OUTPUT_PATH)
    print(f"会话 ID: {config['session']['chat_id']}")
    print(f"商品标题: {config['item']['title']}")
    print(f"SKU 数量: {len(config['item'].get('skuList', []))}")
    print(f"预置消息数量: {len(config.get('initial_messages', []))}")
    print("\n提示：")
    print("- 如果你修改了 initial_messages，但历史已经存在，请先在聊天里执行 /reset。")
    print("- 之后可直接运行 python local_test/run_local.py")


def main():
    if OUTPUT_PATH.exists():
        overwrite = prompt_yes_no(
            "检测到 local_test/config.json 已存在，是否覆盖？",
            "选择 n 会直接退出，不会改动现有配置。",
            default=False,
        )
        if not overwrite:
            print("已取消生成配置。")
            return

    config = build_config()
    write_config(config)
    print_summary(config)


if __name__ == "__main__":
    main()
