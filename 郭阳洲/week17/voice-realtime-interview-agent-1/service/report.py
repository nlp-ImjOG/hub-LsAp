"""Build the user-facing report from normalized JEV evaluation results."""
from typing import Union

from models import InterviewDimensionScore, InterviewEvaluationReport, InterviewQuestion, JEVNormalizedScore, JEVResult

from agent.post_interview_scoring import DIMENSION_LABELS


# Five dimensions have equal default weight; missing JEV dimensions are excluded and
# the remaining weights are renormalized so partial results stay interpretable.
OVERALL_DIMENSION_WEIGHTS = {key: 1.0 for key in DIMENSION_LABELS}


def summarize_dimension_scores(
    scores: dict[str, JEVNormalizedScore],
) -> tuple[list[InterviewDimensionScore], float | None]:
    dimensions = [
        InterviewDimensionScore(dimension=label, score=scores[key].score)
        for key, label in DIMENSION_LABELS.items()
        if key in scores
    ]
    available = [(scores[key].score, weight) for key, weight in OVERALL_DIMENSION_WEIGHTS.items() if key in scores]
    total_weight = sum(weight for _, weight in available)
    overall = round(sum(float(score) * weight for score, weight in available) / total_weight, 1) if total_weight else None
    return dimensions, overall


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
    dimension_scores, overall_score = summarize_dimension_scores(scores)
    model_overall = scores.get("overall")
    return InterviewEvaluationReport(
        overall_score=overall_score,
        model_overall_score=model_overall.score if model_overall else None,
        dimension_scores=dimension_scores,
        question_results=question_results,
        jev=jev_result,
    )
