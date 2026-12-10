# ADR-005: Cookie-Based Server Sessions with CSRF Protection

- **Status:** Approved (Stage 0/1)
- **Context:** The application enforces strict RBAC (`Uploader`, `Reviewer`, `Admin`) and separation of duties (`uploader_id != reviewer_id`). Storing bearer JWTs in browser `localStorage` exposes credentials to any XSS payload.
- **Decision:** Use **server-managed sessions** stored in MySQL (`user_sessions`), delivered via **HTTP-only `SameSite=Lax` cookies** (`session_id`), paired with **`X-CSRF-Token` validation** on mutating requests and **Argon2id** password hashing. In local development, Vite proxies `/api` to FastAPI so cookies operate on a single origin (`http://localhost:5173`).
- **Alternatives Considered:**
  1. *Stateless JWT in `localStorage`:* Rejected explicitly due to XSS token-theft risk and inability to revoke compromised sessions immediately.
  2. *Cross-origin cookies (`SameSite=None; Secure`):* Requires HTTPS even for local development; Vite `/api` proxy avoids this cleanly on Windows localhost.
- **Consequences:** Enables instant server-side session revocation on logout/disablement and eliminates token exposure to browser JavaScript.
