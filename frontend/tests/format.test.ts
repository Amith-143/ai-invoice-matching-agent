import { describe, expect, it } from "vitest";
import { formatDecimalString, formatInr } from "@/lib/format";

describe("decimal-safe financial formatters", () => {
  it("formats Indian rupee amounts without floating-point rounding", () => {
    expect(formatInr("162250.00")).toBe("₹1,62,250.00");
    expect(formatInr("12345678.90")).toBe("₹1,23,45,678.90");
    expect(formatInr("0.00")).toBe("₹0.00");
    expect(formatInr("-0.50")).toBe("-₹0.50");
    // Exact preservation beyond IEEE-754 float precision
    expect(formatInr("99999999999999.99")).toBe("₹9,99,99,99,99,99,999.99");
    expect(formatInr("100.123456")).toBe("₹100.123456");
  });

  it("formats quantities and unit prices with min fraction digits", () => {
    expect(formatDecimalString("42.5", 4)).toBe("42.5000");
    expect(formatDecimalString("1000.0000", 4)).toBe("1,000.0000");
    expect(formatDecimalString(null)).toBe("—");
    expect(formatDecimalString("")).toBe("—");
  });
});
