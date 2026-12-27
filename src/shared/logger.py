# Todo:
# -> format execution trace and 5 evaluation metrics into structured text blocks
# -> append per-turn logs to log/asmi_seq_YYYYMMDD.txt

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Optional

from src.services.state import AgentState
from src.shared.config import get_settings
from src.shared.token_tracker import summarize_token_usage


# --- Log Formatting -----------------------------------------------------------

_WIB = timezone(timedelta(hours=7))


# Purpose : Build a human-readable and parseable text log block for one chat turn
# Input   : state (AgentState), latency_sec (float)
# Output  : formatted multiline string matching README.md log specification
def format_run_log_block(state: AgentState, latency_sec: float) -> str:
    """Format full execution metrics and evidence trace into one structured .txt block."""
    cfg = get_settings()
    summary = summarize_token_usage(state.get("token_usage", []))
    now_str = datetime.now(_WIB).isoformat(timespec="seconds")

    node_trace = " -> ".join(state.get("node_trace", [])) or "none"
    retries = (
        f"sql={state.get('sql_retry_count', 0)}, "
        f"doc={state.get('doc_retry_count', 0)}, "
        f"answer={state.get('answer_retry_count', 0)}"
    )
    doc_sources = [
        f"{c.get('source', 'unknown')}#chunk_{c.get('chunk_index', 0)} (sim={c.get('similarity', 0)})"
        for c in state.get("doc_chunks", [])
    ]
    sql_single_line = " ".join((state.get("sql_query") or "").split()) or "none"
    answer_clean = (state.get("final_answer") or "").replace("\r\n", "\n").strip() or "none"

    lines = [
        "=" * 80,
        f"TIMESTAMP        : {now_str}",
        f"ARCHITECTURE     : {cfg.architecture_name}",
        f"MODEL            : {cfg.openai_model}",
        f"SESSION_ID       : {state.get('session_id', 'unknown')}",
        f"SUCCESS_FLAG     : {state.get('success_flag', 0)}",
        f"STOPPED_REASON   : {state.get('stopped_reason') or 'none'}",
        f"LATENCY_SEC      : {latency_sec:.3f}",
        f"NODE_TRACE       : {node_trace}",
        f"LLM_CALLS        : {state.get('llm_calls_count', 0)}",
        f"RETRIES          : {retries}",
        (
            "TOKENS_LLM       : "
            f"input={summary['input_tokens']}, "
            f"cached={summary['cached_tokens']}, "
            f"output={summary['output_tokens']}, "
            f"reasoning={summary['reasoning_tokens']}, "
            f"total={summary['total_tokens']}"
        ),
        f"TOKENS_EMBEDDING : {state.get('embedding_tokens', 0)}",
        f"MODEL_COST_USD   : {summary['model_cost_usd']:.6f}",
        f"EMBED_COST_USD   : {state.get('embedding_cost_usd', 0.0):.6f}",
        f"QUESTION         : {state.get('question', '')}",
        f"SQL_QUERY        : {sql_single_line}",
        f"SQL_ERROR        : {state.get('sql_error') or 'none'}",
        f"SQL_ROWS_COUNT   : {len(state.get('sql_rows', []))}",
        f"DOC_SOURCES      : {json.dumps(doc_sources, ensure_ascii=False)}",
        f"FINAL_ANSWER     : {answer_clean}",
        f"TOKEN_BREAKDOWN  : {json.dumps(state.get('token_usage', []), ensure_ascii=False)}",
        "=" * 80,
        "",
    ]
    return "\n".join(lines)


# --- end of Log Formatting ----------------------------------------------------


# --- File Writer --------------------------------------------------------------

# Purpose : Append one formatted run block to daily .txt log file
# Input   : state (AgentState), latency_sec (float), log_dir (optional Path)
# Output  : Path to written .txt log file
def write_run_log(
    state: AgentState,
    latency_sec: float,
    log_dir: Optional[Path] = None,
) -> Path:
    """Append execution trace and metrics to log/asmi_seq_YYYYMMDD.txt."""
    target_dir = log_dir or get_settings().log_dir
    target_dir.mkdir(parents=True, exist_ok=True)
    date_tag = datetime.now(_WIB).strftime("%Y%m%d")
    log_path = target_dir / f"asmi_seq_{date_tag}.txt"
    block = format_run_log_block(state, latency_sec)

    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(block)

    return log_path


# --- end of File Writer -------------------------------------------------------
