from backend.integrations.aliyun_client import stream_chat

NAME = "LogisticsAgent"
ALLOWED_QUERIES = {"none", "order_details", "logistics_status"}
PROMPT = "你是物流 Agent，负责发货、配送、签收异常和模拟物流查询。只能根据本轮查询结果陈述状态，不能编造到货时间或联系快递员的结果。"


def reply(messages):
    return stream_chat(messages)
