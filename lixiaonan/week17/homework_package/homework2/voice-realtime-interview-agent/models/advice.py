"""面试教练建议的数据模型；输出中刻意不含任何分数或回答状态字段。"""
from pydantic import BaseModel, Field

from .common import FlexibleModel


class QuestionAdvice(BaseModel):
    """单道题的逐题建议；index 与归档题目序号一一对应。"""
    index: int
    question: str = ""
    asked: bool = True
    what_worked: str = ""
    what_to_improve: str = ""
    example_answer_points: list[str] = Field(default_factory=list)


class InterviewAdvice(FlexibleModel):
    """一场面试的完整建议；也是 advice.json 的缓存形态。"""
    available: bool = False
    model: str = ""
    generated_at: str = ""
    evaluation_available: bool = True
    overall_summary: str = ""
    strengths: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)
    question_advice: list[QuestionAdvice] = Field(default_factory=list)
    practice_plan: list[str] = Field(default_factory=list)
    disclaimer: str = "本建议基于本场转写与评分结果，用于练习复盘，不构成录用结论。"
    error: str = ""
