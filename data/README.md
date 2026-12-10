# Data Governance & Directory Separation

## Original Supplied Test Materials (DO NOT MODIFY)
Located in workspace root (kept untouched):
- `../AI Invoice Matching Agent  Project Brief.pdf`
- `../invoice_agent_test_data.zip` (contains `S01`–`S07` PDFs, `README.md`, `seed.sql`, `expected_results.csv`, `generate.py`)

Never execute `generate.py` inside the original archive directory or overwrite the original `seed.sql` / `expected_results.csv` / PDFs.

## Future Runtime & Evaluation Directories (Git-Ignored)
When later stages are authorized, runtime and generated artifacts will stay strictly separated from source code:
- `data/uploads/` — Uploaded invoice PDFs (outside web-accessible static directories, retained per 7-year policy).
- `data/eval_generated/` — Stage 7 synthetic ~100-invoice evaluation splits (dev vs. held-out).
- `data/backups/` — Local encrypted/protected MySQL & upload backup snapshots.
- `data/rag_knowledge/` & `data/rag_index/` — Stage 8–9 supplier contracts, policies, GST reference documents, and local vector index.
