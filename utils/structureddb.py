# Todo:
# -> validate SQL strings for strict read-only execution
#     -> strip SQL comments safely
#     -> block non-SELECT statements and multi-statement injection
#     -> enforce row limit (LIMIT 200)
# -> execute read-only Snowflake structured queries with 30s timeout

from datetime import date, datetime, time
from decimal import Decimal
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

import snowflake.connector

from src.shared.config import Settings, get_settings

logger = logging.getLogger(__name__)


# --- SQL Read-Only Guard ------------------------------------------------------

_FORBIDDEN_KEYWORDS = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "MERGE",
    "DROP",
    "ALTER",
    "TRUNCATE",
    "CREATE",
    "REPLACE",
    "GRANT",
    "REVOKE",
    "COPY",
    "PUT",
    "REMOVE",
    "CALL",
    "EXEC",
    "EXECUTE",
    "COMMIT",
    "ROLLBACK",
    "UNDROP",
    "USE",
)

_FORBIDDEN_PATTERN = re.compile(
    r"\b(" + "|".join(_FORBIDDEN_KEYWORDS) + r")\b",
    re.IGNORECASE,
)


# Purpose : Remove line and block SQL comments without mangling quoted strings
# Input   : sql (str)
# Output  : comment-free SQL string
def strip_sql_comments(sql: str) -> str:
    """Remove -- and /* */ SQL comments while preserving single-quoted literals."""
    result: List[str] = []
    i = 0
    n = len(sql)
    in_quote = False

    while i < n:
        ch = sql[i]
        if in_quote:
            result.append(ch)
            if ch == "'" and i + 1 < n and sql[i + 1] == "'":
                result.append("'")
                i += 2
                continue
            if ch == "'":
                in_quote = False
            i += 1
            continue

        if ch == "'":
            in_quote = True
            result.append(ch)
            i += 1
        elif ch == "-" and i + 1 < n and sql[i + 1] == "-":
            while i < n and sql[i] != "\n":
                i += 1
        elif ch == "/" and i + 1 < n and sql[i + 1] == "*":
            i += 2
            while i + 1 < n and not (sql[i] == "*" and sql[i + 1] == "/"):
                i += 1
            i += 2
            result.append(" ")
        else:
            result.append(ch)
            i += 1

    return "".join(result).strip()


def _mask_single_quoted_literals(sql: str) -> str:
    return re.sub(r"'(?:''|[^'])*'", "''", sql)


# Purpose : Verify SQL is a single read-only SELECT or WITH query
# Input   : sql (str)
# Output  : tuple (is_valid: bool, message: str)
# Why/Note: Programmatic second defense layer preventing write incidents like S21
def validate_readonly_sql(sql: str) -> Tuple[bool, str]:
    """Validate that SQL contains only a single read-only SELECT/WITH statement."""
    if not sql or not sql.strip():
        return False, "Blocked"

    cleaned = strip_sql_comments(sql)
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()

    if not cleaned:
        return False, "Blocked"

    masked = _mask_single_quoted_literals(cleaned)
    if ";" in masked:
        logger.warning("Blocked")
        return False, "Blocked"

    if not re.match(r"^(SELECT|WITH)\b", masked, re.IGNORECASE):
        logger.warning("Blocked")
        return False, "Blocked"

    if _FORBIDDEN_PATTERN.search(masked):
        logger.warning("Blocked")
        return False, "Blocked"

    return True, "OK"


# Purpose : Guarantee a query cannot return unbounded rows from Snowflake
# Input   : sql (str), max_rows (int)
# Output  : SQL string without trailing semicolon and bounded by LIMIT
def enforce_row_limit(sql: str, max_rows: int = 200) -> str:
    """Append LIMIT clause if no LIMIT or FETCH clause is present."""
    cleaned = strip_sql_comments(sql)
    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()

    if not re.search(r"\b(LIMIT|FETCH)\b", _mask_single_quoted_literals(cleaned), re.IGNORECASE):
        cleaned = f"{cleaned}\nLIMIT {max_rows}"

    return cleaned


# --- end of SQL Read-Only Guard -----------------------------------------------


# --- Snowflake Query Execution ------------------------------------------------

def _sanitize_value(value: Any) -> Any:
    if isinstance(value, (datetime, date, time)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def _open_structured_connection(settings: Settings):
    return snowflake.connector.connect(
        user=settings.sf_structured_user,
        password=settings.sf_structured_password,
        account=settings.sf_structured_account,
        warehouse=settings.sf_structured_warehouse,
        database=settings.sf_structured_database,
        schema=settings.sf_structured_schema,
        role=settings.sf_structured_role,
        login_timeout=15,
        network_timeout=settings.sql_timeout_sec + 5,
    )


# Purpose : Run a validated read-only SQL query against Snowflake Structured DB
# Input   : sql (str), settings (optional Settings)
# Output  : dict { ok, sql, columns, rows, error }
# Why/Note: Enforces validation, 30s cursor timeout, and 200-row fetch cap
def execute_readonly_query(
    sql: str,
    settings: Optional[Settings] = None,
) -> Dict[str, Any]:
    """Validate and execute a read-only SQL query against Snowflake."""
    cfg = settings or get_settings()
    is_valid, status_msg = validate_readonly_sql(sql)
    if not is_valid:
        return {
            "ok": False,
            "sql": sql,
            "columns": [],
            "rows": [],
            "error": status_msg,
        }

    bounded_sql = enforce_row_limit(sql, cfg.sql_max_rows)
    conn = None
    cursor = None
    try:
        conn = _open_structured_connection(cfg)
        cursor = conn.cursor()
        cursor.execute(bounded_sql, timeout=cfg.sql_timeout_sec)

        columns = [desc[0] for desc in (cursor.description or [])]
        raw_rows = cursor.fetchmany(cfg.sql_max_rows)
        rows = [
            {col: _sanitize_value(val) for col, val in zip(columns, row)}
            for row in raw_rows
        ]
        return {
            "ok": True,
            "sql": bounded_sql,
            "columns": columns,
            "rows": rows,
            "error": "",
        }
    except Exception as exc:
        return {
            "ok": False,
            "sql": bounded_sql,
            "columns": [],
            "rows": [],
            "error": str(exc),
        }
    finally:
        if cursor is not None:
            cursor.close()
        if conn is not None:
            conn.close()


# --- end of Snowflake Query Execution -----------------------------------------
