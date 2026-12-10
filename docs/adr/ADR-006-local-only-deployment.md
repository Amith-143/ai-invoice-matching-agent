# ADR-006: Local-Only Windows Deployment Without Docker or Remote Hosting

- **Status:** Approved (Stage 0/1)
- **Context:** Project constraints prohibit cloud hosting, public deployment, and GitHub pushes. Verification confirmed Docker is unavailable on the target Windows workstation, while Python 3.13.6, Node.js 22.18.0, MySQL 8.0.44 (`MySQL80`), and Git 2.51.2 are installed locally.
- **Decision:** Design for **local-only Windows execution** using the local `MySQL80` service, a Python 3.13 virtual environment running `uvicorn`, and a local Node/Vite frontend process, tracked solely in a **local Git repository with no remotes**.
- **Alternatives Considered:**
  1. *Docker Compose:* Unavailable on this machine without installing Docker Desktop.
  2. *Cloud DB / hosted preview:* Explicitly prohibited by project privacy and deployment rules.
- **Consequences:** Zero container overhead and straightforward Windows debugging, while requiring explicit local startup/backup scripts and `.env` setup documentation in Stage 2/10.
