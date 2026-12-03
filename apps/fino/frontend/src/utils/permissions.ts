/** صلاحيات الواجهة: إخفاء ما لا يملكه الدور (الخادم هو مصدر الحقيقة النهائية). */
import type { Role } from "../types";

const ROLE_RANK: Record<Role, number> = {
  viewer: 10,
  cashier: 20,
  accountant: 30,
  admin: 40,
};

export type Capability =
  | "pos" // نقطة البيع وإنشاء الفواتير والمدفوعات ( cashier فأعلى)
  | "write" // إضافة/تعديل منتجات وشركاء (cashier فأعلى)
  | "accounting" // قيود يدوية، حسابات، فترات جديدة (accountant فأعلى)
  | "users_read" // عرض المستخدمين (accountant فأعلى)
  | "admin"; // إغلاق/إعادة فتح الفترات، إنشاء مستخدمين (admin فقط)

export function hasCapability(role: Role | null | undefined, capability: Capability): boolean {
  if (!role) return false;
  switch (capability) {
    case "pos":
    case "write":
      return ROLE_RANK[role] >= ROLE_RANK.cashier;
    case "accounting":
    case "users_read":
      return ROLE_RANK[role] >= ROLE_RANK.accountant;
    case "admin":
      return ROLE_RANK[role] >= ROLE_RANK.admin;
    default:
      return false;
  }
}
