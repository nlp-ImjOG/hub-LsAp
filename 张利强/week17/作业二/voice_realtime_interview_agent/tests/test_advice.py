import time

from agent.post_interview_advisor import (
    InterviewAdviceOutput,
    PostInterviewAdvisor,
    format_transcript,
    validate_citations,
)
from models import AdviceItem, AdviceQuote, InterviewEvaluationReport, InterviewTranscriptEntry


class FakeLLM:
    def __init__(self, output):
        self.output = output
        self.model = "fake-model"
        self.prompts = []

    def run_structured(self, *, name, instructions, output_type, prompt="", input_content=None):
        self.prompts.append(prompt)
        return self.output


TRANSCRIPT = [
    InterviewTranscriptEntry(
        role="user",
        text="我在上一家公司负责推荐系统的排序模块，点击率提升了 12%。",
        ts="2026-12-10T10:01:00Z",
    ),
    InterviewTranscriptEntry(role="assistant", text="请具体说说你负责的部分。", ts="2026-12-10T10:01:05Z"),
]


def test_validate_citations_keeps_only_candidate_quotes_and_backfills_ts():
    items = [AdviceItem(
        title="项目证据具体",
        detail="能说明个人贡献和结果",
        quotes=[
            AdviceQuote(ts="", text="点击率提升了 12%"),
            AdviceQuote(ts="", text="请具体说说你负责的部分。"),
            AdviceQuote(ts="", text="完全编造的一句话"),
        ],
    )]
    kept, dropped = validate_citations(items, TRANSCRIPT)
    assert dropped == 2
    assert kept[0].quotes == [AdviceQuote(ts="2026-12-10T10:01:00Z", text="点击率提升了 12%")]


def test_validate_citations_limits_quotes_per_item():
    item = AdviceItem(title="t", detail="d", quotes=[
        AdviceQuote(ts="", text="排序模块"),
        AdviceQuote(ts="", text="点击率提升了 12%"),
    ])
    kept, dropped = validate_citations([item], TRANSCRIPT, max_per_item=1)
    assert len(kept[0].quotes) == 1
    assert dropped == 1


def test_validate_citations_returns_exact_original_slice():
    transcript = [
        InterviewTranscriptEntry(
            role="user",
            text="我 负责排序模块，点击率提升了 12%。",
            ts="2026-12-10T10:02:00Z",
        ),
    ]
    item = AdviceItem(
        title="证据具体",
        detail="有结果",
        quotes=[AdviceQuote(ts="", text="负责排序模块， 点击率提升了 12%。")],
    )
    kept, dropped = validate_citations([item], transcript)
    assert dropped == 0
    assert kept[0].quotes[0].text == "负责排序模块，点击率提升了 12%。"
    assert kept[0].quotes[0].ts == "2026-12-10T10:02:00Z"


def test_generate_returns_available_advice_with_model_name():
    output = InterviewAdviceOutput(
        summary="整体有项目经验，但证据不够量化。",
        improvements=[AdviceItem(
            title="补充量化结果",
            detail="缺少指标口径",
            action="补充前后对比",
            quotes=[AdviceQuote(ts="", text="排序模块")],
        )],
    )
    advisor = PostInterviewAdvisor(FakeLLM(output))
    advice = advisor.generate(
        job_description="推荐算法工程师",
        candidate_resume="简历",
        transcript=TRANSCRIPT,
        report=InterviewEvaluationReport(),
    )
    assert advice.available is True
    assert advice.model == "fake-model"
    assert advice.evidence_basis == "transcript_only"
    assert advice.improvements[0].quotes[0].ts == "2026-12-10T10:01:00Z"


def test_generate_degrades_when_llm_raises():
    class Broken:
        model = "broken"

        def run_structured(self, **kwargs):
            raise TimeoutError("model timeout")

    advice = PostInterviewAdvisor(Broken()).generate(
        job_description="",
        candidate_resume="",
        transcript=TRANSCRIPT,
        report=InterviewEvaluationReport(),
        timeout_seconds=1,
    )
    assert advice.available is False
    assert "timeout" in advice.error


def test_generate_degrades_when_llm_raises_without_message():
    class Broken:
        model = "broken"

        def run_structured(self, **kwargs):
            raise RuntimeError()

    advice = PostInterviewAdvisor(Broken()).generate(
        job_description="",
        candidate_resume="",
        transcript=TRANSCRIPT,
        report=InterviewEvaluationReport(),
        timeout_seconds=1,
    )
    assert advice.available is False
    assert advice.error == "RuntimeError"


def test_generate_returns_on_timeout():
    class Slow:
        model = "slow"

        def run_structured(self, **kwargs):
            time.sleep(0.3)
            raise AssertionError("should not be awaited")

    started = time.monotonic()
    advice = PostInterviewAdvisor(Slow(), timeout_seconds=0.05).generate(
        job_description="",
        candidate_resume="",
        transcript=TRANSCRIPT,
        report=InterviewEvaluationReport(),
    )
    elapsed = time.monotonic() - started
    assert advice.available is False
    assert advice.error
    assert elapsed < 0.25


def test_format_transcript_labels_roles():
    text = format_transcript(TRANSCRIPT)
    assert "候选人" in text and "面试官" in text
    assert "2026-12-10T10:01:00Z" in text
