# ASMI-Seq - Perencanaan Proyek Agentic RAG Arsitektur Sekuensial

Dokumen ini berisi spesifikasi struktur folder, endpoint REST FastAPI, desain alur kerja, kontrol eksperimen, dan tahapan implementasi untuk layanan backend **ASMI Sequential Architecture (`asmi-seq`)** pada port `8001`. Antarmuka pengguna terpadu untuk berinteraksi dengan layanan ini tersedia pada `../asmi-interface` (port `8080`).

Referensi pengetahuan bersama proyek tersimpan pada:
- [01-project-context-and-metrics.md](../knowledge/01-project-context-and-metrics.md)
- [02-snowflake-schemas-and-domain.md](../knowledge/02-snowflake-schemas-and-domain.md)
- [03-langgraph-openai-and-code-standards.md](../knowledge/03-langgraph-openai-and-code-standards.md)
- [001-sequential-workflow-design.md](../knowledge/adr/001-sequential-workflow-design.md)
- [004-fastapi-backends-and-unified-interface.md](../knowledge/adr/004-fastapi-backends-and-unified-interface.md)

---

## 1. Ringkasan Konsep Arsitektur Sekuensial

Merujuk Bab II Subbab 2.1.11.1 dan Bab III Subbab 3.3.4.3 (Gambar 3.2 Proposal Skripsi), **Sequential Architecture** menjalankan unit pemrosesan agen dalam urutan linear tetap satu arah:

1. **Analisis Pertanyaan (`analyzer_node`)**: membaca pertanyaan bahasa alami dengan prompt **konteks jargon dan guardrails saja (tanpa `<SCHEMA>` tabel)** untuk memperjelas pertanyaan (`clarified_question`, mengekspansi singkatan PT, estate, jargon sawit, dan istilah aplikasi internal) serta menetapkan kebutuhan sumber (`sql`, `document`, `both`, atau `reject`).
2. **SQL Agent (`sql_node`)**: menerima `clarified_question` dari tahap pertama bersama prompt **`<SCHEMA>` 18 tabel dan guardrails SQL saja (tanpa kamus jargon)**. Bila `needs_sql=False` atau ditolak, node otomatis menjadi *no-op pass-through* dan langsung meneruskan state ke tahap berikutnya. Bila aktif dan terjadi error eksekusi atau hasil kosong, perbaikan dilakukan melalui **Self-correction SQL secara lokal** di dalam tahap ini (maksimal 3 putaran selama biaya masih di bawah USD 0,07).
3. **Document Agent (`doc_node`)**: bila `needs_doc=False` (atau ditolak), node otomatis tidak melakukan aksi (*no-op pass-through*) dan meneruskan state langsung ke `critic_synthesizer`. Bila aktif, menjalankan pencarian Top-5 chunk SOP berbasis `doc_focus` / `clarified_question` hasil Analyzer dengan prompt **guardrails retrieval saja (tanpa kamus jargon)** serta **Self-correction dokumen secara lokal** (maksimal 3 putaran).
4. **Pemeriksa Bukti dan Penyusun Jawaban (`critic_synthesizer_node`)**: merapikan dan memverifikasi bukti SQL dan/atau SOP terkumpul menggunakan prompt **konteks jargon lengkap dan guardrails** untuk menghasilkan jawaban berbahasa Indonesia atau penolakan beralasan, dengan **Koreksi jawaban secara lokal** maksimal 3 putaran tanpa pernah kembali ke agen sebelumnya.
5. **Respons Akhir**: mengembalikan JSON terstruktur berisi jawaban akhir, catatan sumber rujukan, metrik token/biaya/latency melalui FastAPI `POST /api/v1/chat`, serta menyimpan jejak eksekusi lengkap ke file `log/*.txt`.

---

## 2. Diagram Alur Kerja (Selaras Gambar 3.2 Proposal Skripsi)

```mermaid
flowchart LR
    accTitle: Alur Kerja ASMI Sequential Architecture
    accDescr: Diagram alur linear murni satu garis lurus dari Analisis Pertanyaan (Konteks + Guardrails), SQL Agent (Schema + Guardrails, pass-through bila tidak perlu), Document Agent (Guardrails, pass-through bila tidak perlu), hingga Pemeriksa Bukti dan Penyusun Jawaban (Konteks + Guardrails) menuju Respons Akhir.

    start_in["Pertanyaan Pengguna"] --> analyzer["Analisis Pertanyaan (Konteks + Guardrails -> clarified_question)"]
    analyzer --> sql_agent["SQL Agent (Schema saja / pass-through)"]
    sql_agent -.->|"Self-correction SQL (lokal, maks 3x, biaya < USD 0,07)"| sql_agent
    sql_agent --> doc_agent["Document Agent (Guardrails saja / pass-through)"]
    doc_agent -.->|"Self-correction Dokumen (lokal, maks 3x, biaya < USD 0,07)"| doc_agent
    doc_agent --> critic_synth["Pemeriksa Bukti & Penyusun Jawaban (Konteks + Guardrails)"]
    critic_synth -.->|"Koreksi Jawaban (lokal, maks 3x, biaya < USD 0,07)"| critic_synth
    critic_synth --> final_out["Respons Akhir dan Simpan Log .txt"]
```

