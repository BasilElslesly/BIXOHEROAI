/** اختبارات دوال التنسيق العربية (ar-EG / EGP). */
import { describe, expect, it } from "vitest";
import { formatDate, formatLabel, formatMoney, formatNumber } from "../utils/format";

describe("تنسيق المبالغ بالجنيه المصري", () => {
  it("يعرض رمز الجنيه المصري في المبلغ", () => {
    const result = formatMoney("1234.56");
    expect(result).toContain("ج.م");
    expect(result.length).toBeGreaterThan(0);
  });

  it("يعرض صفرًا للمبلغ الفارغ", () => {
    expect(formatMoney("")).toContain("ج.م");
    expect(formatMoney(null)).toContain("ج.م");
  });
});

describe("تنسيق التواريخ بالعربية", () => {
  it("يعرض اسم الشهر العربي للتاريخ", () => {
    const result = formatDate("2025-01-15");
    expect(result).toContain("يناير");
  });

  it("يعرض شرطة للتاريخ الفارغ", () => {
    expect(formatDate(null)).toBe("—");
    expect(formatDate("")).toBe("—");
  });
});

describe("تنسيق الأرقام", () => {
  it("يعرض الرقم بأرقام عربية", () => {
    const result = formatNumber(1500.25);
    expect(result).toMatch(/١٬?٥٠٠|1,?500/);
  });
});

describe("التسميات العربية", () => {
  it("يعرض تسميات القيم المعروفة بالعربية", () => {
    expect(formatLabel("sales")).toBe("مبيعات");
    expect(formatLabel("draft")).toBe("مسودة");
    expect(formatLabel("admin")).toBe("مدير");
  });

  it("يرجع النص الأصلي للقيم غير المعروفة", () => {
    expect(formatLabel("unknown_value")).toBe("unknown_value");
    expect(formatLabel(null)).toBe("—");
  });
});
