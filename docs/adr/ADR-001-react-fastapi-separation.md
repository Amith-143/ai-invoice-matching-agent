# ADR-001: React + Vite + TypeScript Frontend Separated from FastAPI Backend

- **Status:** Approved (Stage 0/1)
- **Context:** The original project brief proposed Streamlit for a simple single-user prototype, while the expanded project requires cookie-based RBAC (`Uploader`, `Reviewer`, `Admin`), side-by-side PDF and field-evidence verification, inline field correction, RapidFuzz candidate inspection, and whole-invoice governance.
- **Decision:** Build a separate **React + Vite + TypeScript** SPA communicating over REST JSON with a **FastAPI** backend (proxied through `/api` in local dev).
- **Alternatives Considered:**
  1. *Streamlit:* Fast initial scripting, but full-script reruns make persistent split PDF viewing, HTTP-only cookie/CSRF handling, and fine-grained RBAC UI awkward.
  2. *Server-rendered Jinja2 templates:* Fewer build tools, but weaker interactivity for complex line-level comparison tables and evidence drawers.
- **Consequences:** Adds a Node/Vite build step alongside Python, but delivers a clean, accessible operational workbench (`Operate` mode), strict API contract separation, and native HTTP-only cookie + CSRF security.
