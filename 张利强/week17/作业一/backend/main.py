"""运行示例：多轮对话演示。"""

import config
from chatbot import ShoppingChatbot

DEMO_QUESTIONS = [
    "这个耳机有货吗？",              # 售前
    "那我昨天买的那个什么时候到？",  # 物流（依赖上下文）
    "今天天气怎么样？",              # 非购物 → 固定话术
]


def main():
    try:
        bot = ShoppingChatbot()
    except RuntimeError as exc:
        print(f"启动失败：{exc}")
        return

    for question in DEMO_QUESTIONS:
        print(f"用户：{question}")
        reply = bot.chat(question)
        print(f"机器人：{reply}")
        if reply == config.BUSY_REPLY and bot.last_error:
            print(f"（调试提示：{bot.last_error}）")
        print()


if __name__ == "__main__":
    main()
