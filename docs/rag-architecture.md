# Stage 8 — Isolated Local RAG Architecture, Evaluation & Security Design

**Project:** AI Invoice Matching Agent (`Deccan Retail Pvt Ltd`, Hyderabad)  
**Stage:** Stages 8–10 Complete (Local Delivery & Handover; see [handover-and-local-setup.md](handover-and-local-setup.md) and [official-policy-onboarding.md](official-policy-onboarding.md))  
**Architecture Decision Record:** [ADR-009-rag-architecture.md](adr/ADR-009-rag-architecture.md)

---

## 1. Core Architectural Boundary
* **"LLM extracts. SQL retrieves transactional records. RAG retrieves knowledge documents. Python decides. Humans approve."**
* Stage 8 RAG operates strictly as a **read-only knowledge-retrieval layer** (`backend/app/rag/` + `/api/v1/rag/*`), completely isolated from transactional MySQL tables (`vendors`, `purchase_orders`, `delivery_notes`, `invoices`), deterministic `Decimal` matching (`backend/app/matching/`), and invoice lifecycle mutations (`backend/app/lifecycle/`).
* Transactional invoice PDFs and MySQL records are **never** indexed into the vector store.

---

## 2. Document Ingestion, Validation & Chunking Workflow
1. **Authentication & RBAC:** Only authenticated `Admin` callers with valid `X-CSRF-Token` may call `POST /api/v1/rag/documents/ingest`.
2. **Validation & Hashing:**
   * Filenames are sanitized against path traversal (`sanitize_filename` + `resolve_rag_storage_path`).
   * Formats limited to `.pdf`, `.md`, and `.txt` (`<= 15 MB`).
   * PDFs pass through Stage 4's `read_pdf_bytes()` (`pdf_validator.py` + spawn-isolated `pdf_reader.py`), rejecting encrypted/scanned/malformed files and unsafe active content (`/JavaScript`, `/OpenAction`, `/Launch`, `/EmbeddedFiles`).
   * Content `SHA-256` is computed prior to storage.
3. **Idempotency & Immutable Versioning:**
   * Identical `(document_id, version)` + identical `SHA-256` -> idempotent `duplicate_noop` (zero duplicate chunks).
   * Identical `(document_id, version)` + differing `SHA-256` -> `409 IMMUTABLE_VERSION_CONFLICT`.
   * New `version` for an existing `document_id` -> stored with `is_current=True`, marking earlier versions `is_current=False` (`version_superseded`) without deleting historical versions.
4. **Structure-Aware & Page-Aware Chunking (`backend/app/rag/chunking.py`):**
   * Preserves section headings and `[page_start..page_end]` spans (`max_chars=900`, `overlap_paragraphs=1`, forward-folding metadata-only preamble banners so headings never detach from clauses).
   * Records `chunk_id`, `section_heading`, `page_start`, `page_end`, `chunk_sha256`, and `classification`.

---

## 3. Embeddings, Vector Storage & Hybrid Retrieval
* **Embedding Provider (`backend/app/rag/embeddings.py`):** Zero-download, zero-C++ `LocalHybridFeatureEmbedder` (`512`-dim L2-normalized `float32` vectors combining TF-IDF weighted unigrams, word bigrams, and 4-char subword hashing via BLAKE2b). Upgrade path to `BAAI/bge-small-en-v1.5` (`fastembed` / ONNX, MIT) is documented in `ADR-009` and intentionally disabled until explicit weight-download authorization.
* **Local Vector Storage (`backend/app/rag/store.py`):** Persistent SQLite 3 database (`data/rag_index/rag_store.sqlite3`, WAL mode, ACID transactions) storing `rag_documents`, `rag_chunks` (`float32` blobs + sparse TF), and `rag_corpus_stats` (synced DF/IDF across restarts).
* **Hybrid Retrieval (`backend/app/rag/retriever.py`):**
  * **RBAC & Version Pre-Filtering:** Filters `allowed_roles`, `is_current` (default `True`), `document_type`, and `supplier_name` in SQL **before scoring**.
  * **Stage 9.5 Tuned Lightweight Tokenization & Scoring:** Removes auxiliary question boilerplate (`STOPWORDS`, preserving negation terms `not`, `no`, `nor`, `never`, `without`), applies query-only domain equivalents (`expand_query_terms` for `waive`, `unapproved`, `roundoff`, `requisition`, `merchandise`), runs `0.45 * cosine + 0.35 * normalized_BM25 (k1=1.2, b=0.5) + 0.20 * RRF (k=30)`, enforces the explicit identifier guard, query IDF-coverage cutoff + low-evidence noise floor (`matched_idf_share < 0.22 and bm25 < 6.0 and dense < 0.22`), relative top-margin pruning (`0.52 * top_score`), near-duplicate suppression (Jaccard `>= 0.90`), and bounded retrieval timeout (`3000 ms`).

