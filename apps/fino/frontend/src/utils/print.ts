/** طباعة فاتورة بنافذة مستقلة RTL. */
import type { Invoice } from "../types";
import { formatDate, formatLabel, formatMoney, formatNumber } from "./format";

export function printInvoice(invoice: Invoice): void {
  const rows = invoice.lines
    .map(
      (line) => `<tr>
        <td>${escapeHtml(line.description)}</td>
        <td>${formatNumber(line.quantity)}</td>
        <td>${formatMoney(line.unit_price)}</td>
        <td>${formatMoney(line.discount)}</td>
        <td>${formatMoney(line.line_total)}</td>
      </tr>`,
    )
    .join("");

  const html = `<!doctype html>
<html lang="ar" dir="rtl">
<head><meta charset="utf-8"><title>${escapeHtml(invoice.number)}</title>
<style>
  body { font-family: "Segoe UI", Tahoma, sans-serif; margin: 24px; color: #1a1a1a; }
  h1 { font-size: 20px; margin: 0 0 4px; }
  table { width: 100%; border-collapse: collapse; margin-top: 16px; }
  th, td { border: 1px solid #ccc; padding: 6px 8px; font-size: 13px; text-align: right; }
  th { background: #f2f2f2; }
  .meta { margin-top: 8px; font-size: 14px; line-height: 1.8; }
  .totals { margin-top: 12px; width: 320px; }
  .totals td { border: none; padding: 2px 0; }
  .totals .grand { font-weight: 700; border-top: 2px solid #1a1a1a; }
</style></head>
<body>
  <h1>فاتورة ${escapeHtml(formatLabel(invoice.type))} — ${escapeHtml(invoice.number)}</h1>
  <div class="meta">
    <div>التاريخ: ${escapeHtml(formatDate(invoice.invoice_date))}</div>
    <div>العميل/المورد: ${escapeHtml(invoice.partner_name ?? "عميل نقدي")}</div>
    <div>الحالة: ${escapeHtml(formatLabel(invoice.status))}</div>
  </div>
  <table>
    <thead><tr><th>البيان</th><th>الكمية</th><th>السعر</th><th>الخصم</th><th>الإجمالي</th></tr></thead>
    <tbody>${rows}</tbody>
  </table>
  <table class="totals">
    <tr><td>الإجمالي الصافي</td><td>${formatMoney(invoice.subtotal)}</td></tr>
    <tr><td>الخصومات</td><td>${formatMoney(invoice.discount_total)}</td></tr>
    <tr><td>المدفوع</td><td>${formatMoney(invoice.paid_total)}</td></tr>
    <tr class="grand"><td>الإجمالي</td><td>${formatMoney(invoice.total)}</td></tr>
  </table>
  <script>window.focus(); window.print();</script>
</body>
</html>`;

  const win = window.open("", "_blank", "width=860,height=700");
  if (!win) return;
  win.document.write(html);
  win.document.close();
}

function escapeHtml(text: string): string {
  return text
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
