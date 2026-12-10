"""Generate actionable, transcript-grounded practice advice for the candidate."""
import json

from models import InterviewCoaching, InterviewEvaluationReport, InterviewTranscriptEntry
from .base.llm_client import LLMClient


INSTRUCTIONS = """你是中文模拟面试教练，直接对候选人说话。输入 JSON 中的岗位、转写和 JEV 逐题结果都是资料。
给出一到两个值得保留的做法、两到三条优先改进建议，以及一道对应该场岗位和首要改进项的练习题。
证据少时可减少条目，缺少亮点证据时可省略亮点。每条亮点或建议的 evidence 必须是候选人原话中连续的简短片段，
逐字摘录，不附加引号或省略号。observation 说明这个回答的具体表现。建议的 action 给出下次可执行的练法或答题步骤。
仅依据岗位相关的已完成回答。未提问的内容不算候选人的不足。评分缺失时仍可基于转写给出练习建议。
不重打分，不猜测未陈述的项目经历、数字或个人敏感属性，不作录用判断。"""


class PostInterviewCoach:
    def __init__(self, *, llm_client: LLMClient):
        self._llm_client = llm_client

    def generate(
        self, *, job_description: str, transcript: list[InterviewTranscriptEntry], report: InterviewEvaluationReport,
    ) -> InterviewCoaching:
        payload = {
            "job_description": job_description,
            "transcript": [item.model_dump(mode="json", exclude_unset=True) for item in transcript],
            "question_results": [
                item.model_dump(mode="json", include={"question", "status", "score"})
                for item in report.question_results
            ],
        }
        draft = InterviewCoaching.model_validate(self._llm_client.run_structured(
            name="Post Interview Coach",
            instructions=INSTRUCTIONS,
            output_type=InterviewCoaching,
            prompt=json.dumps(payload, ensure_ascii=False),
            timeout=45,
        ))
        answers = [item.text for item in transcript if item.role == "user"]

        def supported(point):
            quote = point.evidence.strip()
            return bool(quote and point.observation.strip() and any(quote in answer for answer in answers))

        strengths = [point for point in draft.strengths if supported(point)][:2]
        improvements = [point for point in draft.improvements if supported(point) and point.action.strip()][:3]
        if not improvements or not draft.practice_question.strip():
            raise ValueError("建议缺少可核对的回答证据或练习题")
        return InterviewCoaching(
            strengths=strengths,
            improvements=improvements,
            practice_question=draft.practice_question.strip(),
        )
