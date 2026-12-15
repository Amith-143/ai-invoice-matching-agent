# ADR-009: Local Isolated Hybrid RAG Architecture (Stage 8)

- **Status:** Accepted for Stage 8 Implementation & Evaluation (Stage 9 Frontend Integration Deferred)
- **Date:** 2026-12-14
- **Context:** Reviewers and finance operations staff need cited answers from unstructured supplier agreements, purchasing policies, invoice-processing SOPs, and GST compliance guides—without ever crossing into transactional MySQL PO/GRN/invoice tables, modifying deterministic `Decimal` calculations, or introducing fragile cloud/C++ dependencies on local Windows (`Python 3.13.6`). Additionally, project rules prohibit downloading neural model weights or external API transmission before source, licence, size, and resource requirements are reviewed and authorized.

---

## 1. Key Architectural Decisions

### A. Document Processing & Validation
- **Decision:** Reuse Stage 4 `pdf_validator.py` and spawn-isolated `pdf_reader.py` (`pdfplumber`) for PDFs, paired with a strict UTF-8 parser supporting explicit `[[PAGE N]]` markers for structured Markdown/text policies. Normalize all text using Unicode `NFKC` + control-character stripping, reject active PDF actions (`/JavaScript`, `/OpenAction`, `/Launch`, `/EmbeddedFiles`), and record `SHA-256`, `version`, `document_type`, `classification`, `source_kind`, and `page_count`.
- **Rejected:** Unbounded in-process PDF reading or indexing transactional SQL rows/uploaded supplier invoices into RAG.

### B. Chunking Strategy
- **Decision:** **Structure-Aware + Page-Aware Hierarchical Chunking** (`max_chars=900`, `min_chunk_chars=140`, 1-paragraph contextual overlap capped at `180` chars only when splitting oversized sections). Splits strictly at heading (`#` / numbered clauses like `1.2`, `Section 3`) and logical page boundaries while carrying `section_heading` and `[page_start, page_end]` on every chunk.
- **Rejected:**
  1. *Fixed character windows (e.g., 500 chars blindly):* Splits exceptions (`unless authorized on PO`) away from rules.
  2. *Whole-document / whole-page chunks:* Dilutes specificity on multi-clause SOPs and bloats LLM context.

### C. Embedding Model Selection & Licensing
- **Decision (Implemented Baseline):** Pluggable `EmbeddingProviderProtocol` with a zero-download, zero-C++ local **`LocalHybridFeatureEmbedder`** (`512`-dimensional L2-normalized `float32` random-sign feature projection of unigrams, word bigrams, and character `4`-gram subword tokens weighted by sublinear TF-IDF), fused with **Okapi BM25** lexical retrieval.
  - **Licence:** Project-native Python stdlib (`0` third-party weights).
  - **Resource footprint:** `~0 MB` model download, `< 2 MB` RAM, `< 1 ms` per chunk/query on Windows CPU, 100% deterministic.
- **Evaluated Neural Upgrade Options (Documented for Optional User-Authorized Approval):**
  1. `BAAI/bge-small-en-v1.5` via `fastembed` (`ONNX Runtime`) — **Licence:** MIT (`fastembed` Apache-2.0); **Dim:** `384`; **Weight Size:** `~67 MB` quantized ONNX (`~133 MB` FP32); **RAM:** `~300–450 MB` CPU; **Latency:** `~10–25 ms/query`; **Windows Compatibility:** High (pure wheel, no PyTorch GPU required). *Not installed/downloaded yet pending explicit weight-download authorization.*
  2. `sentence-transformers/all-MiniLM-L6-v2` (`torch`) — **Licence:** Apache-2.0; **Weight Size:** `~91 MB` + `PyTorch ~1.8–2.5 GB`; rejected due to heavy PyTorch footprint on local Windows CPU.
  3. `gemini-embedding-001` (External API) — Rejected as default because sending internal supplier agreements/policies externally violates local-first isolation without explicit authorization.

### D. Local Vector Storage & Persistence
- **Decision:** **Local SQLite 3 (`data/rag_index/rag_store.sqlite3`, WAL mode)** storing document versions, chunk metadata, serialized `float32[512]` blobs, sparse token frequency JSON, and corpus IDF state. Completely isolated from transactional MySQL 8 (`invoice_agent`).
- **Compared Alternatives:**
  1. *ChromaDB:* Heavy dependency tree (`onnxruntime`, `pydantic v1/v2` shims, HNSW native extensions, optional telemetry) and overkill for local financial policy corpora (`< 10k` chunks).
  2. *FAISS (`faiss-cpu`):* Fast ANN (`< 1 ms`), but lacks native ACID metadata filtering (`pre-filter` requires separate store synchronization) and adds native binary wheel overhead on Python 3.13 Windows.
  3. *MySQL 8 tables:* Modifying MySQL schema requires migration approval and couples read-only knowledge docs with transactional accounting tables.
- **Upgrade Path:** Exact cosine scan over SQLite `float32` blobs runs `< 5 ms` up to ~10,000 chunks; if the corpus grows above 50,000 chunks, swap `LocalSqliteVectorStore` with FAISS `IndexIDMap2(IndexFlatIP)` + SQLite metadata without changing retriever or generator interfaces.

### E. Retrieval & Reranking
- **Decision:** **RBAC-Filtered Hybrid Retrieval (Dense Vector Cosine + Okapi BM25 via Reciprocal Rank Fusion)** + minimum relevance threshold (`RAG_MIN_HYBRID_SCORE`) + near-duplicate suppression.
  - Evaluates **RBAC (`allowed_roles`)**, `document_type`, `supplier_name`, and `include_outdated=False` in SQL **before scoring**, guaranteeing restricted admin documents never enter candidate lists for Uploaders/Reviewers and superseded (`v1`) policies do not pose as current policy.
  - Enforces bounded retrieval timeout and abstains cleanly when no chunks exceed `min_score`.
  - Heavy cross-encoder reranking is omitted in Stage 8 to avoid downloading neural weights and adding 200+ ms CPU latency when RRF already preserves exact financial codes (`HSN`, `GSTIN`, `₹0.05`, `PRICE_VARIANCE`) alongside semantic phrasing.

### F. Grounded Answer Generation & Security Isolation
- **Decision:** Separate `Retriever` from `AnswerGeneratorProtocol` (`GroundedExtractiveAnswerGenerator` when `RAG_USE_MOCK_GENERATOR=True` / `USE_MOCK_LLM=True`; optional `GeminiGroundedAnswerGenerator` with **zero tools**, temperature `0.0`, XML `<untrusted_passage>` delimiters, and deterministic **post-generation citation & quote verifier**).
- **Security Controls:** Zero access to MySQL PO/GRN/invoice tables, approval/override/status endpoints, or financial `Decimal` logic; prompt-injection scanner flags/quarantines suspicious imperative directives inside retrieved passages; structured logs omit document body text and secrets.

---

## 2. Consequences
- **Positive:** Immediate 100% offline reproducibility on Windows Python 3.13.6, zero external downloads/data leakage, ACID persistence across app restarts, and native RBAC + document-version pre-filtering.
- **Limitation (Trade-off):** Until a neural embedding model (`BAAI/bge-small-en-v1.5`) is authorized and installed, deep synonym/paraphrase matching where queries share zero lexical or subword roots with policy text is weaker than transformer embeddings (measured empirically in Stage 8.7).
