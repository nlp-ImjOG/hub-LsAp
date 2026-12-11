import json
import logging
import re
from contextlib import closing

from backend.agents import AGENTS, COMMON_PROMPT, decision
from backend.integrations import mock_store
from backend.integrations.aliyun_client import ServiceError

logger = logging.getLogger(__name__)
ORDER_PATTERN = re.compile(r"(?<![A-Za-z0-9])DEMO[0-9]{4,12}(?![A-Za-z0-9])", re.I)


def prepare(request):
    """All routing/query errors happen before HTTP streaming headers are sent."""
    selected = decision.decide(request)
    route, need = selected.route, selected.data_need
    agent = AGENTS.get(route)
    allowed = agent.ALLOWED_QUERIES if agent else {"none"}
    if need not in allowed:
        raise ServiceError("DECISION_CONFLICT", "分类与查询权限不匹配，请重试。")
    context = request.context.model_dump()
    context["pending_query"] = None
    plan = {"request": request, "route": route, "agent": agent, "context": context,
            "fixed_reply": None, "status": "completed",
            "debug": {"decision": selected.model_dump(), "data_source": None,
                      "order_id": None, "query_result": None}}
    if route == "non_shopping":
        plan["fixed_reply"] = "不知道"
    elif route == "clarify":
        plan.update(fixed_reply="请补充具体问题；如果有多个诉求，请先选择要处理的选购、使用维修、物流或退换货问题。",
                    status="needs_clarification")
    elif need != "none":
        ids = list(dict.fromkeys(x.upper() for x in ORDER_PATTERN.findall(request.message)))
        order_id = ids[0] if len(ids) == 1 else (context["current_order_id"] if not ids else None)
        context["pending_query"] = {"route": route, "data_need": need}
        if len(ids) > 1:
            plan.update(fixed_reply="你提到了多个示例订单，请提供本次要查询的一个订单号。", status="needs_clarification")
        elif order_id is None:
            plan.update(fixed_reply="请提供示例订单号，例如 DEMO1002。这里仅支持演示数据查询。", status="needs_clarification")
        else:
            result = mock_store.query(order_id, need)
            plan["debug"]["order_id"] = order_id
            if result is None:
                plan.update(fixed_reply=f"【演示数据】未找到订单 {order_id}，请检查并提供有效的示例订单号。",
                            status="needs_clarification")
            else:
                plan["debug"].update(data_source="mock", query_result=result)
                context.update(current_order_id=order_id, pending_query=None)
    return plan


def messages_for(plan):
    request = plan["request"]
    facts = {"current_order_id": plan["context"]["current_order_id"],
             "query_result": plan["debug"]["query_result"]}
    return [{"role": "system", "content": COMMON_PROMPT + "\n" + plan["agent"].PROMPT
             + "\n本轮程序提供的数据：" + json.dumps(facts, ensure_ascii=False)},
            *[m.model_dump() for m in request.history], {"role": "user", "content": request.message}]


def events(plan):
    turn_id = plan["request"].turn_id
    agent = plan["agent"]
    yield "meta", {"turn_id": turn_id, "route": plan["route"],
                   "agent": agent.NAME if agent and plan["fixed_reply"] is None else None,
                   "debug": plan["debug"]}
    try:
        if plan["fixed_reply"] is not None:
            yield "delta", {"turn_id": turn_id, "text": plan["fixed_reply"]}
        else:
            with closing(agent.reply(messages_for(plan))) as stream:
                for text in stream:
                    yield "delta", {"turn_id": turn_id, "text": text}
        yield "done", {"turn_id": turn_id, "status": plan["status"], "context": plan["context"],
                       "finish_reason": "fixed_reply" if plan["fixed_reply"] is not None else "stop"}
    except ServiceError as exc:
        yield "error", exc.payload(turn_id)
    except Exception:
        # No raw provider responses, prompts or credentials in logs.
        logger.error("Unexpected generation failure for turn %s", turn_id)
        yield "error", ServiceError("INTERNAL_ERROR", "回复服务异常，请重试。").payload(turn_id)
