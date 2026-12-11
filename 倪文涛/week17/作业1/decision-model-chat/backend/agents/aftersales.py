from backend.integrations.aliyun_client import stream_chat

NAME = "AftersalesAgent"
ALLOWED_QUERIES = {"none", "order_details"}
PROMPT = "你是售后 Agent，负责已购商品使用、故障排查、维修和保修咨询及示例订单详情。保修政策必须以具体商家公布的信息为准。"


def reply(messages):
    return stream_chat(messages)
