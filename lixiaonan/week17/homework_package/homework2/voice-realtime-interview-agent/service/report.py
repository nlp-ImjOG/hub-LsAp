"""Build the user-facing report from normalized JEV evaluation results."""
from typing import Union

from models import InterviewEvaluationReport, InterviewQuestion, JEVResult

from agent.post_interview_scoring import DIMENSION_LABELS, equal_weight_overall


def assemble_interview_report(questions: list[Union[InterviewQuestion, str]], jev_result: JEVResult) -> InterviewEvaluationReport:
    scores = jev_result.scores
    statuses = jev_result.answer_statuses
    question_results = []
    for index, item in enumerate(questions, 1):
        if isinstance(item, InterviewQuestion):
            question, category = item.question, item.category
        else:
            question, category = item, ""
        status_item = statuses.get(f"q{index}")
        score_item = scores.get(f"q{index}")
        question_results.append({
            "question": question,
            "category": category,
            "status": status_item.status if status_item else "unknown",
            "score": score_item.score if score_item else None,
        })
    dimension_scores = [
        {"dimension": label, "score": scores[key].score}
        for key, label in DIMENSION_LABELS.items()
        if key in scores
    ]
    # 与进程内评分共用口径：可用维度等权平均，缺维度时重归一。
    overall_score = equal_weight_overall(scores)
    model_overall = scores.get("overall")
    return InterviewEvaluationReport(
        overall_score=overall_score,
        model_overall_score=model_overall.score if model_overall else None,
        dimension_scores=dimension_scores,
        question_results=question_results,
        jev=jev_result,
    )