---

## 3. Perencanaan Struktur Folder dan Spesifikasi File

Struktur direktori memisahkan layanan API FastAPI (`app.py` pada port `8001`), modul agen (`src/`), konektor database read-only (`utils/`), dan log eksekusi (`log/`), sedangkan catatan ADR dipusatkan pada `../knowledge/adr/` dan UI terpadu berada di `../asmi-interface/`:

```text
asmi-seq/
├── app.py
├── src/
│   ├── __init__.py
│   ├── nodes/
│   │   ├── __init__.py
│   │   ├── analyzer_node.py
│   │   ├── sql_node.py
│   │   ├── doc_node.py
│   │   └── critic_synthesizer_node.py
│   ├── prompts/
│   │   ├── __init__.py
│   │   ├── schema_catalog.py
│   │   ├── analyzer_prompt.py
│   │   ├── sql_prompt.py
│   │   ├── doc_prompt.py
│   │   ├── critic_prompt.py
│   │   └── synthesizer_prompt.py
│   ├── shared/
│   │   ├── __init__.py
│   │   ├── config.py
│   │   ├── token_tracker.py
│   │   ├── logger.py
│   │   └── workflow_seq.py
│   └── services/
│       ├── __init__.py
│       ├── state.py
│       └── session.py
├── utils/
│   ├── __init__.py
│   ├── structureddb.py
│   └── vectordb.py
├── log/
│   └── .gitkeep
├── tests/
│   ├── conftest.py
│   ├── test_api.py
│   ├── test_sql_guard.py
│   ├── test_token_tracker.py
│   └── test_workflow_seq.py
├── .env.example
├── Dockerfile
├── pytest.ini
├── requirements.txt
└── README.md
```

### Rincian Tanggung Jawab per File

