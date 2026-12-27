# Todo:
# -> generate 1536-dim OpenAI embeddings via text-embedding-3-small
# -> query Snowflake DOCUMENT_VECTORS using VECTOR_COSINE_SIMILARITY
#     -> cast JSON array explicitly to VECTOR(FLOAT, 1536)
#     -> filter zero-vector rows that produce NaN similarity scores

import json
import math
from typing import Any, Dict, List, Optional, Tuple

from openai import OpenAI
import snowflake.connector

from src.shared.config import Settings, get_settings


# --- Embedding Generation -----------------------------------------------------

# Purpose : Convert natural-language query into a 1536-dim dense vector
# Input   : query_text (str), settings (optional Settings)
# Output  : tuple (embedding_vector: list[float], total_tokens: int)
def embed_query_text(
    query_text: str,
    settings: Optional[Settings] = None,
) -> Tuple[List[float], int]:
    """Generate a 1536-dimensional embedding vector using OpenAI API."""
    cfg = settings or get_settings()
    client = OpenAI(api_key=cfg.openai_api_key)
    response = client.embeddings.create(
        model=cfg.embedding_model,
        input=query_text,
    )
    vector = list(response.data[0].embedding)
    usage = getattr(response, "usage", None)
    tokens = int(getattr(usage, "total_tokens", 0) or 0)
    return vector, tokens


# --- end of Embedding Generation ----------------------------------------------


# --- Snowflake Vector Search --------------------------------------------------

def _open_vector_connection(settings: Settings):
    return snowflake.connector.connect(
        user=settings.sf_vector_user,
        password=settings.sf_vector_password,
        account=settings.sf_vector_account,
        warehouse=settings.sf_vector_warehouse,
        database=settings.sf_vector_database,
        schema=settings.sf_vector_schema,
        role=settings.sf_vector_role,
        login_timeout=15,
        network_timeout=35,
    )


def _parse_metadata(raw_metadata: Any) -> Dict[str, Any]:
    if isinstance(raw_metadata, dict):
        return raw_metadata
    if isinstance(raw_metadata, str):
        try:
            parsed = json.loads(raw_metadata)
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}
    return {}


# Purpose : Retrieve Top-K SOP chunks from Snowflake DOCUMENT_VECTORS
# Input   : query_text (str), top_k (optional int), settings (optional Settings)
# Output  : dict { ok, chunks, embedding_tokens, error }
# Why/Note: Filters zero-magnitude vectors via VECTOR_INNER_PRODUCT > 0 to avoid NaN ranking first
def search_similar_documents(
    query_text: str,
    top_k: Optional[int] = None,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Search DOCUMENT_VECTORS by cosine similarity using 1536-dim OpenAI embeddings."""
    cfg = settings or get_settings()
    limit = top_k or cfg.top_k_chunks
    embedding_tokens = 0

    try:
        vector, embedding_tokens = embed_query_text(query_text, cfg)
        vector_json = json.dumps(vector)
    except Exception as exc:
        err_name = exc.__class__.__name__
        msg = "API quota exceeded" if err_name == "RateLimitError" else str(exc)
        return {
            "ok": False,
            "chunks": [],
            "embedding_tokens": 0,
            "error": msg,
        }

    conn = None
    cursor = None
    try:
        conn = _open_vector_connection(cfg)
        cursor = conn.cursor()
        sql_query = """
        SELECT
            ID,
            CONTENT,
            METADATA,
            SOURCE,
            CHUNK_INDEX,
            VECTOR_COSINE_SIMILARITY(
                CONTENT_VECTOR,
                PARSE_JSON(%s)::VECTOR(FLOAT, 1536)
            ) AS SIMILARITY
        FROM DOCUMENT_VECTORS
        WHERE CONTENT_VECTOR IS NOT NULL
          AND VECTOR_INNER_PRODUCT(CONTENT_VECTOR, CONTENT_VECTOR) > 0
        ORDER BY SIMILARITY DESC
        LIMIT %s
        """
        cursor.execute(sql_query, (vector_json, limit), timeout=cfg.sql_timeout_sec)
        rows = cursor.fetchall()

        chunks: List[Dict[str, Any]] = []
        for row in rows:
            doc_id, content, metadata_raw, source, chunk_index, similarity = row
            if similarity is None or math.isnan(float(similarity)):
                continue
            chunks.append(
                {
                    "id": int(doc_id) if doc_id is not None else 0,
                    "content": str(content or ""),
                    "metadata": _parse_metadata(metadata_raw),
                    "source": str(source or "unknown"),
                    "chunk_index": int(chunk_index) if chunk_index is not None else 0,
                    "similarity": round(float(similarity), 6),
                }
            )

        return {
            "ok": True,
            "chunks": chunks,
            "embedding_tokens": embedding_tokens,
            "error": "",
        }
    except Exception as exc:
        return {
            "ok": False,
            "chunks": [],
            "embedding_tokens": embedding_tokens,
            "error": str(exc),
        }
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


# --- end of Snowflake Vector Search -------------------------------------------
