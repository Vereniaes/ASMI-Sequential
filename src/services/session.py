# Todo:
# -> manage chat turn execution over the compiled sequential workflow
# -> measure end-to-end latency and persist structured .txt log per turn
# -> generate fresh session identifiers on chat reset

from pathlib import Path
import time
from typing import Any, Dict, List, Optional
import uuid

from src.services.state import create_initial_state
from src.shared.logger import write_run_log
from src.shared.token_tracker import summarize_token_usage
from src.shared.workflow_seq import build_sequential_workflow


# --- Session Management -------------------------------------------------------

_WORKFLOW_CACHE = None


def _get_workflow():
    global _WORKFLOW_CACHE
    if _WORKFLOW_CACHE is None:
        _WORKFLOW_CACHE = build_sequential_workflow()
    return _WORKFLOW_CACHE


def create_session_id() -> str:
    """Generate a compact unique identifier for one API chat session."""
    return f"seq_{uuid.uuid4().hex[:8]}"


def _build_stopped_fallback(stopped_reason: str) -> str:
    if stopped_reason == "Budget limit reached":
        return "Proses dihentikan secara aman karena batas biaya USD 0,07 per pertanyaan telah tercapai."
    if stopped_reason == "Timeout":
        return "Proses dihentikan secara aman karena batas waktu pemrosesan 300 detik telah tercapai."
    if stopped_reason == "API quota exceeded":
        return "Pemrosesan tidak dapat dilanjutkan karena kuota kredit OpenAI API pada .env telah habis (Error 429)."
    return f"Proses berhenti sebelum respons akhir terbentuk ({stopped_reason})."


# Purpose : Execute one full sequential turn, compute metrics, and save .txt log
# Input   : question (str), session_id (str), chat_history (optional list), log_dir (optional Path)
# Output  : dict { state, latency_sec, token_summary, log_path }
def run_chat_turn(
    question: str,
    session_id: str,
    chat_history: Optional[List[Dict[str, str]]] = None,
    workflow: Any = None,
    log_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Run one user question through ASMI Sequential and write structured .txt log."""
    initial_state = create_initial_state(question, session_id, chat_history)
    runner = workflow or _get_workflow()

    started = time.perf_counter()
    final_state = runner.invoke(initial_state)
    latency_sec = round(time.perf_counter() - started, 3)

    if final_state.get("stopped_reason") and not final_state.get("final_answer"):
        final_state["final_answer"] = _build_stopped_fallback(final_state["stopped_reason"])
        final_state["success_flag"] = 0

    log_path = write_run_log(final_state, latency_sec, log_dir=log_dir)
    token_summary = summarize_token_usage(final_state.get("token_usage", []))

    return {
        "state": final_state,
        "latency_sec": latency_sec,
        "token_summary": token_summary,
        "log_path": str(log_path),
    }


# --- end of Session Management ------------------------------------------------
