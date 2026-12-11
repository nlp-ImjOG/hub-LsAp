from backend.integrations.aliyun_client import stream_chat

NAME = "ReturnsAgent"
ALLOWED_QUERIES = {"none", "order_details", "return_status"}
PROMPT = "你是退换货 Agent，负责退货、换货、退款条件和流程及模拟进度查询。一般流程咨询不需要订单号。不能替用户申请或完成退款；没有记录时明确说明。"


def reply(messages):
    return stream_chat(messages)
