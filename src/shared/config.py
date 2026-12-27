# Todo:
# -> load environment variables from local .env
# -> expose immutable experiment control settings
#     -> OpenAI model, embedding, and tariff rates
#     -> budget, retry, call, and timeout guardrails
#     -> Snowflake structured and vector read-only credentials

from dataclasses import dataclass
from functools import lru_cache
import os
from pathlib import Path

from dotenv import load_dotenv


# --- Settings Model -----------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    """Immutable runtime settings for ASMI Sequential."""

    architecture_name: str
    openai_api_key: str
    openai_model: str
    embedding_model: str
    embedding_dim: int
    top_k_chunks: int
    reasoning_effort: str
    max_output_tokens: int
    cost_input_per_1m: float
    cost_cache_per_1m: float
    cost_output_per_1m: float
    cost_embed_per_1m: float
    budget_limit_usd: float
    max_retries: int
    max_llm_calls: int
    sql_timeout_sec: int
    sql_max_rows: int
    total_timeout_sec: int
    sf_structured_account: str
    sf_structured_user: str
    sf_structured_password: str
    sf_structured_warehouse: str
    sf_structured_database: str
    sf_structured_schema: str
    sf_structured_role: str
    sf_vector_account: str
    sf_vector_user: str
    sf_vector_password: str
    sf_vector_warehouse: str
    sf_vector_database: str
    sf_vector_schema: str
    sf_vector_role: str
    log_dir: Path


# --- end of Settings Model ----------------------------------------------------


# --- Loader -------------------------------------------------------------------

# Purpose : Load local .env and return cached experiment control settings
# Input   : none
# Output  : Settings dataclass instance
# Why/Note: Uses project-local .env so each ASMI architecture runs standalone
@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Load and cache runtime configuration from asmi-seq/.env."""
    load_dotenv(BASE_DIR / ".env", override=False)

    return Settings(
        architecture_name="sequential",
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        openai_model=os.getenv("OPENAI_MODEL", "gpt-5.4-mini").strip(),
        embedding_model=os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small").strip(),
        embedding_dim=1536,
        top_k_chunks=5,
        reasoning_effort=os.getenv("OPENAI_REASONING_EFFORT", "medium").strip(),
        max_output_tokens=4096,
        cost_input_per_1m=float(os.getenv("COST_INPUT_PER_1M", "0.75")),
        cost_cache_per_1m=float(os.getenv("COST_CACHE_PER_1M", "0.075")),
        cost_output_per_1m=float(os.getenv("COST_OUTPUT_PER_1M", "4.50")),
        cost_embed_per_1m=float(os.getenv("COST_EMBED_PER_1M", "0.02")),
        budget_limit_usd=float(os.getenv("BUDGET_LIMIT_USD", "0.07")),
        max_retries=3,
        max_llm_calls=24,
        sql_timeout_sec=30,
        sql_max_rows=200,
        total_timeout_sec=300,
        sf_structured_account=os.getenv("SNOWFLAKE_ACCOUNT_STRUCTURED", "").strip(),
        sf_structured_user=os.getenv("SNOWFLAKE_USER_STRUCTURED", "").strip(),
        sf_structured_password=os.getenv("SNOWFLAKE_PASSWORD_STRUCTURED", "").strip(),
        sf_structured_warehouse=os.getenv("SNOWFLAKE_WAREHOUSE_STRUCTURED", "").strip(),
        sf_structured_database=os.getenv("SNOWFLAKE_DATABASE_STRUCTURED", "").strip(),
        sf_structured_schema=os.getenv("SNOWFLAKE_SCHEMA_STRUCTURED", "").strip(),
        sf_structured_role=os.getenv("SNOWFLAKE_ROLE_STRUCTURED", "").strip(),
        sf_vector_account=os.getenv("SNOWFLAKE_ACCOUNT_VECTOR", "").strip(),
        sf_vector_user=os.getenv("SNOWFLAKE_USER_VECTOR", "").strip(),
        sf_vector_password=os.getenv("SNOWFLAKE_PASSWORD_VECTOR", "").strip(),
        sf_vector_warehouse=os.getenv("SNOWFLAKE_WAREHOUSE_VECTOR", "").strip(),
        sf_vector_database=os.getenv("SNOWFLAKE_DATABASE_VECTOR", "").strip(),
        sf_vector_schema=os.getenv("SNOWFLAKE_SCHEMA_VECTOR", "").strip(),
        sf_vector_role=os.getenv("SNOWFLAKE_ROLE_VECTOR", "").strip(),
        log_dir=BASE_DIR / "log",
    )


# --- end of Loader ------------------------------------------------------------
