# Stage 1 Implementation Plan (Stages 2–10 Roadmap & Execution Guide)

**Stage:** Stage 1 Deliverable  
**Status:** Planning Artifact Only — Stage 2+ is NOT authorized.

---

## 1. Proposed Repository Folder Structure

```text
C:\Ai financial invoice agent\
├── README.md
├── .gitignore
├── .env.example
├── AI Invoice Matching Agent  Project Brief.pdf   # Untouched original source
├── invoice_agent_test_data.zip                    # Untouched original source
├── docs/                                          # Architecture, specs, ERD, API, security, ADRs
├── backend/                                       # Stage 2-5 & 8-9 Python FastAPI application
├── frontend/                                      # Stage 6 & 9 React + Vite + TS workbench
├── tests/                                         # Stage 2-10 pytest & evaluation suites
├── data/                                          # Runtime uploads, backups, eval splits, RAG docs (gitignored)
└── scripts/                                       # DB init/seed, backup/restore, Stage 7 eval runners
```

---

## 2. Dependency Groups (For Future Authorized Stages — NOT Installed Now)

### Backend Python (`backend/requirements.txt` in Stage 2)
- **Web & Validation:** `fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `python-multipart`
- **Database & Migrations:** `sqlalchemy`, `pymysql`, `alembic`, `cryptography` *(required by PyMySQL caching_sha2_password on MySQL 8)*
- **Security:** `argon2-cffi`
- **Matching & Fuzzy Candidates:** `rapidfuzz`
- **PDF & LLM (Stage 4):** `pdfplumber`, `google-genai`
- **Testing:** `pytest`, `httpx`
- **RAG (Stage 8 Only — not installed until Stage 8):** Evaluated and selected with user approval after Stage 7 core acceptance.

### Frontend Node (`frontend/package.json` in Stage 6)
- **Core:** `react`, `react-dom`, `react-router-dom`, `@tanstack/react-query`
- **Build & Types:** `vite`, `typescript`
- **PDF Rendering & Testing:** `pdfjs-dist` (or clean iframe/object preview fallback), `vitest`, `@testing-library/react`, `playwright` (optional E2E)

---

## 3. Stage-by-Stage Implementation Order & Module Acceptance Criteria

| Stage | Target Modules | Primary Acceptance Criteria |
|---|---|---|
| **Stage 2 — DB, Decimal & Auth** | MySQL 8 schema/Alembic migrations, SQLAlchemy models, `decimal_utils.py`, `seed.sql` data importer, Argon2id/cookie session/CSRF/RBAC | Schema & imported seed data boot cleanly on MySQL 8; `Decimal` & auth/CSRF/RBAC `pytest` pass |
| **Stage 3 — Matching Engine** | `calculator.py`, `item_identity.py`, `gst_rules.py`, `duplicate_rules.py`, `engine.py` | 100% offline `pytest` pass (0 LLM calls) matching `S01`–`S07` (`S04` preserved), 5-step round-off/anti-double-counting, cumulative qty, Missing PO vs Item Absent, RapidFuzz candidate-only |
| **Stage 4 — PDF & Extraction** | `pdf_validator.py`, `pdf_reader.py` (`pdfplumber` compat check), `llm_adapter.py` (`Gemini` + `Mock`), `grounding.py` | Mock fixture tests, quote/proximity grounding tests, scanned/corrupt/encrypted rejection, prompt-injection tests pass |
| **Stage 5 — API & Lifecycle** | `state_machine.py`, `invoice_service.py`, `audit_service.py`, REST routers | API integration tests pass: SHA-256 race/dedupe, `Extraction Failed` reprocess, preliminary `Needs Review`, versioned corrections, Price Variance override, self-approval block, hash chain |
| **Stage 6 — React Frontend** | React + Vite + TS pages & components (Impeccable `Operate` mode) | Vitest + browser walkthrough pass; zero `localStorage` tokens; split PDF/evidence viewer, candidate picker, override/approve flows, separate KPI cards |
| **Stage 7 — Core Integration & Eval** | Separate ~100-invoice generator (`scripts/`), dev/held-out split evaluation, security & perf checks | All Stage 7 hard gates pass; extraction baseline & 9 metrics reported; **explicit user acceptance required before Stage 8** |
| **Stage 8 — RAG Design & Eval** | Vector DB/embedding comparison, ingestion, chunking, cited retrieval, independent RAG eval | Retrieval/Recall@K/faithfulness eval passes; zero interference with SQL/math/approvals |
| **Stage 9 — RAG Integration** | Read-only RAG endpoint + Reviewer policy lookup UI panel | Reviewer receives cited answers; unsupported charges remain `Needs Review` |
| **Stage 10 — Local Delivery** | Windows runbooks, backup/restore scripts, CodeRabbit & Ponytail reviews, E2E verification | Clean local startup & E2E verification pass from documentation |

---

## 4. Key Risks & External Dependencies

1. **GST Legal Rules:** Specialist verification required before real invoice processing.
2. **AI Provider Terms:** Synthetic data only until Gemini data-use/retention terms are reviewed.
3. **`pdfplumber` Table Parsing:** Wrapped text (`S04`) and Style A/B table extraction verified in Stage 4 compatibility test.
4. **MySQL 8 Privileges:** Separate migrator vs. least-privilege runtime user (`REVOKE UPDATE, DELETE ON audit_events`) verified during Stage 2 setup.
5. **Ralph on Windows:** Git Bash MSYS2 sandbox restriction noted; automated `pytest` verification can run via PowerShell or approved non-sandbox Git Bash.