| File | Tanggung Jawab Utama | Fungsi / Kelas Inti | Input -> Output |
| :--- | :--- | :--- | :--- |
| `app.py` | Layanan REST FastAPI stateless (port `8001`) + validasi Pydantic + CORS | `healthz()`, `service_info()`, `create_session()`, `chat_turn()` | Payload HTTP JSON -> Jawaban ASMI + metrik token, latency, biaya USD, rute node, bukti SQL/SOP |
| `src/services/state.py` | Definisi tipe `AgentState` bersama lintas node | `AgentState(TypedDict)`, `create_initial_state()` | Pertanyaan, `session_id`, chat history -> Dict `AgentState` terinisialisasi |
| `src/services/session.py` | Orkestrasi satu putaran pertanyaan, reset memori sesi, dan pemanggilan logger | `run_chat_turn()`, `reset_session()` | `question`, `session_id`, `chat_history` -> State akhir lengkap beserta metrik & path log |
| `src/shared/config.py` | Memuat `.env` dan seluruh konstanta kontrol eksperimen | `Settings`, `get_settings()` | Environment variables -> Objek konfigurasi baku (`gpt-5.4-mini` (tarif resmi input USD 0,75 / cached USD 0,075 / output USD 4,50 per 1M token), batas USD 0,07, batas 3 retry, 24 call, 300s) |
| `src/shared/token_tracker.py` | Wrapper tunggal pemanggilan LLM `gpt-5.4-mini` (tarif resmi input USD 0,75 / cached USD 0,075 / output USD 4,50 per 1M token), perhitungan Persamaan (2.7), dan budget guard | `invoke_tracked_llm()`, `calculate_cost_usd()`, `check_guardrails()` | Messages + schema opsional + `AgentState` -> Output LLM + pembaruan `token_usage` & `accumulated_cost_usd` |
| `src/shared/logger.py` | Penulis rekaman jejak eksekusi dan metrik ke `log/*.txt` | `write_run_log()` | State akhir & latency -> File `log/asmi_seq_<tanggal>.txt` (append terstruktur) |
| `src/shared/workflow_seq.py` | Perakitan `StateGraph` linear murni 4 edge tetap (`START -> analyzer -> sql_agent -> doc_agent -> critic_synthesizer -> END`) tanpa conditional edge | `build_sequential_workflow()` | `AgentState` -> Compiled LangGraph runnable |
| `src/nodes/analyzer_node.py` | Klarifikasi pertanyaan berbasis jargon PT TAP (`clarified_question`) + klasifikasi kebutuhan sumber (`sql`, `document`, `both`, `reject`) tanpa membaca skema tabel | `analyzer_node(state)` | `question`, `chat_history` -> `clarified_question`, `route_plan`, `needs_sql`, `needs_doc`, `rejection_reason` |
| `src/nodes/sql_node.py` | Pass-through bila `needs_sql=False`; generasi SQL Snowflake berbasis `<SCHEMA>` + `clarified_question` + self-correction lokal maks 3x | `sql_node(state)` | `clarified_question`, skema 18 tabel -> `sql_query`, `sql_columns`, `sql_rows`, `sql_error`, `sql_retry_count` |
| `src/nodes/doc_node.py` | Pass-through bila `needs_doc=False`; pencarian Top-5 chunk SOP berbasis `doc_focus`/`clarified_question` + self-correction lokal maks 3x | `doc_node(state)` | `clarified_question`, `doc_focus` -> `doc_chunks`, `doc_query_used`, `doc_retry_count` |
| `src/nodes/critic_synthesizer_node.py` | Pemeriksaan bukti dan penyusunan jawaban bahasa Indonesia dengan konteks jargon lengkap + koreksi jawaban lokal maks 3x | `critic_synthesizer_node(state)` | `question`, `clarified_question`, `sql_rows`, `doc_chunks` -> `final_answer`, `evidence_sufficient`, `answer_retry_count` |
| `src/prompts/schema_catalog.py` | Katalog statis 18 tabel aktif Snowflake (`STRUCTURED_SCHEMA_CATALOG`) untuk injeksi placeholder `{schema}` khusus di `sql_node.py` | `STRUCTURED_SCHEMA_CATALOG` | Konstanta skema DDL terverifikasi Snowflake |
| `src/prompts/analyzer_prompt.py` | Prompt mandiri Analyzer Agent (0 import, **Konteks jargon + Guardrails saja tanpa `<SCHEMA>` tabel**) | `ANALYZER_SYSTEM_PROMPT`, `ANALYZER_USER_TEMPLATE` | Diimpor dan diformat langsung di `analyzer_node.py` |
| `src/prompts/sql_prompt.py` | Prompt mandiri SQL Agent (0 import, **`<SCHEMA>` + 5 contoh few-shot SQL + Guardrails SQL saja tanpa kamus jargon**) | `SQL_SYSTEM_PROMPT`, `SQL_USER_TEMPLATE` | Diimpor dan diformat langsung di `sql_node.py` |
| `src/prompts/doc_prompt.py` | Prompt mandiri Document Agent (0 import, **ROLE + Guardrails retrieval saja tanpa kamus jargon**) | `DOC_SYSTEM_PROMPT`, `DOC_USER_TEMPLATE` | Diimpor dan diformat langsung di `doc_node.py` |
| `src/prompts/critic_prompt.py` | Prompt mandiri Answer Critic untuk putaran `Koreksi jawaban` lokal (0 import, audit angka/satuan/kutipan/format Indonesia) | `CRITIC_SYSTEM_PROMPT`, `CRITIC_USER_TEMPLATE` | Diimpor dan diformat di `critic_synthesizer_node.py` (attempt >= 1) |
| `src/prompts/synthesizer_prompt.py` | Prompt mandiri Penyusun Jawaban Bahasa Indonesia (0 import, format angka `357.915,74`, anti-jargon, URL, 15 istilah, 18 PT, 61 estate) | `SYNTHESIZER_SYSTEM_PROMPT`, `SYNTHESIZER_USER_TEMPLATE` | Diimpor dan diformat di `critic_synthesizer_node.py` (attempt 0) |
| `utils/structureddb.py` | Koneksi Snowflake Structured read-only, validator SQL non-mutasi, timeout 30s, `LIMIT 200` | `validate_readonly_sql()`, `execute_readonly_query()` | Query SQL -> `(columns, rows)` tersanitasi JSON atau pesan error eksplisit |
| `utils/vectordb.py` | Koneksi Snowflake Vector read-only, generator embedding `text-embedding-3-small`, dan query cosine similarity Top-5 | `embed_query_text()`, `search_similar_documents()` | String pertanyaan -> `(chunks, embedding_tokens)` berisi `ID`, `CONTENT`, `SOURCE`, `CHUNK_INDEX`, `SIMILARITY` |
| `tests/*.py` | Living documentation (Lapisan 4) menguji kontrak FastAPI, keamanan SQL, rumus biaya, dan alur sekuensial | `pytest` unit & API tests | Verifikasi otomatis sebelum dijalankan di localhost |

