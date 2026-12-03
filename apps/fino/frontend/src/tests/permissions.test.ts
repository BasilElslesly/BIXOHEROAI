/** اختبار صلاحيات الأدوار في الواجهة. */
import { describe, expect, it } from "vitest";
import { hasCapability } from "../utils/permissions";

describe("hasCapability", () => {
  it("يرفض نقطة البيع عن viewer ويسمحها لcashier فأعلى", () => {
    expect(hasCapability("viewer", "pos")).toBe(false);
    expect(hasCapability("cashier", "pos")).toBe(true);
    expect(hasCapability("accountant", "pos")).toBe(true);
    expect(hasCapability("admin", "pos")).toBe(true);
  });

  it("يرفض العمليات المحاسبية عن cashier ويسمحها للمحاسب", () => {
    expect(hasCapability("cashier", "accounting")).toBe(false);
    expect(hasCapability("accountant", "accounting")).toBe(true);
  });

  it("يحصر الإدارة في admin فقط", () => {
    expect(hasCapability("accountant", "admin")).toBe(false);
    expect(hasCapability("admin", "admin")).toBe(true);
  });

  it("يرفض كل شيء عند غياب الدور", () => {
    expect(hasCapability(null, "write")).toBe(false);
    expect(hasCapability(undefined, "admin")).toBe(false);
  });
});
