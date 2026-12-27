# Todo:
# -> generate read-only Snowflake SQL for operational questions
# -> execute query via utils/structureddb.py with local self-correction (max 3 retries)
# -> never route backward once this sequential stage exits

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from src.prompts.schema_catalog import STRUCTURED_SCHEMA_CATALOG
from src.prompts.sql_prompt import SQL_SYSTEM_PROMPT, SQL_USER_TEMPLATE
from src.services.state import AgentState
from src.shared.config import get_settings
from src.shared.token_tracker import check_guardrails, invoke_tracked_llm
from utils.structureddb import execute_readonly_query


# --- Structured Output Schema -------------------------------------------------

class SQLGenerationOutput(BaseModel):
    """Structured SQL response returned by SQL Agent LLM."""

    sql_query: str = Field(default="", description="Single read-only Snowflake SELECT query.")
    cannot_answer: bool = Field(
        default=False,
        description="True if requested table, column, or period does not exist in the 18 active tables.",
    )
    explanation: str = Field(
        default="",
        description="Brief note explaining query logic or why the schema cannot answer.",
    )


# --- end of Structured Output Schema ------------------------------------------


# --- Node Entrypoint ----------------------------------------------------------

# Purpose : Generate and execute Snowflake SQL with bounded local self-correction
# Input   : state (AgentState)
# Output  : updated AgentState with sql_query, sql_columns, sql_rows, sql_error, sql_retry_count
# Why/Note: Sequential architecture allows up to 3 local retries inside this node only
def sql_node(state: AgentState) -> AgentState:
    """Run Text-to-SQL and bounded local self-correction on Snowflake Structured DB."""
    if state.get("stopped_reason") or state.get("is_rejected") or not state.get("needs_sql"):
        return state

    state.setdefault("node_trace", []).append("sql_agent")
    cfg = get_settings()
    system_text = SQL_SYSTEM_PROMPT.replace("{schema}", STRUCTURED_SCHEMA_CATALOG)

    previous_sql = ""
    previous_error = ""
    empty_hint = ""

    for attempt in range(cfg.max_retries + 1):
        allowed, reason = check_guardrails(state, cfg)
        if not allowed:
            state["stopped_reason"] = reason
            state["success_flag"] = 0
            return state

        if attempt > 0:
            state["sql_retry_count"] = attempt

        question = state.get("question", "")
        clarified = state.get("clarified_question", "") or question
        user_text = SQL_USER_TEMPLATE.format(
            question=question,
            clarified_question=clarified,
            sql_focus=state.get("sql_focus", "") or clarified,
            previous_sql=previous_sql or "none",
            previous_error=previous_error or "none",
            empty_hint=empty_hint or "none",
        )
        messages = [SystemMessage(content=system_text), HumanMessage(content=user_text)]
        draft = invoke_tracked_llm(
            agent_name="sql_agent",
            messages=messages,
            state=state,
            schema=SQLGenerationOutput,
        )
        if draft is None:
            return state

        if draft.cannot_answer or not draft.sql_query.strip():
            state["sql_query"] = ""
            state["sql_columns"] = []
            state["sql_rows"] = []
            state["sql_error"] = draft.explanation.strip() or "Skema tidak memuat data yang diminta."
            return state

        result = execute_readonly_query(draft.sql_query.strip(), cfg)
        state["sql_query"] = result["sql"]
        state["sql_columns"] = result["columns"]
        state["sql_rows"] = result["rows"]
        state["sql_error"] = result["error"]

        if result["ok"]:
            if result["rows"] or attempt >= cfg.max_retries:
                return state
            previous_sql = result["sql"]
            previous_error = ""
            empty_hint = (
                "Query berhasil dieksekusi namun mengembalikan 0 baris. "
                "Periksa kembali pemetaan singkatan nama perusahaan, filter ILIKE per kata, "
                "status MATURITY_STATUS ('TBM%' vs 'TM'), atau rentang tanggal 2020-2025."
            )
            continue

        previous_sql = draft.sql_query.strip()
        previous_error = result["error"]
        empty_hint = ""
        if attempt >= cfg.max_retries:
            return state

    return state


# --- end of Node Entrypoint ---------------------------------------------------
