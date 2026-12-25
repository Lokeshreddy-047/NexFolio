import { describe, it, expect } from "vitest";
import {
  escapeHtml,
  sanitizeExcelCell,
  getAdvanceTaxDates,
} from "../lib/excel-export";

describe("lib/excel-export", () => {
  it("escapes HTML special characters", () => {
    expect(escapeHtml(`<script>alert("xss")</script> & 'test'`)).toBe(
      "&lt;script&gt;alert(&quot;xss&quot;)&lt;/script&gt; &amp; &#39;test&#39;"
    );
  });

  it("neutralizes spreadsheet formula injection while preserving negative numbers", () => {
    expect(sanitizeExcelCell("=CMD|'/C calc'!A0")).toBe(
      "&#39;=CMD|&#39;/C calc&#39;!A0"
    );
    expect(sanitizeExcelCell("+SUM(A1:A2)")).toBe("&#39;+SUM(A1:A2)");
    expect(sanitizeExcelCell("-2+3")).toBe("&#39;-2+3");
    expect(sanitizeExcelCell("@SUM(1,2)")).toBe("&#39;@SUM(1,2)");
    expect(sanitizeExcelCell("-1250.75")).toBe("-1250.75");
  });

  it("computes advance tax due dates dynamically from selectedTaxYear", () => {
    expect(getAdvanceTaxDates("Tax Year 2026-27")).toEqual([
      "15-Jun-2026",
      "15-Sep-2026",
      "15-Dec-2026",
      "15-Mar-2027",
    ]);
    expect(getAdvanceTaxDates("FY 2025-26")).toEqual([
      "15-Jun-2025",
      "15-Sep-2025",
      "15-Dec-2025",
      "15-Mar-2026",
    ]);
  });
});
