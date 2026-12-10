-- =============================================================================
-- Local MySQL 8 Database & Least-Privilege User Initialization Template
-- Step 1: Run as MySQL root/admin after replacing placeholder passwords to match .env.
-- Step 2: Run Alembic migrations as invoice_migrator (creates the 22 tables).
-- Step 3: Run scripts/apply_app_grants.py as MySQL admin (never as invoice_migrator).
-- =============================================================================

CREATE DATABASE IF NOT EXISTS invoice_agent
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

CREATE DATABASE IF NOT EXISTS invoice_agent_test
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

-- 1. Migration user (scoped strictly to invoice_agent and invoice_agent_test; NO WITH GRANT OPTION)
CREATE USER IF NOT EXISTS 'invoice_migrator'@'127.0.0.1' IDENTIFIED BY 'CHANGE_ME_MIGRATOR_PASSWORD';
CREATE USER IF NOT EXISTS 'invoice_migrator'@'localhost' IDENTIFIED BY 'CHANGE_ME_MIGRATOR_PASSWORD';

GRANT ALL PRIVILEGES ON invoice_agent.* TO 'invoice_migrator'@'127.0.0.1';
GRANT ALL PRIVILEGES ON invoice_agent.* TO 'invoice_migrator'@'localhost';
GRANT ALL PRIVILEGES ON invoice_agent_test.* TO 'invoice_migrator'@'127.0.0.1';
GRANT ALL PRIVILEGES ON invoice_agent_test.* TO 'invoice_migrator'@'localhost';

-- 2. Runtime application user (created with zero DB-level privileges; receives explicit table grants via apply_app_grants.py)
CREATE USER IF NOT EXISTS 'invoice_app_user'@'127.0.0.1' IDENTIFIED BY 'CHANGE_ME_APP_PASSWORD';
CREATE USER IF NOT EXISTS 'invoice_app_user'@'localhost' IDENTIFIED BY 'CHANGE_ME_APP_PASSWORD';

FLUSH PRIVILEGES;
