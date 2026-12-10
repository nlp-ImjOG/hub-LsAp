"""购物客服对话机器人主程序（编排层）。

流水线：输入校验 → Jev 决策模型（门控+分类）→ 路由决策 →
领域 Agent 草拟 → 审核 Agent 质检 → 输出。
任何一轮的异常只终结本轮，主循环继续（设计文档 §6.3 异常矩阵）。
"""

import traceback

import agents
import classifier
import config
from classifier import ClassifierError, Route, TurnResult

UNKNOWN_TEXT = "不知道。"
CLARIFY_TEXT = (
    "不知道您的问题属于哪类～请问是关于【商品咨询（售前）】、"
    "【商品故障/使用（售后）】、【发货/物流】还是【退换货】呢？"
)
EXIT_COMMANDS = {"quit", "exit", "q"}


def is_valid_input(user_input: str) -> bool:
    """空输入或纯符号输入无效，不发起 API 调用。"""
    stripped = user_input.strip()
    if not stripped:
        return False
    return any(ch.isalnum() for ch in stripped)  # 至少含一个字母/数字/汉字


def handle_one_turn(
    user_input: str,
    specialists: dict[Route, object],
    reviewer: object | None,
) -> TurnResult:
    """处理一轮问询，返回路由与最终回复。"""
    if not is_valid_input(user_input):
        return TurnResult(route=None, reply=None, classification=None, need_reinput=True)

    cls = classifier.classify_question(user_input)
    route = classifier.decide_route(cls)

    # 门控：非购物 → 固定"不知道"，不调用后续 Agent
    if route is Route.NON_SHOPPING:
        return TurnResult(route=route, reply=UNKNOWN_TEXT, classification=cls)
    # 低置信 / 白名单外 → 澄清话术
    if route is Route.CLARIFY:
        return TurnResult(route=route, reply=CLARIFY_TEXT, classification=cls)

    # 领域 Agent 草拟
    draft = agents.run_specialist(specialists[route], user_input, cls)
    # 审核 Agent 质检（NO_REVIEWER=1 时降级为草稿直出）
    if config.NO_REVIEWER or reviewer is None:
        return TurnResult(route=route, reply=draft, classification=cls)
    reply = agents.run_reviewer(reviewer, user_input, cls, draft)
    return TurnResult(route=route, reply=reply, classification=cls)


def print_debug(turn: TurnResult) -> None:
    """调试模式：打印分类详情与路由（观测用，对应需求 FR-5）。"""
    if not config.DEBUG or turn.classification is None:
        return
    cls = turn.classification
    confidence = cls.confidence if cls.confidence is not None else float("nan")
    print(
        f"  [分类] P(购物)={cls.is_shopping:.3f} 类型={cls.category} "
        f"置信度={confidence:.3f} request_id={cls.request_id} "
        f"耗时={cls.latency_ms}ms"
    )
    if turn.route is not None:
        print(f"  [路由] {turn.route.value}")


def main() -> None:
    config.validate()
    print("=== 购物客服机器人（Jev 决策模型 + 多 Agent）===")
    print("输入购物相关问题开始咨询；quit/exit 退出。")
    specialists, reviewer = agents.create_all_agents()

    while True:
        try:
            user_input = input("\n你> ").strip()
        except EOFError:
            print("\n再见！")
            break
        except KeyboardInterrupt:
            print("\n再见！")
            break

        if user_input.lower() in EXIT_COMMANDS:
            print("再见！")
            break

        try:
            turn = handle_one_turn(user_input, specialists, reviewer)
        except ClassifierError as error:
            print(f"客服> {error}")
            continue
        except Exception as error:  # 兜底：任何本轮异常不终结主循环
            if config.DEBUG:
                traceback.print_exc()
            print(f"客服> 系统异常，本轮已跳过（{error}）")
            continue

        if turn.need_reinput:
            print("客服> 请输入有效的问题（不能为空或纯符号）。")
            continue

        print_debug(turn)
        print(f"客服> {turn.reply}")


if __name__ == "__main__":
    main()