---

## 4. Rancangan `AgentState` dan Mekanisme Self-Correction Lokal

Field inti `AgentState` pada `src/services/state.py`:
- **Identitas & Input**: `session_id`, `question`, `chat_history` (ringkas untuk konteks multi-turn).
- **Keputusan Analisis**: `needs_sql` (`bool`), `needs_doc` (`bool`), `is_rejected` (`bool`), `rejection_reason` (`str`).
- **Hasil SQL**: `sql_query`, `sql_columns`, `sql_rows`, `sql_error`, `sql_retry_count`.
- **Hasil Dokumen**: `doc_query_used`, `doc_chunks`, `doc_error`, `doc_retry_count`.
- **Hasil Akhir & Bukti**: `evidence_sufficient` (`bool`), `critic_notes`, `answer_retry_count`, `final_answer`.
- **Pelacakan & Guardrail**: `node_trace` (`list[str]`), `token_usage` (`list[dict]`), `embedding_tokens` (`int`), `llm_calls_count` (`int`), `accumulated_cost_usd` (`float`), `start_time` (`float`), `stopped_reason` (`str`), `success_flag` (`int`: `1` atau `0`).

Mekanisme Self-Correction Lokal (khas Arsitektur Sekuensial):
1. **Lokal pada `sql_node`**: setiap kali query gagal divalidasi (`validate_readonly_sql`) atau gagal dieksekusi di Snowflake, pesan error diberikan kembali ke `gpt-5.4-mini` (tarif resmi input USD 0,75 / cached USD 0,075 / output USD 4,50 per 1M token) di dalam loop internal `sql_node` hingga maksimal `3` kali perbaikan selama `check_guardrails(state)` masih lolos.
2. **Lokal pada `doc_node`**: setelah menarik Top-5 chunk dari `DOCUMENT_VECTORS`, model mengevaluasi secara singkat relevansi chunk; jika belum relevan (misal kata kunci terlalu sempit), `doc_node` mereformulasi query pencarian secara lokal maksimal `3` kali selama anggaran tersedia.
3. **Lokal pada `critic_synthesizer_node`**: setelah menyusun draf jawaban berbasis bukti SQL/SOP yang sudah terkunci, langkah verifikasi lokal memastikan angka, satuan, dan sumber kutipan sesuai bukti; jika belum selaras, draf direvisi lokal maksimal `3` kali tanpa pernah mengulang pemanggilan `sql_node` atau `doc_node`.

---

## 5. Spesifikasi Komponen Seragam (Kontrol Eksperimen)

### 5.1 Model LLM, Embedding, dan Batas Pengaman
- LLM: `gpt-5.4-mini` (tarif resmi input USD 0,75 / cached USD 0,075 / output USD 4,50 per 1M token), `reasoning_effort="medium"`, `max_completion_tokens=4096`, tanpa `temperature`.
- Embedding: `text-embedding-3-small` (1.536 dimensi), query Snowflake memakai `VECTOR_COSINE_SIMILARITY(CONTENT_VECTOR, PARSE_JSON(%s)::VECTOR(FLOAT, 1536))` Top-5.
- Hard guardrails per pertanyaan: biaya maksimum `USD 0,07`, maksimal `3` putaran koreksi, maksimal `24` panggilan LLM, query timeout `30` detik, batas `200` baris hasil SQL, total timeout `300` detik.

### 5.2 Format Output Log (`.txt`)
Setiap eksekusi pertanyaan ditambahkan ke `log/asmi_seq_YYYYMMDD.txt` menggunakan format blok terstruktur yang mudah dibaca manusia dan mudah di-parse untuk rekap 5 metrik:

```text
================================================================================
TIMESTAMP        : 2026-12-23T12:30:00+07:00
ARCHITECTURE     : sequential
SESSION_ID       : sess_xxxx
SUCCESS_FLAG     : 1
STOPPED_REASON   : none
LATENCY_SEC      : 8.421
NODE_TRACE       : analyzer -> sql_agent -> critic_synthesizer
LLM_CALLS        : 3
RETRIES          : sql=1, doc=0, answer=0
TOKENS_LLM       : input=4200, cached=2400, output=610, total=4810
TOKENS_EMBEDDING : 0
MODEL_COST_USD   : 0.001730
EMBED_COST_USD   : 0.000000
QUESTION         : ...
SQL_QUERY        : ...
SQL_ROWS_COUNT   : 12
DOC_SOURCES      : []
FINAL_ANSWER     : ...
TOKEN_BREAKDOWN  : [{"agent": "analyzer", ...}, ...]
================================================================================
```

