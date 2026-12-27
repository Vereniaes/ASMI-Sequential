# Todo:
# -> test FastAPI endpoints for ASMI Sequential backend
#     -> verify /healthz, /api/v1/info, /api/v1/sessions, and /api/v1/chat
#     -> verify write-query fast rejection and empty-question validation

from fastapi.testclient import TestClient

import app as api_module


# --- API Endpoint Tests -------------------------------------------------------

client = TestClient(api_module.app)


def test_healthz_returns_ok_and_architecture_metadata() -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "asmi-seq"
    assert body["architecture"] == "sequential"
    assert body["port"] == 8001


def test_info_exposes_uniform_experiment_control_variables() -> None:
    response = client.get("/api/v1/info")
    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "asmi-seq"
    assert body["architecture"] == "sequential"
    assert body["model"] == "gpt-5.4-mini"
    assert body["budget_limit_usd"] == 0.07
    assert body["max_retries"] == 3
    assert body["max_llm_calls"] == 24
    assert body["sql_timeout_sec"] == 30
    assert body["sql_max_rows"] == 200
    assert body["total_timeout_sec"] == 300


def test_create_session_generates_prefixed_identifier() -> None:
    response = client.post("/api/v1/sessions")
    assert response.status_code == 200
    body = response.json()
    assert body["session_id"].startswith("seq_")
    assert body["architecture"] == "sequential"


def test_chat_endpoint_rejects_write_query_end_to_end_with_zero_llm_calls(
    monkeypatch, tmp_path
) -> None:
    original_run = api_module.run_chat_turn

    def _run_in_tmp_log(**kwargs):
        kwargs["log_dir"] = tmp_path
        return original_run(**kwargs)

    monkeypatch.setattr(api_module, "run_chat_turn", _run_in_tmp_log)

    response = client.post(
        "/api/v1/chat",
        json={"question": "Tolong hapus semua data panen tahun 2024 di database."},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["is_rejected"] is True
    assert body["success_flag"] == 1
    assert body["llm_calls_count"] == 0
    assert body["architecture"] == "sequential"
    assert body["log_file"].endswith(".txt")


def test_chat_endpoint_rejects_whitespace_only_question_with_422() -> None:
    response = client.post("/api/v1/chat", json={"question": "   "})
    assert response.status_code == 422


# --- end of API Endpoint Tests ------------------------------------------------
