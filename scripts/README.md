# Scripts

Local operational and initialization scripts:

- `init_mysql_databases.sql` — SQL template creating `invoice_agent`, `invoice_agent_test`, `invoice_migrator` (scoped to those two DBs without `WITH GRANT OPTION`), and `invoice_app_user`.
- `setup_local_mysql.ps1` — Windows PowerShell 5.1 bootstrap script.
  - **Fresh setup (`.\scripts\setup_local_mysql.ps1`):** Prompts safely for the MySQL `root` password (hidden, never saved to `.env`), creates databases/users, writes CSPRNG credentials directly into `.env`, runs `alembic upgrade head` on both databases as `invoice_migrator`, and applies least-privilege table grants via `apply_app_grants.py`.
  - **Interrupted setup recovery (`.\scripts\setup_local_mysql.ps1 -Resume`):** If a previous run wrote `.env` and then failed before completing migrations or grants, `-Resume` preserves the existing `.env` untouched, does **not** rotate existing DB passwords, ensures databases/users exist via `IF NOT EXISTS`, re-runs idempotent `alembic upgrade head`, and enforces `apply_app_grants.py`.
  - **Credential rotation (`-ForceOverwriteEnv`):** Intentionally overwrites `.env` and rotates DB passwords; cannot be combined with `-Resume`.
- `apply_app_grants.py` — Standalone idempotent administrative script (prompts via `getpass` or uses short-lived `MYSQL_ADMIN_USER`/`MYSQL_ADMIN_PWD` env vars, never `.env`) that inspects `information_schema` across all 20 standard tables, `audit_events`, `audit_chain_state`, `alembic_version`, and `invoice_migrator`, revokes any unexpected privileges or `GRANT OPTION`, and enforces exact per-table grants (`SELECT, INSERT` on `audit_events`; `SELECT, UPDATE` on `audit_chain_state`; zero access on `alembic_version`).
