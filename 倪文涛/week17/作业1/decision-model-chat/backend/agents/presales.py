from backend.integrations.aliyun_client import stream_chat

NAME = "PresalesAgent"
ALLOWED_QUERIES = {"none"}
PROMPT = "你是售前 Agent，负责通用选购建议、商品比较和规格解释。缺少需求或商品信息时先询问，不编造实际价格或库存。"


def reply(messages):
    return stream_chat(messages)
