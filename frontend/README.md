# Frontend Placeholder (Stage 6 & 9)

This directory will house the React + Vite + TypeScript operational workbench:
- Cookie-authenticated login/logout (HTTP-only session cookies + CSRF header; zero `localStorage` tokens).
- Role-aware views for `Uploader`, `Reviewer`, and `Admin`.
- Operational dashboard separating *potential overpayment identified* from *verified savings*.
- Side-by-side PDF viewer and extracted field/evidence panel with grounding badges and RapidFuzz candidate inspection.
- Reviewer field correction, Price Variance override (with evidence + mandatory reason), whole-invoice approval/rejection, and audit history drawer.
- (Stage 9 only) Read-only Policy & Contract RAG Assistant panel with source citations.

No frontend packages or React files are installed in Stage 1. See `../docs/technical-specification.md` and `../docs/stage-1-implementation-plan.md`.
