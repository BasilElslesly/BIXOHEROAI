/** تنسيق الأرقام والمبالغ والتواريخ بالعربية (ar-EG) وبعملة الجنيه المصري. */

const LOCALE = "ar-EG";

export function toNumber(value: string | number | null | undefined): number {
  if (value === null || value === undefined || value === "") return 0;
  const parsed = typeof value === "number" ? value : Number(value);
  return Number.isFinite(parsed) ? parsed : 0;
}

/** مبلغ بالجنيه المصري: ١٢٣٤٫٥٦ ج.م */
export function formatMoney(value: string | number | null | undefined): string {
  return new Intl.NumberFormat(LOCALE, {
    style: "currency",
    currency: "EGP",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(toNumber(value));
}

/** عدد عربي مع كسور عند الحاجة (كميات، أرصدة). */
export function formatNumber(value: string | number | null | undefined): string {
  return new Intl.NumberFormat(LOCALE, { maximumFractionDigits: 4 }).format(toNumber(value));
}

/** نسبة مئوية عربية. */
export function formatPercent(value: string | number | null | undefined): string {
  return new Intl.NumberFormat(LOCALE, { style: "percent", maximumFractionDigits: 2 }).format(
    toNumber(value) / 100,
  );
}

/** تاريخ عربي: ١٥ يناير ٢٠٢٥ */
export function formatDate(value: string | Date | null | undefined): string {
  if (!value) return "—";
  const date = typeof value === "string" ? new Date(value) : value;
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(LOCALE, { dateStyle: "long" }).format(date);
}

/** تاريخ ووقت عربيان. */
export function formatDateTime(value: string | Date | null | undefined): string {
  if (!value) return "—";
  const date = typeof value === "string" ? new Date(value) : value;
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat(LOCALE, { dateStyle: "long", timeStyle: "short" }).format(date);
}

/** قيمة YYYY-MM لعرض عربي: ٢٠٢٥/٠١ */
export function formatYearMonth(value: string): string {
  const [year, month] = value.split("-");
  if (!year || !month) return value;
  return `${year}/${month}`;
}

/** تاريخ اليوم بالتوقيت المحلي بصيغة YYYY-MM-DD (toISOString يعطي تاريخ UTC وقد يتراجع يومًا). */
export function todayLocalISO(): string {
  const now = new Date();
  const local = new Date(now.getTime() - now.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 10);
}

/** تسميات عربية لقيم التعدادات. */
const LABELS: Record<string, string> = {
  sales: "مبيعات",
  purchase: "مشتريات",
  sales_return: "مرتجع مبيعات",
  purchase_return: "مرتجع مشتريات",
  draft: "مسودة",
  posted: "مُرحَّلة",
  cancelled: "ملغاة",
  open: "مفتوحة",
  closed: "مغلقة",
  receipt: "سند قبض",
  payment: "سند صرف",
  cash: "نقدي",
  bank: "بنك",
  card: "شبكة",
  check: "شيك",
  customer: "عميل",
  supplier: "مورد",
  both: "عميل ومورد",
  asset: "أصول",
  liability: "التزامات",
  equity: "حقوق ملكية",
  revenue: "إيرادات",
  expense: "مصروفات",
  opening: "قيد افتتاحي",
  closing: "قيد إقفال",
  general: "قيد عام",
  adjustment: "قيد تسوية",
  admin: "مدير",
  accountant: "محاسب",
  cashier: "أمين صندوق",
  viewer: "مطالع",
  manual: "يدوي",
  pos: "نقطة بيع",
  invoice: "فاتورة",
  journal: "قيد",
  product: "صنف",
  partner: "حساب تجاري",
  user: "مستخدم",
  period: "فترة",
  account: "حساب",
  category: "تصنيف",
  setting: "إعداد",
  opening_balance: "رصيد افتتاحي",
  sale: "بيع",
  adjustment_in: "إضافة مخزون",
  adjustment_out: "خصم مخزون",
  move_transfer: "تحويل",
};

/** تسمية عربية لقيمة تعداد معروفة، مع الرجوع للنص الأصلي عند عدم العرف. */
export function formatLabel(value: string | null | undefined): string {
  if (!value) return "—";
  return LABELS[value] ?? value;
}
