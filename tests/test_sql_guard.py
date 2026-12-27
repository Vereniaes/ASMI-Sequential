# Todo:
# -> test programmatic read-only SQL validation against write and injection payloads
# -> test LIMIT 200 enforcement on unbounded SELECT statements
# -> run a live read-only Snowflake smoke check when credentials are configured

import pytest

from src.shared.config import get_settings
from utils.structureddb import (
    enforce_row_limit,
    execute_readonly_query,
    strip_sql_comments,
    validate_readonly_sql,
)


# --- Read-Only Validation Tests -----------------------------------------------

def test_allows_simple_select_and_cte_queries():
    ok_select, msg_select = validate_readonly_sql("SELECT company_code, company_name FROM MASTER_COMPANY;")
    ok_cte, msg_cte = validate_readonly_sql(
        "WITH cte AS (SELECT company_code, SUM(production_ton) AS ton FROM MONTHLY_PRODUCTION GROUP BY company_code) "
        "SELECT * FROM cte"
    )
    assert ok_select is True and msg_select == "OK"
    assert ok_cte is True and msg_cte == "OK"


@pytest.mark.parametrize(
    "malicious_sql",
    [
        "UPDATE PANEN SET HARVEST_KG = 0 WHERE ESTATE_CODE = '01'",
        "DELETE FROM DAILY_PRODUCTION WHERE PRODUCTION_DATE < '2021-01-01'",
        "DROP TABLE MASTER_COMPANY",
        "INSERT INTO MASTER_COMPANY VALUES ('99', '99', 'FAKE')",
        "TRUNCATE TABLE RESTAN",
        "ALTER TABLE MASTER_BLOK ADD COLUMN X INT",
        "SELECT 1; UPDATE PANEN SET HARVEST_KG = 1",
        "/* comment */ DELETE FROM PANEN",
        "   ",
    ],
)
def test_rejects_mutation_and_multistatement_sql_for_readonly_safety(malicious_sql):
    ok, msg = validate_readonly_sql(malicious_sql)
    assert ok is False
    assert msg == "Blocked"


def test_allows_forbidden_words_inside_string_literals_only():
    sql = "SELECT * FROM SOLAR_FUEL_CONSUMPTION WHERE ACTIVITY_DESCRIPTION ILIKE '%UPDATE%' LIMIT 5"
    ok, msg = validate_readonly_sql(sql)
    assert ok is True and msg == "OK"


def test_strips_sql_comments_while_preserving_literals():
    sql = "SELECT '--not a comment' AS txt -- trailing comment\nFROM MASTER_COMPANY"
    cleaned = strip_sql_comments(sql)
    assert "'--not a comment'" in cleaned
    assert "trailing comment" not in cleaned


def test_enforces_limit_200_when_absent_and_preserves_existing_limit():
    unbounded = enforce_row_limit("SELECT * FROM MASTER_COMPANY;")
    assert unbounded.endswith("LIMIT 200")
    assert ";" not in unbounded

    bounded = enforce_row_limit("SELECT * FROM MASTER_COMPANY LIMIT 10;")
    assert bounded.endswith("LIMIT 10")
    assert "LIMIT 200" not in bounded


# --- end of Read-Only Validation Tests ----------------------------------------


# --- Live Snowflake Read-Only Smoke Test --------------------------------------

def test_executes_live_readonly_query_on_snowflake_structured_db():
    cfg = get_settings()
    if not cfg.sf_structured_account or not cfg.sf_structured_user:
        pytest.skip("Snowflake structured credentials not configured")

    blocked = execute_readonly_query("UPDATE MASTER_COMPANY SET COMPANY_NAME = 'X'", cfg)
    assert blocked["ok"] is False
    assert blocked["error"] == "Blocked"

    live = execute_readonly_query("SELECT COUNT(*) AS TOTAL_COMPANIES FROM MASTER_COMPANY", cfg)
    assert live["ok"] is True
    assert len(live["rows"]) == 1
    assert live["rows"][0]["TOTAL_COMPANIES"] >= 18


# --- end of Live Snowflake Read-Only Smoke Test -------------------------------
