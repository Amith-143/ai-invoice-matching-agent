# Frontend Application — Deccan Retail Invoice Matching Agent (Stages 6B.1–6B.5 & Stage 9)

Local React + Vite + TypeScript operational frontend communicating over same-origin `/api/v1` proxy (`http://localhost:5173` -> `http://127.0.0.1:8000`) with HTTP-only session cookies and memory-only `X-CSRF-Token` headers.

## Implemented Modules

- **Design System & Primitives (Stage 6B.1):** `src/components/ui/`, Decimal-safe INR formatters in `src/lib/format.ts`, status/severity badges for all 9 lifecycle states and 3 severities.
- **Authentication, API Client & Shell (Stage 6B.2):** `src/services/apiClient.ts` (`fetch` + `XMLHttpRequest` upload progress with bounded single `CSRF_INVALID` retry and `401` handling), `src/features/auth/AuthContext.tsx`, `LoginPage.tsx`, `ProtectedRoute.tsx`, and `AppShell.tsx`. Zero `localStorage`/`sessionStorage` or `document.cookie` token usage.
- **Dashboard, Invoice Queue & Upload (Stage 6B.3):**
  - `src/features/dashboard/`: Overall + per-status invoice counts using `GET /api/v1/invoices` (`page=1&page_size=5` + `page=1&page_size=1` per status), TanStack Query caching (`staleTime: 30s`), and Uploader shortcut.
  - `src/features/invoices/`: `InvoiceQueuePage.tsx`, `InvoiceFilterBar.tsx`, and `InvoiceTable.tsx` with URL-persisted `status`, `invoice_number`, `date_from`, `date_to`, `vendor_id`, `page`, and `page_size` (`<= 100`) controls.
  - `src/features/upload/`: `UploadDropzone.tsx` and `UploadInvoicePage.tsx` (Uploader role only) with `.pdf` + 15 MB client validation, real XHR transfer percentage, indeterminate server processing state, and `201 Created` vs `200 OK` duplicate handling.
- **Invoice Review Workbench (Stage 6B.4):**
  - `src/features/workbench/InvoiceWorkbenchPage.tsx`: Side-by-side PDF document viewer (`/api/v1/invoices/{id}/pdf`) with page/zoom controls and lazy-loaded matching run history.
  - `InvoiceHeaderSummary.tsx`, `EvidenceGroundingPanel.tsx`, `MatchingResultsPanel.tsx`, `CorrectionsPanel.tsx`, and `WorkbenchActionModals.tsx` for evidence inspection, PO candidate confirmation, field corrections, reprocessing, eligible `PRICE_VARIANCE` blocker overrides, and whole-invoice approval/rejection.
- **Admin Audit Interface & Accessibility/E2E Smoke Testing (Stage 6B.5):**
  - `src/services/auditApi.ts`, `src/features/audit/AdminAuditPage.tsx`, `AuditFilterBar.tsx`, and `AuditEventModal.tsx`.
  - Admin-only read-only interface consuming `GET /api/v1/audit` (`invoice_id`, `action`, `page`, `page_size <= 200`), page-scoped hash-chain continuity indicator (`prev_hash` / `event_hash` adjacency), SHA-256 chain & before/after JSON snapshot inspection modal, and zero approval/override/correction controls.
- **Policy Assistant Workbench Drawer (Stage 9):**
  - `src/types/rag.ts`, `src/services/ragApi.ts`, and `src/features/rag/PolicyAssistantWorkbench.tsx` integrated via a contextual `Policy Assistant` button in `InvoiceHeaderSummary.tsx` inside `InvoiceWorkbenchPage.tsx` (`React.lazy()` + `Suspense` drawer).
  - Offers an opt-in vendor-scope toggle (`Filter to <vendorName>`, unchecked by default) and contextual policy prompt suggestions, enforces the persistent read-only disclaimer (`POLICY_DISCLAIMER_TEXT`), highlights synthetic policy sources (`SYNTHETIC_SOURCE_LABEL`), surfaces conflict/outdated/prompt-injection warnings and verbatim citations (`page_start`–`page_end`), supports `AbortController` cancellation, and exposes read-only `/rag/health`, `/rag/documents`, and `/rag/query` calls (no knowledge-document upload UI; backend ingestion remains an Admin API).
  - Note: Retrieval runs offline via lightweight `LocalHybridFeatureEmbedder` (keyword + subword matching, not neural semantic search) with `RAG_USE_MOCK_GENERATOR=True` unless live Gemini generation is explicitly enabled.