---

## 4. Grounded Answer Generation, Citations & Prompt-Injection Defense
* **Strict Separation:** `GroundedExtractiveAnswerGenerator` (`RAG_USE_MOCK_GENERATOR=True` / `USE_MOCK_LLM=True`) runs deterministically offline; `GeminiGroundedAnswerGenerator` is opt-in only, uses **zero tools** and `temperature=0.0`, and wraps passages in `<untrusted_passage>` delimiters.
* **Prompt-Injection Defense (`backend/app/rag/security.py`):** Scans retrieved chunks for directive overrides, forced approvals, secret exfiltration, and SQL/role hijacks; neutralizes matching lines with `[UNTRUSTED_DIRECTIVE_NEUTRALIZED]` and records explicit entries in `security_warnings`.
* **Verification & Abstention (`backend/app/rag/generator.py`):**
  * Verifies every citation's `chunk_id`, `document_id`, `version`, and verbatim `quoted_excerpt` against sanitized retrieved passages, pruning any fabricated citations.
  * Detects cross-document time-window or version conflicts (`conflicts`).
  * Returns `abstained=True` when no authorized passages meet evidentiary thresholds.

---

## 5. Evaluation Corpus & Methodology (Stage 8.7)
* **Synthetic Labeled Corpus (`tests/fixtures/rag_corpus/`):** 8 clearly labelled `[SYNTHETIC EVALUATION POLICY — NOT OFFICIAL DECCAN RETAIL POLICY]` documents covering superseded/current invoice policies (`v1.0` vs `v2.0`), PO/GRN policy, supplier contracts (`Sri Balaji Packaging`, `Konkan Steel` with deliberate conflict fixture), GST compliance reference, restricted Reviewer/Admin SOP, and confidential Admin-only fraud escalation runbook.
* **Evaluation Dataset (`tests/fixtures/rag_eval_dataset.json`):** 17 queries (15 answerable across direct, supplier-filtered, conflicting, outdated-exclusion, short-query, misleading-premise, and paraphrase categories + 2 abstention queries covering out-of-scope and RBAC-restricted access).
* **Baseline vs. Stage 9.5 Controlled Comparison (`k=5`, Offline `local_hybrid_feature_512_v1`):**
  * **Stage 8 Baseline:** `Hit@5`: **1.0000** | `Recall@5`: **0.9667** | `Precision@5`: **0.8022** | `MRR`: **0.9667** | `Citation Correctness`: **0.8837** | `Citation Completeness`: **0.9333** | `Answer Support`: **0.9333** | `Unsupported Claim`: **0.0000** | `Abstention`: **1.0000** | `Conflict`: **1.0000** | `Leaks`: **0** | `Peak Memory`: **628.31 KB**
  * **Stage 9.5 Tuned:** `Hit@5`: **1.0000** | `Recall@5`: **0.9667** | `Precision@5`: **0.8911** (`+0.0889`) | `MRR`: **1.0000** (`+0.0333`) | `Citation Correctness`: **0.9487** (`+0.0650`) | `Citation Completeness`: **0.9333** | `Answer Support`: **0.9333** | `Unsupported Claim`: **0.0000** | `Abstention`: **1.0000** | `Conflict`: **1.0000** | `Leaks`: **0** | `Peak Memory`: **606.69 KB**
  * **Unseen 8-Query Stress Check:** `6/8` on both Baseline and Tuned — out-of-scope travel/holiday queries containing corpus-header words (`Deccan`, `Retail`, `Hyderabad`, `domestic`, `days`) still triggered partial header matches cleanly illustrating the honest ceiling of lexical/subword retrieval versus neural semantic embeddings.

---

