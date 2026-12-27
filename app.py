# Todo:
#     -> GET /healthz for service liveness check
#     -> GET /api/v1/info for controlled-experiment configuration metadata
#     -> POST /api/v1/sessions for generating unique session identifiers
#     -> POST /api/v1/chat for running one Agentic RAG turn off the event loop

from datetime import datetime, timezone
import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
import uvicorn

_PROJECT_ROOT = str(Path(__file__).resolve().parent)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from src.services.session import create_session_id, run_chat_turn  
from src.shared.config import get_settings


# --- Constants and Schemas ----------------------------------------------------

SERVICE_NAME = "asmi-seq"
DEFAULT_PORT = 8001
MAX_SQL_PREVIEW_ROWS = 20


class ChatMessageItem(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatTurnRequest(BaseModel):
    question: str = Field(..., min_length=1)
    session_id: Optional[str] = None
    chat_history: List[ChatMessageItem] = Field(default_factory=list)


class TokenSummaryPayload(BaseModel):
    input_tokens: int
    cached_tokens: int
    output_tokens: int
    total_tokens: int
    model_cost_usd: float


class RetrySummaryPayload(BaseModel):
    sql_retry_count: int = 0
    doc_retry_count: int = 0
    answer_retry_count: int = 0
    re_delegation_count: int = 0


class ChatTurnResponse(BaseModel):
    session_id: str
    architecture: str
    service: str
    model: str
    question: str
    final_answer: str
    success_flag: int
    stopped_reason: str
    is_rejected: bool
    latency_sec: float
    llm_calls_count: int
    retries: RetrySummaryPayload
    token_summary: TokenSummaryPayload
    embedding_tokens: int
    embedding_cost_usd: float
    node_trace: List[str]
    sql_query: str
    sql_error: str
    sql_rows_count: int
    sql_rows_preview: List[Dict[str, Any]]
    doc_chunks: List[Dict[str, Any]]
    token_usage: List[Dict[str, Any]]
    log_path: str
    log_file: str


class SessionCreateResponse(BaseModel):
    """Payload containing a freshly generated chat session identifier."""

    session_id: str
    architecture: str
    service: str


class ServiceInfoResponse(BaseModel):
    service: str
    architecture: str
    port: int
    model: str
    embedding_model: str
    embedding_dim: int
    top_k_chunks: int
    reasoning_effort: str
    max_output_tokens: int
    budget_limit_usd: float
    max_retries: int
    max_llm_calls: int
    sql_timeout_sec: int
    sql_max_rows: int
    total_timeout_sec: int


class HealthResponse(BaseModel):
    status: str
    service: str
    architecture: str
    model: str
    port: int
    timestamp_utc: str


def _resolve_port() -> int:
    return int(os.getenv("API_PORT", str(DEFAULT_PORT)))


def _build_chat_response(
    run_result: Dict[str, Any],
    session_id: str,
    question: str,
) -> ChatTurnResponse:
    cfg = get_settings()
    state = run_result["state"]
    summary = run_result["token_summary"]
    sql_rows = list(state.get("sql_rows", []))
    log_path = str(run_result.get("log_path", ""))

    return ChatTurnResponse(
        session_id=session_id,
        architecture=cfg.architecture_name,
        service=SERVICE_NAME,
        model=cfg.openai_model,
        question=question,
        final_answer=state.get("final_answer") or "Tidak ada respons akhir.",
        success_flag=int(state.get("success_flag", 0)),
        stopped_reason=str(state.get("stopped_reason") or ""),
        is_rejected=bool(state.get("is_rejected", False)),
        latency_sec=float(run_result.get("latency_sec", 0.0)),
        llm_calls_count=int(state.get("llm_calls_count", 0)),
        retries=RetrySummaryPayload(
            sql_retry_count=int(state.get("sql_retry_count", 0)),
            doc_retry_count=int(state.get("doc_retry_count", 0)),
            answer_retry_count=int(state.get("answer_retry_count", 0)),
            re_delegation_count=int(state.get("re_delegation_count", 0)),
        ),
        token_summary=TokenSummaryPayload(
            input_tokens=int(summary.get("input_tokens", 0)),
            cached_tokens=int(summary.get("cached_tokens", 0)),
            output_tokens=int(summary.get("output_tokens", 0)),
            total_tokens=int(summary.get("total_tokens", 0)),
            model_cost_usd=float(summary.get("model_cost_usd", 0.0)),
        ),
        embedding_tokens=int(state.get("embedding_tokens", 0)),
        embedding_cost_usd=float(state.get("embedding_cost_usd", 0.0)),
        node_trace=list(state.get("node_trace", [])),
        sql_query=str(state.get("sql_query") or ""),
        sql_error=str(state.get("sql_error") or ""),
        sql_rows_count=len(sql_rows),
        sql_rows_preview=sql_rows[:MAX_SQL_PREVIEW_ROWS],
        doc_chunks=list(state.get("doc_chunks", [])),
        token_usage=list(state.get("token_usage", [])),
        log_path=log_path,
        log_file=Path(log_path).name if log_path else "",
    )


app = FastAPI(
    title="ASMI Sequential API",
    description="Stateless FastAPI backend for ASMI Sequential Agentic RAG architecture.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/healthz", response_model=HealthResponse)
def healthz() -> HealthResponse:
    """Return service health metadata."""
    cfg = get_settings()
    return HealthResponse(
        status="ok",
        service=SERVICE_NAME,
        architecture=cfg.architecture_name,
        model=cfg.openai_model,
        port=_resolve_port(),
        timestamp_utc=datetime.now(timezone.utc).isoformat(),
    )


@app.get("/api/v1/info", response_model=ServiceInfoResponse)
def service_info() -> ServiceInfoResponse:
    """Return active experiment control parameters for this architecture."""
    cfg = get_settings()
    return ServiceInfoResponse(
        service=SERVICE_NAME,
        architecture=cfg.architecture_name,
        port=_resolve_port(),
        model=cfg.openai_model,
        embedding_model=cfg.embedding_model,
        embedding_dim=cfg.embedding_dim,
        top_k_chunks=cfg.top_k_chunks,
        reasoning_effort=cfg.reasoning_effort,
        max_output_tokens=cfg.max_output_tokens,
        budget_limit_usd=cfg.budget_limit_usd,
        max_retries=cfg.max_retries,
        max_llm_calls=cfg.max_llm_calls,
        sql_timeout_sec=cfg.sql_timeout_sec,
        sql_max_rows=cfg.sql_max_rows,
        total_timeout_sec=cfg.total_timeout_sec,
    )


@app.post("/api/v1/sessions", response_model=SessionCreateResponse)
def create_session() -> SessionCreateResponse:
    """Generate a new unique session identifier for multi-turn chat."""
    cfg = get_settings()
    return SessionCreateResponse(
        session_id=create_session_id(),
        architecture=cfg.architecture_name,
        service=SERVICE_NAME,
    )


@app.post("/api/v1/chat", response_model=ChatTurnResponse)
def chat_turn(payload: ChatTurnRequest) -> ChatTurnResponse:
    cleaned_question = payload.question.strip()
    if not cleaned_question:
        raise HTTPException(status_code=422, detail="Question must not be empty")

    active_session_id = (payload.session_id or "").strip() or create_session_id()
    history_dicts = [
        {"role": item.role, "content": item.content}
        for item in payload.chat_history
    ]

    run_result = run_chat_turn(
        question=cleaned_question,
        session_id=active_session_id,
        chat_history=history_dicts,
    )
    return _build_chat_response(run_result, active_session_id, cleaned_question)


if __name__ == "__main__":
    uvicorn.run("app:app", host="0.0.0.0", port=_resolve_port(), reload=False)
