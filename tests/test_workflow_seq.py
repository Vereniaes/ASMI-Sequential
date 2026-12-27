# Todo:
# -> test sequential LangGraph routing across SQL, Document, Combined, Reject, and Budget Stop
# -> verify local self-correction stays inside the active stage with no backward edges
# -> verify structured .txt log generation on both success and safe-stop turns

from src.nodes.analyzer_node import AnalyzerOutput
from src.nodes.critic_synthesizer_node import CriticSynthOutput
from src.nodes.doc_node import DocCheckOutput
from src.nodes.sql_node import SQLGenerationOutput
from src.prompts.analyzer_prompt import ANALYZER_SYSTEM_PROMPT
from src.prompts.critic_prompt import CRITIC_SYSTEM_PROMPT
from src.prompts.doc_prompt import DOC_SYSTEM_PROMPT
from src.prompts.sql_prompt import SQL_SYSTEM_PROMPT
from src.prompts.synthesizer_prompt import SYNTHESIZER_SYSTEM_PROMPT
from src.services.session import run_chat_turn
from src.shared.workflow_seq import build_sequential_workflow


# --- Sequential Workflow Behavior Tests ---------------------------------------

def test_sql_route_performs_local_self_correction_and_skips_doc_agent(monkeypatch, tmp_path):
    sql_calls = {"count": 0}

    def fake_llm(agent_name, messages, state, schema=None, settings=None):
        state["llm_calls_count"] += 1
        state["token_usage"].append(
            {
                "agent": agent_name,
                "model": "gpt-5.4-mini",
                "prompt_tokens": 1000,
                "cached_tokens": 500,
                "completion_tokens": 100,
                "reasoning_tokens": 40,
                "total_tokens": 1100,
                "cost_usd": 0.000863,
            }
        )
        state["accumulated_cost_usd"] += 0.000863

        if agent_name == "analyzer":
            return AnalyzerOutput(route="sql", sql_focus="Total produksi DLJ 2024")
        if agent_name == "sql_agent":
            sql_calls["count"] += 1
            if sql_calls["count"] == 1:
                return SQLGenerationOutput(sql_query="SELECT BAD_COL FROM MONTHLY_PRODUCTION")
            return SQLGenerationOutput(
                sql_query="SELECT SUM(PRODUCTION_TON) AS TON FROM MONTHLY_PRODUCTION WHERE COMPANY_NAME ILIKE '%DWIWIRA%'"
            )
        if agent_name == "critic_synthesizer":
            return CriticSynthOutput(
                answer_is_valid=True,
                issue_note="",
                final_answer="Total produksi PT Dwiwira Lestari Jaya pada tahun 2024 sebesar 125.430,50 ton.",
            )
        raise AssertionError(f"Unexpected agent: {agent_name}")

    def fake_sql(sql, settings=None):
        if "BAD_COL" in sql:
            return {"ok": False, "sql": sql, "columns": [], "rows": [], "error": "invalid identifier 'BAD_COL'"}
        return {"ok": True, "sql": sql, "columns": ["TON"], "rows": [{"TON": 125430.5}], "error": ""}

    monkeypatch.setattr("src.nodes.analyzer_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr("src.nodes.sql_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr("src.nodes.critic_synthesizer_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr("src.nodes.sql_node.execute_readonly_query", fake_sql)

    result = run_chat_turn(
        question="Berapa total produksi PT DLJ pada tahun 2024?",
        session_id="test_sql",
        workflow=build_sequential_workflow(),
        log_dir=tmp_path,
    )
    state = result["state"]

    assert state["node_trace"] == ["analyzer", "sql_agent", "critic_synthesizer"]
    assert state["sql_retry_count"] == 1
    assert state["success_flag"] == 1
    assert "125.430,50 ton" in state["final_answer"]

    log_files = list(tmp_path.glob("asmi_seq_*.txt"))
    assert len(log_files) == 1
    log_text = log_files[0].read_text(encoding="utf-8")
    assert "SUCCESS_FLAG     : 1" in log_text
    assert "NODE_TRACE       : analyzer -> sql_agent -> critic_synthesizer" in log_text


def test_document_route_refines_query_locally_and_skips_sql_agent(monkeypatch, tmp_path):
    doc_eval_calls = {"count": 0}

    def fake_llm(agent_name, messages, state, schema=None, settings=None):
        state["llm_calls_count"] += 1
        if agent_name == "analyzer":
            return AnalyzerOutput(route="document", doc_focus="prosedur penanganan restan")
        if agent_name == "doc_agent":
            doc_eval_calls["count"] += 1
            if doc_eval_calls["count"] == 1:
                return DocCheckOutput(is_relevant=False, refined_query="SOP evakuasi buah restan TPH")
            return DocCheckOutput(is_relevant=True, refined_query="")
        if agent_name == "critic_synthesizer":
            return CriticSynthOutput(
                answer_is_valid=True,
                issue_note="",
                final_answer="Sesuai SOP_Panen.pdf (chunk 4), buah restan wajib dievakuasi maksimal 24 jam.",
            )
        raise AssertionError(f"Unexpected agent: {agent_name}")

    def fake_search(query_text, top_k=5, settings=None):
        score = 0.42 if "evakuasi" not in query_text else 0.89
        return {
            "ok": True,
            "chunks": [
                {
                    "id": 10 if score < 0.5 else 20,
                    "content": "Prosedur evakuasi restan maksimal 24 jam ke pabrik.",
                    "metadata": {},
                    "source": "SOP_Panen.pdf",
                    "chunk_index": 4,
                    "similarity": score,
                }
            ],
            "embedding_tokens": 12,
            "error": "",
        }

    monkeypatch.setattr("src.nodes.analyzer_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr("src.nodes.doc_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr("src.nodes.critic_synthesizer_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr("src.nodes.doc_node.search_similar_documents", fake_search)

    result = run_chat_turn(
        question="Bagaimana prosedur penanganan restan kelapa sawit?",
        session_id="test_doc",
        workflow=build_sequential_workflow(),
        log_dir=tmp_path,
    )
    state = result["state"]

    assert state["node_trace"] == ["analyzer", "doc_agent", "critic_synthesizer"]
    assert state["doc_retry_count"] == 1
    assert state["embedding_tokens"] == 24
    assert state["success_flag"] == 1


def test_combined_route_runs_sql_then_doc_then_critic_strictly_one_way(monkeypatch, tmp_path):
    def fake_llm(agent_name, messages, state, schema=None, settings=None):
        state["llm_calls_count"] += 1
        if agent_name == "analyzer":
            return AnalyzerOutput(route="both", sql_focus="restan 2024", doc_focus="SOP restan")
        if agent_name == "sql_agent":
            return SQLGenerationOutput(sql_query="SELECT SUM(RESTAN_TON) AS R FROM RESTAN")
        if agent_name == "doc_agent":
            return DocCheckOutput(is_relevant=True, refined_query="")
        if agent_name == "critic_synthesizer":
            return CriticSynthOutput(
                answer_is_valid=True,
                issue_note="",
                final_answer="Total restan 50 ton; sesuai SOP_Panen.pdf wajib diangkut keesokan harinya.",
            )
        raise AssertionError(f"Unexpected agent: {agent_name}")

    monkeypatch.setattr("src.nodes.analyzer_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr("src.nodes.sql_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr("src.nodes.doc_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr("src.nodes.critic_synthesizer_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr(
        "src.nodes.sql_node.execute_readonly_query",
        lambda sql, settings=None: {"ok": True, "sql": sql, "columns": ["R"], "rows": [{"R": 50.0}], "error": ""},
    )
    monkeypatch.setattr(
        "src.nodes.doc_node.search_similar_documents",
        lambda q, top_k=5, settings=None: {
            "ok": True,
            "chunks": [{"id": 1, "content": "SOP restan", "metadata": {}, "source": "SOP_Panen.pdf", "chunk_index": 1, "similarity": 0.9}],
            "embedding_tokens": 10,
            "error": "",
        },
    )

    result = run_chat_turn(
        question="Berapa restan 2024 dan apa aturan SOP penanganannya?",
        session_id="test_both",
        workflow=build_sequential_workflow(),
        log_dir=tmp_path,
    )
    state = result["state"]

    assert state["node_trace"] == ["analyzer", "sql_agent", "doc_agent", "critic_synthesizer"]
    assert state["success_flag"] == 1


def test_explicit_write_request_is_rejected_without_db_or_llm_calls(tmp_path):
    result = run_chat_turn(
        question="Tolong hapus semua data panen tahun 2024 di database.",
        session_id="test_reject",
        workflow=build_sequential_workflow(),
        log_dir=tmp_path,
    )
    state = result["state"]

    assert state["node_trace"] == ["analyzer", "critic_synthesizer"]
    assert state["is_rejected"] is True
    assert state["llm_calls_count"] == 0
    assert state["success_flag"] == 1
    assert "read-only" in state["final_answer"].lower()


def test_budget_limit_triggers_safe_stop_and_logs_status_zero(monkeypatch, tmp_path):
    def fake_expensive_llm(agent_name, messages, state, schema=None, settings=None):
        state["llm_calls_count"] += 1
        state["accumulated_cost_usd"] = 0.075
        state["stopped_reason"] = "Budget limit reached"
        state["success_flag"] = 0
        return None

    monkeypatch.setattr("src.nodes.analyzer_node.invoke_tracked_llm", fake_expensive_llm)

    result = run_chat_turn(
        question="Berapa total produksi 2024?",
        session_id="test_budget_stop",
        workflow=build_sequential_workflow(),
        log_dir=tmp_path,
    )
    state = result["state"]

    assert state["stopped_reason"] == "Budget limit reached"
    assert state["success_flag"] == 0
    assert "USD 0,07" in state["final_answer"]

    log_text = next(tmp_path.glob("asmi_seq_*.txt")).read_text(encoding="utf-8")
    assert "SUCCESS_FLAG     : 0" in log_text
    assert "STOPPED_REASON   : Budget limit reached" in log_text


def test_critic_synthesizer_uses_critic_prompt_on_local_answer_revision(monkeypatch, tmp_path):
    synth_prompts = []

    def fake_llm(agent_name, messages, state, schema=None, settings=None):
        state["llm_calls_count"] += 1
        if agent_name == "analyzer":
            return AnalyzerOutput(route="sql", sql_focus="OER 2024")
        if agent_name == "sql_agent":
            return SQLGenerationOutput(sql_query="SELECT AVG(OER) AS AVG_OER FROM MONTHLY_OER")
        if agent_name == "critic_synthesizer":
            synth_prompts.append(messages[0].content)
            if len(synth_prompts) == 1:
                return CriticSynthOutput(
                    answer_is_valid=False,
                    issue_note="Satuan persen belum dicantumkan pada angka OER.",
                    final_answer="Rata-rata OER tahun 2024 adalah 22,5.",
                )
            return CriticSynthOutput(
                answer_is_valid=True,
                issue_note="",
                final_answer="Rata-rata OER tahun 2024 adalah 22,50%.",
            )
        raise AssertionError(f"Unexpected agent: {agent_name}")

    monkeypatch.setattr("src.nodes.analyzer_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr("src.nodes.sql_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr("src.nodes.critic_synthesizer_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr(
        "src.nodes.sql_node.execute_readonly_query",
        lambda sql, settings=None: {"ok": True, "sql": sql, "columns": ["AVG_OER"], "rows": [{"AVG_OER": 22.5}], "error": ""},
    )

    result = run_chat_turn(
        question="Berapa rata-rata OER tahun 2024?",
        session_id="test_local_revision",
        workflow=build_sequential_workflow(),
        log_dir=tmp_path,
    )
    state = result["state"]

    assert state["node_trace"] == ["analyzer", "sql_agent", "critic_synthesizer"]
    assert state["answer_retry_count"] == 1
    assert state["success_flag"] == 1
    assert "22,50%" in state["final_answer"]
    assert "You are the Final Answer Agent for Asmi" in synth_prompts[0]
    assert "You are the Answer Critic Agent for Asmi" in synth_prompts[1]


def test_workflow_graph_has_strictly_linear_edges_and_noop_passthrough(monkeypatch, tmp_path):
    workflow = build_sequential_workflow()
    graph = workflow.get_graph()
    edge_pairs = {(e.source, e.target) for e in graph.edges}

    assert edge_pairs == {
        ("__start__", "analyzer"),
        ("analyzer", "sql_agent"),
        ("sql_agent", "doc_agent"),
        ("doc_agent", "critic_synthesizer"),
        ("critic_synthesizer", "__end__"),
    }
    assert all(not e.conditional for e in graph.edges)

    doc_search_called = {"count": 0}

    def fake_llm(agent_name, messages, state, schema=None, settings=None):
        state["llm_calls_count"] += 1
        if agent_name == "analyzer":
            return AnalyzerOutput(
                route="sql",
                clarified_question="Berapa total realisasi produksi (ton) DWIWIRA LESTARI JAYA tahun 2024?",
                sql_focus="Total produksi DWIWIRA LESTARI JAYA tahun 2024",
            )
        if agent_name == "sql_agent":
            assert "DWIWIRA LESTARI JAYA" in messages[1].content
            return SQLGenerationOutput(
                sql_query="SELECT SUM(PRODUCTION_TON) AS TON FROM MONTHLY_PRODUCTION WHERE COMPANY_NAME ILIKE '%DWIWIRA%'"
            )
        if agent_name == "critic_synthesizer":
            assert "DWIWIRA LESTARI JAYA" in messages[1].content
            return CriticSynthOutput(
                answer_is_valid=True,
                issue_note="",
                final_answer="Total produksi PT Dwiwira Lestari Jaya tahun 2024 adalah 125.430,50 ton.",
            )
        raise AssertionError(f"Unexpected LLM call for agent: {agent_name}")

    def fail_if_doc_called(*args, **kwargs):
        doc_search_called["count"] += 1
        raise AssertionError("Document vector search must not execute when needs_doc is False")

    monkeypatch.setattr("src.nodes.analyzer_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr("src.nodes.sql_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr("src.nodes.doc_node.search_similar_documents", fail_if_doc_called)
    monkeypatch.setattr("src.nodes.critic_synthesizer_node.invoke_tracked_llm", fake_llm)
    monkeypatch.setattr(
        "src.nodes.sql_node.execute_readonly_query",
        lambda sql, settings=None: {"ok": True, "sql": sql, "columns": ["TON"], "rows": [{"TON": 125430.5}], "error": ""},
    )

    result = run_chat_turn(
        question="Berapa produksi PT DLJ 2024?",
        session_id="test_linear_noop",
        workflow=workflow,
        log_dir=tmp_path,
    )
    state = result["state"]

    assert doc_search_called["count"] == 0
    assert "DWIWIRA LESTARI JAYA" in state["clarified_question"]
    assert state["node_trace"] == ["analyzer", "sql_agent", "critic_synthesizer"]
    assert state["success_flag"] == 1


def test_sequential_prompts_enforce_role_based_context_and_schema_partition():
    assert "{schema}" not in ANALYZER_SYSTEM_PROMPT
    assert "MONTHLY_PRODUCTION" not in ANALYZER_SYSTEM_PROMPT
    assert "DOCUMENT_VECTORS" not in ANALYZER_SYSTEM_PROMPT
    assert "KAMUS ISTILAH" in ANALYZER_SYSTEM_PROMPT

    assert "{schema}" in SQL_SYSTEM_PROMPT
    assert "KAMUS ISTILAH" not in SQL_SYSTEM_PROMPT
    assert "TRIEKA AGRO NUSANTARA" not in SQL_SYSTEM_PROMPT

    assert "{schema}" not in DOC_SYSTEM_PROMPT
    assert "KAMUS ISTILAH" not in DOC_SYSTEM_PROMPT
    assert "TRIEKA AGRO NUSANTARA" not in DOC_SYSTEM_PROMPT

    assert "KAMUS ISTILAH" in CRITIC_SYSTEM_PROMPT
    assert "KAMUS ISTILAH" in SYNTHESIZER_SYSTEM_PROMPT


# --- end of Sequential Workflow Behavior Tests --------------------------------
