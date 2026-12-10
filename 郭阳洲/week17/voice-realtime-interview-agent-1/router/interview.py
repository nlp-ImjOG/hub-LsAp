"""FastAPI routes for interview preparation and final evaluation."""
from fastapi import APIRouter

from models import (
    CoachInterviewResponse,
    EvaluateInterviewRequest,
    EvaluateInterviewResponse,
    ParseDocumentRequest,
    ParseDocumentResponse,
    PrepareInterviewRequest,
    PrepareInterviewResponse,
    SessionRequest,
)
from service.documents import parse_document
from service.evaluation import coach_interview, evaluate_interview
from service.preparation import prepare_interview


router = APIRouter()


@router.post("/document", response_model=ParseDocumentResponse)
def document(payload: ParseDocumentRequest):
    return parse_document(payload)


@router.post("/prepare", response_model=PrepareInterviewResponse)
def prepare(payload: PrepareInterviewRequest):
    return prepare_interview(payload)


@router.post("/extract", response_model=EvaluateInterviewResponse)
def extract_answers(payload: EvaluateInterviewRequest):
    return evaluate_interview(payload)


@router.post("/coach", response_model=CoachInterviewResponse)
def coach(payload: SessionRequest):
    return coach_interview(payload)
