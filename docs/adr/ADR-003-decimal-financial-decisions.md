# ADR-003: Python Decimal and MySQL DECIMAL for All Financial Decisions

- **Status:** Approved (Stage 0/1)
- **Context:** Binary IEEE-754 floating-point numbers (`float` in Python/JS, `DOUBLE` in SQL) cannot represent decimal fractions like `0.10` or `0.05` exactly, causing rounding drift in GST calculations, tolerance comparisons (`₹0.05`, `₹1.00`), and duplicate total comparisons.
- **Decision:** Use `decimal.Decimal` (quantized to 2 decimal places via `ROUND_HALF_UP`) in Python, `DECIMAL(14,2)` / `DECIMAL(14,4)` / `DECIMAL(5,2)` in MySQL 8, and decimal string serialization in FastAPI JSON responses, following the strict 5-step calculation sequence with no double-counting of round-off.
- **Alternatives Considered:**
  1. *Integer paise everywhere:* Exact, but awkward for 4-decimal unit prices and fractional quantities.
  2. *Python `float` with `round()`:* Prone to silent `0.01` rounding discrepancies on boundary cases.
- **Consequences:** Requires explicit `Decimal(...)` parsing at boundaries and string formatting in API DTOs, eliminating binary rounding bugs across backend, database, and UI.
