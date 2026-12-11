from fastapi import FastAPI

from backend.api.chat import router

app = FastAPI(title="Jev 购物对话机器人", version="0.1.0", description="课程演示：只读模拟订单与流式回复")
app.include_router(router)
