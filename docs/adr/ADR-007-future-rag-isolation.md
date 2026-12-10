# ADR-007: Post-Core Isolated RAG Architecture (Stages 8–9 Only)

- **Status:** Approved (Stage 0/1)
- **Context:** Reviewers occasionally encounter edge cases (e.g., packaging or freight charges) governed by unstructured supplier contracts, purchasing policies, invoice-processing policies, or GST guides. However, mixing vector retrieval into core matching early creates complexity and risks contaminating deterministic accounting logic.
- **Decision:** Defer RAG design and implementation strictly to **Stages 8–9** after the core invoice-matching system passes Stage 7 evaluation and project-owner acceptance. Keep RAG strictly read-only and isolated: it answers reviewer policy questions with citations, never queries PO/GRN data instead of SQL, never modifies `Decimal` math, and cannot clear Blockers or approve invoices.
- **Alternatives Considered:**
  1. *Build RAG alongside core matching (Stages 2–5):* Adds premature vector DB dependencies and blurs deterministic vs. generative boundaries.
  2. *Omit RAG permanently:* Leaves reviewers without cited policy/contract lookup inside the workbench.
- **Consequences:** Core matching (Stages 1–7) stays clean, fast, and independently evaluable, while Stage 8 evaluates RAG retrieval relevance, Recall@K, Precision@K, and answer faithfulness independently.
