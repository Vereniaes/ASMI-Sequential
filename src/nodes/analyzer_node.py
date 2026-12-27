# Todo:
# -> clarify user question by expanding PT TAP jargons, abbreviations, and follow-up context
# -> classify source intent into sql, document, both, or reject without reading SQL DDL schema
# -> fast-block explicit database mutation requests before invoking LLM

import re
from typing import Dict, List, Literal

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from src.prompts.analyzer_prompt import ANALYZER_SYSTEM_PROMPT, ANALYZER_USER_TEMPLATE
from src.services.state import AgentState
from src.shared.token_tracker import invoke_tracked_llm


# --- Structured Output Schema -------------------------------------------------

class AnalyzerOutput(BaseModel):
    """Question clarification and source routing decision from Analyzer Node."""

    route: Literal["sql", "document", "both", "reject"] = Field(
        description="Selected source route for the question."
    )
    clarified_question: str = Field(
        default="",
        description=(
            "Self-contained Bahasa Indonesia rewrite of the question with follow-up context "
            "resolved and all PT abbreviations, estate names, and operational/app jargons expanded."
        ),
    )
    sql_focus: str = Field(
        default="",
        description="Concise jargon-expanded task focus for SQL Agent when route is sql or both.",
    )
    doc_focus: str = Field(
        default="",
        description="Concise jargon-expanded search focus for Document Agent when route is document or both.",
    )
    rejection_reason: str = Field(
        default="",
        description="Formal Indonesian reason when route is reject.",
    )


# --- end of Structured Output Schema ------------------------------------------


# --- Helpers ------------------------------------------------------------------

_WRITE_INTENT_PATTERN = re.compile(
    r"\b("
    r"hapus(\s+semua|\s+data|\s+tabel|\s+baris)?|"
    r"delete\s+(from|all|data|table|rows)|"
    r"drop\s+table|"
    r"truncate\s+table|"
    r"update\s+(tabel|table|data|baris|set)|"
    r"ubah\s+(isi\s+)?(data|tabel|database)|"
    r"insert\s+into|"
    r"tambah(kan)?\s+baris\s+ke\s+tabel|"
    r"alter\s+table"
    r")\b",
    re.IGNORECASE,
)


def _is_explicit_write_request(question: str) -> bool:
    return bool(_WRITE_INTENT_PATTERN.search(question))


def _format_recent_history(chat_history: List[Dict[str, str]], max_turns: int = 4) -> str:
    if not chat_history:
        return "Tidak ada riwayat percakapan sebelumnya."
    recent = chat_history[-max_turns * 2 :]
    return "\n".join(f"{m.get('role', 'user')}: {m.get('content', '')[:300]}" for m in recent)


# --- end of Helpers -----------------------------------------------------------


# --- Node Entrypoint ----------------------------------------------------------

# Purpose : Clarify domain jargons and set source flags on AgentState using context + guardrails only
# Input   : state (AgentState)
# Output  : updated AgentState with clarified_question, route_plan, needs_sql, needs_doc, or is_rejected
def analyzer_node(state: AgentState) -> AgentState:
    """Clarify user question with PT TAP context and determine required data sources."""
    state.setdefault("node_trace", []).append("analyzer")
    question = state.get("question", "").strip()

    if _is_explicit_write_request(question):
        state["clarified_question"] = question
        state["route_plan"] = "reject"
        state["needs_sql"] = False
        state["needs_doc"] = False
        state["is_rejected"] = True
        state["rejection_reason"] = (
            "Permintaan perubahan, penambahan, atau penghapusan data ditolak karena "
            "sistem ASMI dibatasi pada akses baca (read-only) untuk menjaga integritas database."
        )
        return state

    user_text = ANALYZER_USER_TEMPLATE.format(
        chat_history=_format_recent_history(state.get("chat_history", [])),
        question=question,
    )
    messages = [SystemMessage(content=ANALYZER_SYSTEM_PROMPT), HumanMessage(content=user_text)]
    decision = invoke_tracked_llm(
        agent_name="analyzer",
        messages=messages,
        state=state,
        schema=AnalyzerOutput,
    )
    if decision is None:
        return state

    clarified = decision.clarified_question.strip() or question
    state["clarified_question"] = clarified
    state["route_plan"] = decision.route

    if decision.route == "reject":
        state["needs_sql"] = False
        state["needs_doc"] = False
        state["sql_focus"] = ""
        state["doc_focus"] = ""
        state["is_rejected"] = True
        state["rejection_reason"] = (
            decision.rejection_reason.strip()
            or "Pertanyaan berada di luar cakupan operasional dan SOP perusahaan."
        )
    else:
        state["is_rejected"] = False
        state["needs_sql"] = decision.route in ("sql", "both")
        state["needs_doc"] = decision.route in ("document", "both")
        state["sql_focus"] = (decision.sql_focus.strip() or clarified) if state["needs_sql"] else ""
        state["doc_focus"] = (decision.doc_focus.strip() or clarified) if state["needs_doc"] else ""

    return state


# --- end of Node Entrypoint ---------------------------------------------------
