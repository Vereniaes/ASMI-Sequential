# Todo:
# -> define shared AgentState schema for sequential workflow
# -> provide clean state initializer per user turn

import time
from typing import Any, Dict, List, Optional, TypedDict


# --- State Schema -------------------------------------------------------------

class AgentState(TypedDict):
    """Typed state passed strictly forward through sequential workflow nodes."""

    session_id: str
    question: str
    clarified_question: str
    chat_history: List[Dict[str, str]]
    route_plan: str
    needs_sql: bool
    needs_doc: bool
    sql_focus: str
    doc_focus: str
    is_rejected: bool
    rejection_reason: str
    sql_query: str
    sql_columns: List[str]
    sql_rows: List[Dict[str, Any]]
    sql_error: str
    sql_retry_count: int
    doc_query_used: str
    doc_chunks: List[Dict[str, Any]]
    doc_error: str
    doc_retry_count: int
    evidence_sufficient: bool
    critic_notes: str
    answer_retry_count: int
    final_answer: str
    node_trace: List[str]
    token_usage: List[Dict[str, Any]]
    embedding_tokens: int
    embedding_cost_usd: float
    llm_calls_count: int
    accumulated_cost_usd: float
    start_time: float
    stopped_reason: str
    success_flag: int


# --- end of State Schema ------------------------------------------------------


# --- State Factory ------------------------------------------------------------

# Purpose : Build a clean initial AgentState for one user question turn
# Input   : question (str), session_id (str), chat_history (optional list of role/content dicts)
# Output  : initialized AgentState dictionary
def create_initial_state(
    question: str,
    session_id: str,
    chat_history: Optional[List[Dict[str, str]]] = None,
) -> AgentState:
    """Create a fresh AgentState with zeroed counters and current start timestamp."""
    return AgentState(
        session_id=session_id,
        question=question.strip(),
        clarified_question="",
        chat_history=list(chat_history or []),
        route_plan="",
        needs_sql=False,
        needs_doc=False,
        sql_focus="",
        doc_focus="",
        is_rejected=False,
        rejection_reason="",
        sql_query="",
        sql_columns=[],
        sql_rows=[],
        sql_error="",
        sql_retry_count=0,
        doc_query_used="",
        doc_chunks=[],
        doc_error="",
        doc_retry_count=0,
        evidence_sufficient=False,
        critic_notes="",
        answer_retry_count=0,
        final_answer="",
        node_trace=[],
        token_usage=[],
        embedding_tokens=0,
        embedding_cost_usd=0.0,
        llm_calls_count=0,
        accumulated_cost_usd=0.0,
        start_time=time.time(),
        stopped_reason="",
        success_flag=0,
    )


# --- end of State Factory -----------------------------------------------------
