# Todo:
# -> retrieve Top-5 SOP chunks from Snowflake Vector DB (1536-dim OpenAI embeddings)
# -> run local relevance evaluation and query reformulation (max 3 retries)
# -> record embedding token usage separately on AgentState

import json
from typing import Dict, List

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from src.prompts.doc_prompt import DOC_SYSTEM_PROMPT, DOC_USER_TEMPLATE
from src.services.state import AgentState
from src.shared.config import get_settings
from src.shared.token_tracker import (
    check_guardrails,
    invoke_tracked_llm,
    record_embedding_usage,
)
from utils.vectordb import search_similar_documents


# --- Structured Output Schema -------------------------------------------------

class DocCheckOutput(BaseModel):
    """Relevance check and optional query refinement for Document Agent."""

    is_relevant: bool = Field(
        description="True when retrieved chunks sufficiently cover the document question."
    )
    refined_query: str = Field(
        default="",
        description="Improved search phrase using domain synonyms when is_relevant is False.",
    )


# --- end of Structured Output Schema ------------------------------------------


# --- Chunk Helpers ------------------------------------------------------------

def _merge_top_chunks(
    existing: List[Dict],
    incoming: List[Dict],
    top_k: int,
) -> List[Dict]:
    by_key: Dict[tuple, Dict] = {}
    for chunk in existing + incoming:
        key = (chunk.get("id"), chunk.get("source"), chunk.get("chunk_index"))
        prev = by_key.get(key)
        if prev is None or float(chunk.get("similarity", 0.0)) > float(prev.get("similarity", 0.0)):
            by_key[key] = chunk
    ranked = sorted(by_key.values(), key=lambda c: float(c.get("similarity", 0.0)), reverse=True)
    return ranked[:top_k]


def _compact_chunks(chunks: List[Dict], snippet_len: int = 450) -> List[Dict]:
    return [
        {
            "source": c.get("source"),
            "chunk_index": c.get("chunk_index"),
            "similarity": c.get("similarity"),
            "snippet": (c.get("content") or "")[:snippet_len],
        }
        for c in chunks[:5]
    ]


# --- end of Chunk Helpers -----------------------------------------------------


# --- Node Entrypoint ----------------------------------------------------------

# Purpose : Retrieve and refine Top-5 SOP document chunks with local self-correction
# Input   : state (AgentState)
# Output  : updated AgentState with doc_chunks, doc_query_used, doc_error, doc_retry_count
def doc_node(state: AgentState) -> AgentState:
    """Search Snowflake DOCUMENT_VECTORS with bounded local query-reformulation retries."""
    if state.get("stopped_reason") or state.get("is_rejected") or not state.get("needs_doc"):
        return state

    state.setdefault("node_trace", []).append("doc_agent")
    cfg = get_settings()

    clarified = (state.get("clarified_question") or state.get("question") or "").strip()
    current_query = (state.get("doc_focus") or clarified).strip()
    best_chunks: List[Dict] = []

    for attempt in range(cfg.max_retries + 1):
        allowed, reason = check_guardrails(state, cfg)
        if not allowed:
            state["stopped_reason"] = reason
            state["success_flag"] = 0
            return state

        if attempt > 0:
            state["doc_retry_count"] = attempt

        state["doc_query_used"] = current_query
        search_res = search_similar_documents(current_query, cfg.top_k_chunks, cfg)
        record_embedding_usage(state, search_res.get("embedding_tokens", 0), cfg)

        if not search_res["ok"]:
            state["doc_error"] = search_res["error"]
            if search_res["error"] == "API quota exceeded":
                state["stopped_reason"] = "API quota exceeded"
                state["success_flag"] = 0
                return state
            if attempt >= cfg.max_retries:
                state["doc_chunks"] = best_chunks
                return state
            continue

        state["doc_error"] = ""
        best_chunks = _merge_top_chunks(best_chunks, search_res["chunks"], cfg.top_k_chunks)
        state["doc_chunks"] = best_chunks

        if attempt >= cfg.max_retries:
            return state

        user_text = DOC_USER_TEMPLATE.format(
            question=state.get("question", ""),
            clarified_question=clarified,
            current_query=current_query,
            chunks_json=json.dumps(_compact_chunks(best_chunks), ensure_ascii=False, indent=2),
        )
        check_messages = [SystemMessage(content=DOC_SYSTEM_PROMPT), HumanMessage(content=user_text)]
        evaluation = invoke_tracked_llm(
            agent_name="doc_agent",
            messages=check_messages,
            state=state,
            schema=DocCheckOutput,
        )
        if evaluation is None:
            return state

        if evaluation.is_relevant or not evaluation.refined_query.strip():
            return state

        next_query = evaluation.refined_query.strip()
        if next_query.lower() == current_query.lower():
            return state
        current_query = next_query

    return state


# --- end of Node Entrypoint ---------------------------------------------------
