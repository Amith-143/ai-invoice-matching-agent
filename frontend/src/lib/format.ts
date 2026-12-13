/**
 * Decimal-safe financial and quantity formatters.
 * Never converts backend decimal strings through IEEE-754 floating-point numbers.
 */

const DECIMAL_RE = /^([+-])?(\d+)(?:\.(\d+))?$/;

function formatIndianInteger(digits: string): string {
  const stripped = digits.replace(/^0+(?=\d)/, "");
  if (stripped.length <= 3) {
    return stripped;
  }
  const lastThree = stripped.slice(-3);
  const leading = stripped.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  return `${leading},${lastThree}`;
}

export function formatDecimalString(
  value: string | null | undefined,
  minFractionDigits = 2,
): string {
  if (value === null || value === undefined) {
    return "—";
  }
  const trimmed = value.trim();
  if (!trimmed) {
    return "—";
  }
  const match = DECIMAL_RE.exec(trimmed);
  if (!match) {
    return trimmed;
  }
  const sign = match[1] === "-" ? "-" : "";
  const intPart = formatIndianInteger(match[2] ?? "0");
  const rawFrac = match[3] ?? "";
  const fracPart =
    rawFrac.length < minFractionDigits
      ? rawFrac.padEnd(minFractionDigits, "0")
      : rawFrac;
  return `${sign}${intPart}.${fracPart}`;
}

export function formatInr(value: string | null | undefined): string {
  const formatted = formatDecimalString(value, 2);
  if (formatted === "—") {
    return formatted;
  }
  if (formatted.startsWith("-")) {
    return `-₹${formatted.slice(1)}`;
  }
  return `₹${formatted}`;
}
