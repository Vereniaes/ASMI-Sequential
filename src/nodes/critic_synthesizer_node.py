# Todo:
# -> handle valid rejections directly with formal Bahasa Indonesia response
# -> draft initial answer via standalone synthesizer_prompt.py (attempt 0)
# -> run bounded local answer revision via standalone critic_prompt.py (attempt >= 1, max 3 retries)

import json
from typing import Any, Dict, List

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from src.prompts.critic_prompt import CRITIC_SYSTEM_PROMPT, CRITIC_USER_TEMPLATE
from src.prompts.synthesizer_prompt import SYNTHESIZER_SYSTEM_PROMPT, SYNTHESIZER_USER_TEMPLATE
from src.services.state import AgentState
from src.shared.config import get_settings
from src.shared.token_tracker import check_guardrails, invoke_tracked_llm


# --- Structured Output Schema -------------------------------------------------

class CriticSynthOutput(BaseModel):
    """Combined evidence verification and Indonesian final answer payload."""

    answer_is_valid: bool = Field(
        description="True when final_answer is fully grounded in the provided evidence."
    )
    issue_note: str = Field(
        default="",
        description="Specific unit, period, or citation mismatch to revise locally if answer_is_valid is False.",
    )
    final_answer: str = Field(
        description="Formal Indonesian final answer or grounded abstention."
    )


# --- end of Structured Output Schema ------------------------------------------


# --- Formatting Helpers -------------------------------------------------------

def _format_recent_history(chat_history: List[Dict[str, str]], max_turns: int = 4) -> str:
    if not chat_history:
        return "Tidak ada riwayat percakapan sebelumnya."
    recent = chat_history[-max_turns * 2 :]
    return "\n".join(f"{m.get('role', 'user')}: {m.get('content', '')[:300]}" for m in recent)


def _format_evidence_blocks(state: AgentState) -> tuple[str, str]:
    if state.get("needs_sql"):
        sql_rows: List[Dict[str, Any]] = state.get("sql_rows", [])
        sql_evidence = (
            f"Query: {state.get('sql_query') or 'none'}\n"
            f"Error: {state.get('sql_error') or 'none'}\n"
            f"Row Count: {len(sql_rows)}\n"
            f"Rows (max 30): {json.dumps(sql_rows[:30], ensure_ascii=False)}"
        )
    else:
        sql_evidence = "Not requested for this question."

    if state.get("needs_doc"):
        doc_preview = [
            {
                "source": c.get("source"),
                "chunk_index": c.get("chunk_index"),
                "similarity": c.get("similarity"),
                "snippet": (c.get("content") or "")[:900],
            }
            for c in state.get("doc_chunks", [])[:5]
        ]
        doc_evidence = json.dumps(doc_preview, ensure_ascii=False)
    else:
        doc_evidence = "Not requested for this question."

    return sql_evidence, doc_evidence


# --- end of Formatting Helpers ------------------------------------------------


# --- Node Entrypoint ----------------------------------------------------------

# Purpose : Synthesize initial response and run bounded local critic revision without DB re-calls
# Input   : state (AgentState)
# Output  : updated AgentState with final_answer, evidence_sufficient, answer_retry_count, success_flag
# Why/Note: Uses synthesizer_prompt on attempt 0 and critic_prompt on local revision attempts >= 1
def critic_synthesizer_node(state: AgentState) -> AgentState:
    """Verify gathered evidence and produce the grounded final response."""
    if state.get("stopped_reason"):
        state["success_flag"] = 0
        return state

    state.setdefault("node_trace", []).append("critic_synthesizer")
    cfg = get_settings()

    if state.get("is_rejected"):
        reason = state.get("rejection_reason") or (
            "Permintaan tidak dapat diproses karena berada di luar cakupan data dan hak akses read-only ASMI."
        )
        state["evidence_sufficient"] = True
        state["critic_notes"] = "Valid rejection"
        state["final_answer"] = reason
        state["success_flag"] = 1
        return state

    history_text = _format_recent_history(state.get("chat_history", []))
    sql_evidence, doc_evidence = _format_evidence_blocks(state)
    question = state.get("question", "")
    clarified = state.get("clarified_question", "") or question
    previous_draft = ""
    critique_note = ""

    for attempt in range(cfg.max_retries + 1):
        allowed, stop_reason = check_guardrails(state, cfg)
        if not allowed:
            state["stopped_reason"] = stop_reason
            state["success_flag"] = 0
            return state

        if attempt == 0:
            system_text = SYNTHESIZER_SYSTEM_PROMPT
            user_text = SYNTHESIZER_USER_TEMPLATE.format(
                chat_history=history_text,
                question=question,
                clarified_question=clarified,
                sql_evidence=sql_evidence,
                doc_evidence=doc_evidence,
            )
        else:
            state["answer_retry_count"] = attempt
            system_text = CRITIC_SYSTEM_PROMPT
            user_text = CRITIC_USER_TEMPLATE.format(
                chat_history=history_text,
                question=question,
                clarified_question=clarified,
                sql_evidence=sql_evidence,
                doc_evidence=doc_evidence,
                previous_draft=previous_draft or "none",
                critique_note=critique_note or "none",
            )

        messages = [SystemMessage(content=system_text), HumanMessage(content=user_text)]
        result = invoke_tracked_llm(
            agent_name="critic_synthesizer",
            messages=messages,
            state=state,
            schema=CriticSynthOutput,
        )
        if result is None:
            return state

        previous_draft = result.final_answer.strip()
        critique_note = result.issue_note.strip()
        state["final_answer"] = previous_draft
        state["critic_notes"] = critique_note or "Verified"
        state["evidence_sufficient"] = bool(result.answer_is_valid)

        if result.answer_is_valid or attempt >= cfg.max_retries:
            state["success_flag"] = 1 if previous_draft else 0
            return state

    return state


# --- end of Node Entrypoint ---------------------------------------------------
