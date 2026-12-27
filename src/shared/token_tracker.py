# Todo:
# -> calculate OpenAI token costs via Equation 2.7 (cached vs regular input)
# -> enforce hard runtime guardrails (USD 0.07 cap, 24 calls, 300s timeout)
# -> wrap ChatOpenAI gpt-5.4-mini calls with automatic token and error tracking

import time
from typing import Any, Dict, List, Optional, Tuple, Type

from langchain_openai import ChatOpenAI
from openai import AuthenticationError, NotFoundError, RateLimitError
from pydantic import BaseModel

from src.services.state import AgentState
from src.shared.config import Settings, get_settings


# --- Cost Calculation ---------------------------------------------------------

# Purpose : Compute LLM call cost in USD using Equation 2.7 with cached-token deduction
# Input   : prompt_tokens (int), cached_tokens (int), completion_tokens (int), settings (optional)
# Output  : cost in USD (float rounded to 8 decimals)
# Why/Note: OpenAI prompt_tokens already includes cached_tokens, so cached_tokens is subtracted first
def calculate_cost_usd(
    prompt_tokens: int,
    cached_tokens: int,
    completion_tokens: int,
    settings: Optional[Settings] = None,
) -> float:
    """Compute LLM API cost in USD separating regular input, cached input, and output."""
    cfg = settings or get_settings()
    regular_input = max(prompt_tokens - cached_tokens, 0)
    cost = (
        regular_input * cfg.cost_input_per_1m
        + cached_tokens * cfg.cost_cache_per_1m
        + completion_tokens * cfg.cost_output_per_1m
    ) / 1_000_000.0
    return round(cost, 8)


def calculate_embedding_cost_usd(
    embedding_tokens: int,
    settings: Optional[Settings] = None,
) -> float:
    """Compute diagnostic embedding API cost in USD."""
    cfg = settings or get_settings()
    return round((embedding_tokens * cfg.cost_embed_per_1m) / 1_000_000.0, 8)


def record_embedding_usage(
    state: AgentState,
    embedding_tokens: int,
    settings: Optional[Settings] = None,
) -> None:
    """Accumulate embedding tokens and diagnostic embedding cost on AgentState."""
    if embedding_tokens <= 0:
        return
    state["embedding_tokens"] = state.get("embedding_tokens", 0) + embedding_tokens
    state["embedding_cost_usd"] = round(
        state.get("embedding_cost_usd", 0.0)
        + calculate_embedding_cost_usd(embedding_tokens, settings),
        8,
    )


