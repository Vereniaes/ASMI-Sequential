# Todo:
# -> verify Equation 2.7 cost formula with gpt-5.4-mini rates (0.75 / 0.075 / 4.50)
# -> verify cached token subtraction from prompt_tokens
# -> verify runtime guardrails for USD 0.07 cap, 24 LLM calls, and 300s timeout

import time

from src.services.state import create_initial_state
from src.shared.config import get_settings
from src.shared.token_tracker import (
    calculate_cost_usd,
    calculate_embedding_cost_usd,
    check_guardrails,
    extract_usage_from_message,
    record_embedding_usage,
)


# --- Equation 2.7 Pricing Tests -----------------------------------------------

def test_calculates_gpt54_mini_cost_with_cached_input_deduction():
    cfg = get_settings()
    # Regular input = 10000 - 4000 = 6000 -> 6000 * 0.75 / 1e6 = 0.0045
    # Cached input  = 4000 -> 4000 * 0.075 / 1e6 = 0.0003
    # Output        = 1000 -> 1000 * 4.50 / 1e6 = 0.0045
    # Total         = 0.0093
    cost = calculate_cost_usd(
        prompt_tokens=10_000,
        cached_tokens=4_000,
        completion_tokens=1_000,
        settings=cfg,
    )
    assert cost == 0.0093


def test_calculates_embedding_cost_separately():
    cfg = get_settings()
    assert calculate_embedding_cost_usd(50_000, cfg) == 0.001

    state = create_initial_state("cek sop restan", "sess_test")
    record_embedding_usage(state, 50_000, cfg)
    assert state["embedding_tokens"] == 50_000
    assert state["embedding_cost_usd"] == 0.001


def test_extracts_usage_from_response_metadata_and_usage_metadata():
    class FakeMsg:
        response_metadata = {
            "token_usage": {
                "prompt_tokens": 3200,
                "completion_tokens": 450,
                "prompt_tokens_details": {"cached_tokens": 1200},
                "completion_tokens_details": {"reasoning_tokens": 200},
            }
        }
        usage_metadata = {}

    usage = extract_usage_from_message(FakeMsg())
    assert usage == {
        "prompt_tokens": 3200,
        "cached_tokens": 1200,
        "completion_tokens": 450,
        "reasoning_tokens": 200,
    }


# --- end of Equation 2.7 Pricing Tests ----------------------------------------


# --- Runtime Guardrail Tests --------------------------------------------------

def test_stops_execution_when_budget_cap_reached():
    cfg = get_settings()
    state = create_initial_state("cek produksi", "sess_budget")
    state["accumulated_cost_usd"] = 0.07
    allowed, reason = check_guardrails(state, cfg)
    assert allowed is False
    assert reason == "Budget limit reached"


def test_stops_execution_when_llm_call_limit_reached():
    cfg = get_settings()
    state = create_initial_state("cek produksi", "sess_calls")
    state["llm_calls_count"] = 24
    allowed, reason = check_guardrails(state, cfg)
    assert allowed is False
    assert reason == "LLM call limit reached"


def test_stops_execution_when_total_timeout_exceeded():
    cfg = get_settings()
    state = create_initial_state("cek produksi", "sess_timeout")
    state["start_time"] = time.time() - 305
    allowed, reason = check_guardrails(state, cfg)
    assert allowed is False
    assert reason == "Timeout"


# --- end of Runtime Guardrail Tests -------------------------------------------