### 5.3 Kontrak Endpoint FastAPI (`app.py`, Port `8001`)
| Method & Path | Fungsi | Keterangan |
| :--- | :--- | :--- |
| `GET /healthz` | Liveness check | Mengembalikan status `ok`, arsitektur, model, port, dan timestamp UTC |
| `GET /api/v1/info` | Info eksperimen | Mengembalikan parameter kontrol seragam (`gpt-5.4-mini`, `USD 0,07`, max retry `3`, max call `24`) |
| `POST /api/v1/sessions` | Buat sesi | Menghasilkan `session_id` baru berawalan `seq_` |
| `POST /api/v1/chat` | Eksekusi chat | Menjalankan `run_chat_turn()` di worker threadpool (non-blocking) dan menulis file `log/*.txt` |
| `GET /docs` | Swagger UI | Dokumentasi interaktif OpenAPI bawaan FastAPI |

Cara menjalankan layanan secara mandiri:
```bash
uvicorn app:app --host 0.0.0.0 --port 8001
```
Atau jalankan seluruh 3 API bersama antarmuka terpadu `../asmi-interface` (`http://localhost:8080`) menggunakan `../run_all.sh`.

### 5.4 Dependency Minimal (`requirements.txt`) dan Docker
- Paket minimal: `fastapi>=0.115.0`, `uvicorn>=0.34.0`, `httpx>=0.28.0`, `langgraph>=1.0.8`, `langchain-openai>=1.1.9`, `langchain-core>=1.2.0`, `openai>=2.24.0`, `pydantic>=2.11.0`, `snowflake-connector-python>=3.16.0`, `python-dotenv>=1.0.0`, `pytest>=8.0.0`.
- `Dockerfile`: berbasis `python:3.10-slim`, menyalin proyek, memasang `requirements.txt`, mengekspos port `8001`, dan menjalankan `uvicorn app:app --host 0.0.0.0 --port 8001`.

---

## 6. Tahapan Implementasi Bertahap (To-Do Checklist)

Seluruh kode Python pada Tahap 1 sampai Tahap 7 wajib mengikuti standar komentar `# Todo:` arrow tree, pembatas seksi `# --- [Section] ---`, dan 4 lapisan dokumentasi pada [03-langgraph-openai-and-code-standards.md](../knowledge/03-langgraph-openai-and-code-standards.md).

- [x] **Tahap 0**: Penyusunan folder `knowledge/` dan blueprint planning detail `README.md`.
- [x] **Tahap 1**: Membuat struktur fondasi (`requirements.txt`, `.env.example`, `.env`, `.gitignore`, `src/shared/config.py`, `src/services/state.py`, dan ADR pada `../knowledge/adr/001-sequential-workflow-design.md`).
- [x] **Tahap 2**: Mengimplementasikan koneksi Snowflake read-only (`utils/structureddb.py` dengan SQL validator berlapis dan `utils/vectordb.py` dengan OpenAI embedding 1.536-dim serta filter zero-vector `NaN`) beserta pengujian koneksi live Snowflake.
- [x] **Tahap 3**: Mengimplementasikan `src/shared/token_tracker.py` (Persamaan 2.7 tarif `gpt-5.4-mini` dengan `cached_tokens` dan budget guard USD 0,07) serta `src/shared/logger.py` (output `.txt`).
- [x] **Tahap 4**: Menyusun `src/prompts/schema_catalog.py` serta file prompt terpisah per agen (`analyzer_prompt.py`, `sql_prompt.py`, `doc_prompt.py`, `critic_prompt.py`, `synthesizer_prompt.py`) dengan pemisahan eksplisit `ROLE`, `GUARDRAILS`, dan `CONTEXT`.
- [x] **Tahap 5**: Mengimplementasikan node agen (`analyzer_node.py`, `sql_node.py`, `doc_node.py`, `critic_synthesizer_node.py`) dan merakit `src/shared/workflow_seq.py` di LangGraph.
- [x] **Tahap 6**: Mengimplementasikan `src/services/session.py`, layanan REST FastAPI `app.py` (port `8001`), dan `Dockerfile`.
- [x] **Tahap 7**: Menjalankan pengujian unit dan API (`pytest -q` termasuk `tests/test_api.py`) serta menghubungkan layanan ke antarmuka terpadu `../asmi-interface` (`:8080`).
