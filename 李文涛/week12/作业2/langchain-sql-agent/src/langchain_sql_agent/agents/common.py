"""LangChain ChatOpenAI 客户端和结构化输出封装。"""

from __future__ import annotations

from typing import TypeVar

from langchain_openai import ChatOpenAI
from pydantic import BaseModel

from ..config import settings

T = TypeVar("T", bound=BaseModel)


def structured_call(schema: type[T], system: str, prompt: str, *, summary=False) -> T:
    model = settings.summary_model if summary else settings.primary_model
    llm = ChatOpenAI(
        model=model,
        temperature=0,
        api_key=None,
        base_url=settings.base_url,
    ).with_structured_output(schema)
    result = llm.invoke([("system", system), ("human", prompt)])
    return result if isinstance(result, schema) else schema.model_validate(result)