## Role & Permission Behavior

- Frontend `permissions.ts` and `RoleRoute` reflect signed-in session roles strictly for UX; FastAPI dependencies and MySQL row locks remain authoritative:
  - **Uploader:** Dashboard, own invoices in Queue/Workbench, Upload PDF, and Reprocess own `Extraction Failed` invoices.
  - **Reviewer:** Dashboard, all invoices in Queue/Workbench, Corrections/Overrides/Reprocess/Approve/Reject **only** on invoices uploaded by other users (`uploaded_by !== user.id`) and non-terminal statuses.
  - **Admin:** Dashboard, all invoices (read-only oversight), and Global Audit Log (`Admin`-only read-only view). Admin does not inherit Reviewer permissions.

## Accessibility & Browser Automation Setup

- Accessible WAI-ARIA `tablist`/`tab`/`tabpanel` with `ArrowLeft`/`ArrowRight`/`Home`/`End` keyboard navigation (`InvoiceWorkbenchPage.tsx`), `<nav aria-label="Primary navigation">` + skip link (`AppShell.tsx`), focus-trapped modals with `Escape` handling and focus restoration (`Modal.tsx`), keyboard-scrollable table regions (`Table.tsx`), `--color-bg` surface token (`index.css`), and `prefers-reduced-motion: reduce`.
- Automated accessibility verification runs via `axe-core` in Vitest JSDOM (`color-contrast` disabled under JSDOM lacking a layout canvas; `<iframe src>` PDF element scanned with `iframes: false`).
- **Browser automation status:** `playwright-core ^1.66.0` is configured in `devDependencies` (zero production dependency; drives existing local Chrome `C:\Program Files\Google\Chrome\Application\chrome.exe` without downloading browser binaries) and verifies all Stage 9/9.5 Policy Assistant + Workbench scenarios (`1–16`), role isolation (`Uploader`, `Reviewer`, `Admin`), Escape/close focus restoration, error/retry, and `AbortController` cancellation live against real Vite + FastAPI + MySQL `invoice_agent_test`. Multi-role mocked DOM smoke flows (`Flows A–F`) also run under Vitest + JSDOM (`tests/smoke.test.tsx`).
- **Bundle splitting:** `vite.config.ts` splits `vendor-react`, `vendor-query`, and `vendor-icons` alongside the lazy-loaded `PolicyAssistantWorkbench` drawer chunk (`324.99 kB` main bundle + `14.53 kB` lazy drawer chunk, zero `> 500 kB` build warnings).

## Known Limitations

- `GET /api/v1/audit` does not expose server-side date-range, actor ID, or outcome filters, nor a full-table cryptographic chain-verification endpoint.
- `GET /api/v1/invoices` does not provide vendor-name search, PO reference search, custom sorting, or aggregate INR financial summary endpoints.
- `InvoiceDetailDto` does not include due date or PDF bounding-box highlight coordinates.

## Verification Commands & Results

```powershell
cd frontend
npm run typecheck
npm run test
npm run build
```

All 13 Vitest suites (`53` tests across auth, routing, UI primitives, dashboard, queue, upload, workbench, Policy Assistant RAG drawer + cancellation, admin audit, and E2E smoke flows), `tsc --noEmit`, and `vite build` run cleanly locally with zero bundle-size warnings.