## 6. Known Limitations
1. **Lexical/Subword vs Neural Embeddings:** Purely zero-download deterministic subword/TF-IDF embeddings handle shared terms and morphological variants well, but deep semantic synonyms without shared lexical roots benefit from enabling an authorized neural embedder (`BAAI/bge-small-en-v1.5`).
2. **Synthetic Corpus:** Evaluation uses a controlled synthetic corpus cleanly marked as non-official until Deccan Retail supplies authorized corporate contracts and GST circulars.
3. **Multi-Hop Queries:** Single-shot top-margin pruning optimizes precision (`0.8911`) and conciseness, which can omit lower-scoring secondary documents on compound two-clause questions (e.g., `Q13` Admin + `INVALID_GSTIN`).
4. **Live Gemini Synthesis Latency/Accuracy:** Evaluated deterministically offline (`USE_MOCK_LLM=True`); live `gemini-2.5-flash` RAG synthesis remains opt-in behind authorization.

---

## 7. Stage 9 — Operational Workbench UI Integration & Performance

* **Contextual Drawer Integration (`frontend/src/features/workbench/InvoiceWorkbenchPage.tsx`):**
  * Entry trigger: `Policy Assistant` button in `InvoiceHeaderSummary.tsx` beside `Refresh`, toggling a lazy-loaded slide-over drawer (`React.lazy()` + `Suspense`) over `PolicyAssistantWorkbench.tsx`.
  * Contextual read-only UX: Offers an opt-in vendor-scope checkbox (`Filter to <vendorName>`, unchecked by default) populated from the loaded invoice, plus contextual finding/vendor question suggestions (`PRICE_VARIANCE`, GST checks, cumulative GRN / missing PO, or supplier contracts) without touching any invoice approval, override, correction, or reprocess endpoints.
  * Read-Only UI Client (`frontend/src/services/ragApi.ts`): Calls `/api/v1/rag/health`, `/api/v1/rag/documents`, and `/api/v1/rag/query` only; there is no RAG document ingestion UI in the drawer (`POST /api/v1/rag/documents/ingest` remains an Admin-only backend API endpoint).
* **Safety Disclaimers & Synthetic Source Identification:**
  * Persistent banner: `"Policy information only. Final invoice decisions must follow the deterministic matching workflow and authorized human approval process."`
  * Synthetic warning badge on any answer or citation originating from `source_kind === "synthetic_eval"`: `"Synthetic Evaluation Document — Not Official Company Policy."`
  * Outdated / conflict / security notices surfaced distinctly alongside verbatim `quoted_excerpt` citations and page spans (`page_start`–`page_end`), plus an explicit notice that retrieval uses lightweight local keyword & subword matching (`LocalHybridFeatureEmbedder`), not neural semantic search.
* **Bundle Code-Splitting Optimization (`frontend/vite.config.ts`):**
  * Lazy-loading `PolicyAssistantWorkbench` and configuring Rollup `manualChunks` (`vendor-react`, `vendor-query`, `vendor-icons`) reduced the main application chunk from `508.92 kB` (triggering Vite's `> 500 kB` chunk-size warning) down to `324.99 kB` (`94.89 kB` gzip) plus a lazy `14.53 kB` drawer chunk (`4.63 kB` gzip), eliminating all build chunk warnings.
* **Live Full-Stack & Real Chrome E2E Verification (`invoice_agent_test`):**
  * Verified end-to-end across real Vite (`http://localhost:5173`) proxying `/api` to FastAPI (`uvicorn` `127.0.0.1:8000`) and MySQL `invoice_agent_test` with isolated temporary RAG SQLite storage (`Uploader`, `Reviewer`, and `Admin` roles), plus real headless Chromium (`playwright-core ^1.66.0` devDependency driving local `chrome.exe` with zero browser downloads) executing all 16 Workbench + Policy Assistant drawer UI scenarios, `Escape`/close focus restoration, loading/error/retry/abstention states, PDF/tabs integrity, and live `AbortController` network request cancellation.
  * **Request Cancellation Architectural Distinction:** On invoice switch, drawer close, or component unmount, `PolicyAssistantWorkbench` invokes `AbortController.abort()`, immediately canceling the browser `fetch` (`AbortError`, HTTP socket close) and clearing loading/stale state; backend `POST /api/v1/rag/query` runs as a read-only synchronous FastAPI route (`RAG_RETRIEVAL_TIMEOUT_MS = 3000 ms`) that finishes cleanly in milliseconds without interrupting SQLite state or mutating MySQL rows.
  * **Official Policy Corpus Procedure:** Documented in [official-policy-onboarding.md](official-policy-onboarding.md); operational corpus remains synthetic until verified Deccan Retail policies are onboarded by an `Admin`.