def summarize_token_usage(token_usage: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate input, cached, output, reasoning tokens and USD cost across all calls."""
    total_input = sum(int(item.get("prompt_tokens", 0)) for item in token_usage)
    total_cached = sum(int(item.get("cached_tokens", 0)) for item in token_usage)
    total_output = sum(int(item.get("completion_tokens", 0)) for item in token_usage)
    total_reasoning = sum(int(item.get("reasoning_tokens", 0)) for item in token_usage)
    total_cost = round(sum(float(item.get("cost_usd", 0.0)) for item in token_usage), 6)
    return {
        "input_tokens": total_input,
        "cached_tokens": total_cached,
        "output_tokens": total_output,
        "reasoning_tokens": total_reasoning,
        "total_tokens": total_input + total_output,
        "model_cost_usd": total_cost,
    }


# --- end of Cost Calculation --------------------------------------------------


# --- Guardrails and Metadata Extraction ---------------------------------------

# Purpose : Check budget, call count, and elapsed time before another LLM call
# Input   : state (AgentState), settings (optional Settings)
# Output  : tuple (allowed: bool, stop_reason: str)
def check_guardrails(
    state: AgentState,
    settings: Optional[Settings] = None,
) -> Tuple[bool, str]:
    """Return False and a concise stop reason if any runtime guardrail is exceeded."""
    cfg = settings or get_settings()
    existing_stop = state.get("stopped_reason", "")
    if existing_stop:
        return False, existing_stop

    if state.get("accumulated_cost_usd", 0.0) >= cfg.budget_limit_usd:
        return False, "Budget limit reached"

    if state.get("llm_calls_count", 0) >= cfg.max_llm_calls:
        return False, "LLM call limit reached"

    elapsed = time.time() - float(state.get("start_time", time.time()))
    if elapsed >= cfg.total_timeout_sec:
        return False, "Timeout"

    return True, ""


# Purpose : Read prompt, cached, completion, and reasoning tokens from AIMessage
# Input   : raw_msg (LangChain AIMessage)
# Output  : dict { prompt_tokens, cached_tokens, completion_tokens, reasoning_tokens }
def extract_usage_from_message(raw_msg: Any) -> Dict[str, int]:
    """Extract normalized token counts from response_metadata or usage_metadata."""
    prompt_tokens = 0
    cached_tokens = 0
    completion_tokens = 0
    reasoning_tokens = 0

    resp_meta = getattr(raw_msg, "response_metadata", None) or {}
    token_usage = resp_meta.get("token_usage") or {}
    if token_usage:
        prompt_tokens = int(token_usage.get("prompt_tokens") or 0)
        completion_tokens = int(token_usage.get("completion_tokens") or 0)
        prompt_details = token_usage.get("prompt_tokens_details") or {}
        completion_details = token_usage.get("completion_tokens_details") or {}
        cached_tokens = int(prompt_details.get("cached_tokens") or 0)
        reasoning_tokens = int(completion_details.get("reasoning_tokens") or 0)

    usage_meta = getattr(raw_msg, "usage_metadata", None) or {}
    if usage_meta:
        if prompt_tokens == 0:
            prompt_tokens = int(usage_meta.get("input_tokens") or 0)
        if completion_tokens == 0:
            completion_tokens = int(usage_meta.get("output_tokens") or 0)
        if cached_tokens == 0:
            in_details = usage_meta.get("input_token_details") or {}
            cached_tokens = int(in_details.get("cache_read") or 0)
        if reasoning_tokens == 0:
            out_details = usage_meta.get("output_token_details") or {}
            reasoning_tokens = int(out_details.get("reasoning") or 0)

    return {
        "prompt_tokens": prompt_tokens,
        "cached_tokens": cached_tokens,
        "completion_tokens": completion_tokens,
        "reasoning_tokens": reasoning_tokens,
    }


# --- end of Guardrails and Metadata Extraction --------------------------------


# --- Tracked LLM Invocation ---------------------------------------------------

def _build_llm(settings: Settings) -> ChatOpenAI:
    return ChatOpenAI(
        model=settings.openai_model,
        api_key=settings.openai_api_key,
        reasoning_effort=settings.reasoning_effort,
        max_tokens=settings.max_output_tokens,
    )


# Purpose : Invoke gpt-5.4-mini under budget guard and log per-call token metrics
# Input   : agent_name (str), messages (list), state (AgentState), schema (optional Pydantic class)
# Output  : parsed Pydantic instance (when schema given) or string content, or None on stop/error
# Why/Note: Uses include_raw=True with structured output so raw token metadata is never lost
def invoke_tracked_llm(
    agent_name: str,
    messages: List[Any],
    state: AgentState,
    schema: Optional[Type[BaseModel]] = None,
    settings: Optional[Settings] = None,
) -> Any:
    """Run one tracked LLM call and update AgentState token, cost, and stop flags."""
    cfg = settings or get_settings()
    allowed, reason = check_guardrails(state, cfg)
    if not allowed:
        state["stopped_reason"] = reason
        state["success_flag"] = 0
        return None

    try:
        llm = _build_llm(cfg)
        if schema is not None:
            structured = llm.with_structured_output(schema, include_raw=True)
            result = structured.invoke(messages)
            raw_msg = result.get("raw")
            parsed = result.get("parsed")
            if parsed is None and result.get("parsing_error") is not None:
                raise ValueError(f"Structured output parse failed: {result['parsing_error']}")
            output_value = parsed
        else:
            raw_msg = llm.invoke(messages)
            output_value = str(getattr(raw_msg, "content", "") or "")
    except RateLimitError:
        state["stopped_reason"] = "API quota exceeded"
        state["success_flag"] = 0
        return None
    except NotFoundError:
        state["stopped_reason"] = "Model not available"
        state["success_flag"] = 0
        return None
    except AuthenticationError:
        state["stopped_reason"] = "Invalid API key"
        state["success_flag"] = 0
        return None
    except Exception as exc:
        state["stopped_reason"] = f"LLM error: {exc.__class__.__name__}"
        state["success_flag"] = 0
        return None

    usage = extract_usage_from_message(raw_msg)
    call_cost = calculate_cost_usd(
        usage["prompt_tokens"],
        usage["cached_tokens"],
        usage["completion_tokens"],
        cfg,
    )

    state["llm_calls_count"] = state.get("llm_calls_count", 0) + 1
    state["accumulated_cost_usd"] = round(
        state.get("accumulated_cost_usd", 0.0) + call_cost,
        8,
    )
    entry = {
        "agent": agent_name,
        "model": cfg.openai_model,
        "prompt_tokens": usage["prompt_tokens"],
        "cached_tokens": usage["cached_tokens"],
        "completion_tokens": usage["completion_tokens"],
        "reasoning_tokens": usage["reasoning_tokens"],
        "total_tokens": usage["prompt_tokens"] + usage["completion_tokens"],
        "cost_usd": call_cost,
    }
    state.setdefault("token_usage", []).append(entry)

    if state["accumulated_cost_usd"] >= cfg.budget_limit_usd:
        state["stopped_reason"] = "Budget limit reached"
        state["success_flag"] = 0
        return None

    return output_value


# --- end of Tracked LLM Invocation --------------------------------------------
