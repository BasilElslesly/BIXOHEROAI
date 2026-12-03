/** صفحة الفواتير: قائمة مع فلاتر، إنشاء (بأنواعها الأربعة وترحيل فوري اختياري)، ترحيل/إلغاء، عرض السطور. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { invoicesApi, partnersApi, productsApi } from "../api/endpoints";
import type { Invoice, InvoiceType, Partner, Product } from "../types";
import { Button, ErrorState, Input, Loading, Modal, Select, Table, useToast } from "../components/ui";
import { formatDate, formatLabel, formatMoney, formatNumber, todayLocalISO } from "../utils/format";
import { printInvoice } from "../utils/print";
import { useAuth } from "../auth/AuthContext";
import { hasCapability } from "../utils/permissions";

const INVOICE_TYPES: { value: InvoiceType; label: string }[] = [
  { value: "sales", label: "مبيعات" },
  { value: "purchase", label: "مشتريات" },
  { value: "sales_return", label: "مرتجع مبيعات" },
  { value: "purchase_return", label: "مرتجع مشتريات" },
];

interface DraftLine {
  productId: string;
  description: string;
  quantity: string;
  unitPrice: string;
  discount: string;
}

const emptyDraftLine: DraftLine = { productId: "", description: "", quantity: "1", unitPrice: "0", discount: "0" };

export default function Invoices() {
  const { user } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const canWrite = hasCapability(user?.role, "pos");

  const [typeFilter, setTypeFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [detailsFor, setDetailsFor] = useState<Invoice | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [createType, setCreateType] = useState<InvoiceType>("sales");
  const [partnerId, setPartnerId] = useState("");
  const [invoiceDate, setInvoiceDate] = useState(() => todayLocalISO());
  const [dueDate, setDueDate] = useState("");
  const [reference, setReference] = useState("");
  const [postImmediately, setPostImmediately] = useState(false);
  const [lines, setLines] = useState<DraftLine[]>([{ ...emptyDraftLine }]);
  const [createError, setCreateError] = useState<string | null>(null);

  const invoices = useQuery({
    queryKey: ["invoices", typeFilter, statusFilter],
    queryFn: () =>
      invoicesApi.list({
        invoice_type: typeFilter || undefined,
        invoice_status: statusFilter || undefined,
      }),
  });
  const partners = useQuery({ queryKey: ["invoice-partners"], queryFn: () => partnersApi.list({}), enabled: createOpen });
  const products = useQuery({ queryKey: ["invoice-products"], queryFn: () => productsApi.list({ is_active: true }), enabled: createOpen });

  const postMutation = useMutation({
    mutationFn: (id: number) => invoicesApi.post(id),
    onSuccess: (invoice) => {
      toast.success(`تم ترحيل الفاتورة ${invoice.number}`);
      void queryClient.invalidateQueries({ queryKey: ["invoices"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });
  const cancelMutation = useMutation({
    mutationFn: (id: number) => invoicesApi.cancel(id),
    onSuccess: (invoice) => {
      toast.success(`تم إلغاء الفاتورة ${invoice.number} بقيد عكسي`);
      void queryClient.invalidateQueries({ queryKey: ["invoices"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });
  const createMutation = useMutation({
    mutationFn: () =>
      invoicesApi.create({
        type: createType,
        partner_id: partnerId ? Number(partnerId) : null,
        invoice_date: invoiceDate,
        due_date: dueDate || null,
        reference: reference.trim() || null,
        lines: lines.map((line) => ({
          product_id: line.productId ? Number(line.productId) : null,
          description: line.description.trim(),
          quantity: line.quantity,
          unit_price: line.unitPrice,
          discount: line.discount,
        })),
        post_immediately: postImmediately,
      }),
    onSuccess: (invoice) => {
      toast.success(`تم إنشاء الفاتورة ${invoice.number}${postImmediately ? " وترحيلها" : " كمسودة"}`);
      setCreateOpen(false);
      setLines([{ ...emptyDraftLine }]);
      void queryClient.invalidateQueries({ queryKey: ["invoices"] });
    },
    onError: (error: Error) => setCreateError(error.message),
  });

  if (invoices.isLoading) return <Loading />;
  if (invoices.isError) return <ErrorState message={invoices.error.message} onRetry={() => void invoices.refetch()} />;

  const partnersForType = (partners.data ?? []).filter((partner: Partner) =>
    createType.startsWith("sales") ? partner.type !== "supplier" : partner.type !== "customer",
  );

  return (
    <div>
      <div className="page-title">
        <h2>🧾 الفواتير</h2>
        {canWrite && (
          <Button
            onClick={() => {
              setCreateError(null);
              setCreateOpen(true);
            }}
          >
            + فاتورة جديدة
          </Button>
        )}
      </div>
      <div className="toolbar">
        <Select
          label="النوع"
          placeholder="الكل"
          value={typeFilter}
          onChange={setTypeFilter}
          options={INVOICE_TYPES}
        />
        <Select
          label="الحالة"
          placeholder="الكل"
          value={statusFilter}
          onChange={setStatusFilter}
          options={[
            { value: "draft", label: "مسودة" },
            { value: "posted", label: "مُرحَّلة" },
            { value: "cancelled", label: "ملغاة" },
          ]}
        />
      </div>

      <Table<Invoice>
        rows={invoices.data ?? []}
        rowKey={(invoice) => invoice.id}
        columns={[
          { key: "number", header: "الرقم", render: (invoice) => invoice.number },
          { key: "type", header: "النوع", render: (invoice) => formatLabel(invoice.type) },
          { key: "partner", header: "العميل/المورد", render: (invoice) => invoice.partner_name ?? "—" },
          { key: "date", header: "التاريخ", render: (invoice) => formatDate(invoice.invoice_date) },
          { key: "status", header: "الحالة", render: (invoice) => formatLabel(invoice.status) },
          { key: "total", header: "الإجمالي", render: (invoice) => formatMoney(invoice.total) },
          { key: "paid", header: "المدفوع", render: (invoice) => formatMoney(invoice.paid_total) },
          {
            key: "actions",
            header: "إجراءات",
            render: (invoice) => (
              <div style={{ display: "flex", gap: 6 }}>
                <Button variant="secondary" onClick={() => setDetailsFor(invoice)}>السطور</Button>
                {canWrite && invoice.status === "draft" && (
                  <Button onClick={() => postMutation.mutate(invoice.id)} loading={postMutation.isPending && postMutation.variables === invoice.id}>
                    ترحيل
                  </Button>
                )}
                {canWrite && invoice.status === "posted" && (
                  <Button variant="danger" onClick={() => cancelMutation.mutate(invoice.id)} loading={cancelMutation.isPending && cancelMutation.variables === invoice.id}>
                    إلغاء
                  </Button>
                )}
                {invoice.status === "posted" && (
                  <Button variant="ghost" onClick={() => printInvoice(invoice)}>طباعة</Button>
                )}
              </div>
            ),
          },
        ]}
        emptyMessage="لا توجد فواتير مطابقة للفلاتر"
      />

      {/* عرض تفاصيل الفاتورة */}
      <Modal open={detailsFor !== null} wide title={detailsFor ? `فاتورة ${detailsFor.number}` : ""} onClose={() => setDetailsFor(null)}>
        {detailsFor && (
          <>
            <div style={{ lineHeight: 2, marginBottom: 10 }}>
              <div>النوع: <strong>{formatLabel(detailsFor.type)}</strong> — الحالة: <strong>{formatLabel(detailsFor.status)}</strong></div>
              <div>العميل/المورد: <strong>{detailsFor.partner_name ?? "عميل نقدي"}</strong></div>
              <div>التاريخ: {formatDate(detailsFor.invoice_date)}{detailsFor.due_date && <> — الاستحقاق: {formatDate(detailsFor.due_date)}</>}</div>
              {detailsFor.reference && <div>المرجع: {detailsFor.reference}</div>}
            </div>
            <Table
              rows={detailsFor.lines}
              rowKey={(line) => line.id}
              columns={[
                { key: "desc", header: "البيان", render: (line) => line.description },
                { key: "qty", header: "الكمية", render: (line) => formatNumber(line.quantity) },
                { key: "price", header: "السعر", render: (line) => formatMoney(line.unit_price) },
                { key: "disc", header: "الخصم", render: (line) => formatMoney(line.discount) },
                { key: "total", header: "الإجمالي", render: (line) => formatMoney(line.line_total) },
              ]}
            />
            <div style={{ marginTop: 12, lineHeight: 2 }}>
              <div>الإجمالي الصافي: {formatMoney(detailsFor.subtotal)} — الخصومات: {formatMoney(detailsFor.discount_total)}</div>
              <div><strong>الإجمالي: {formatMoney(detailsFor.total)}</strong> — المدفوع: {formatMoney(detailsFor.paid_total)}</div>
            </div>
          </>
        )}
      </Modal>

      {/* إنشاء فاتورة */}
      <Modal open={createOpen} wide title="فاتورة جديدة" onClose={() => setCreateOpen(false)}>
        <div className="form-grid">
          <Select label="نوع الفاتورة" value={createType} onChange={(value) => setCreateType(value as InvoiceType)} options={INVOICE_TYPES} />
          <Select
            label="العميل/المورد"
            placeholder="بدون (عميل نقدي)"
            value={partnerId}
            onChange={setPartnerId}
            options={partnersForType.map((partner) => ({ value: String(partner.id), label: `${partner.name} (${partner.code})` }))}
          />
          <Input label="تاريخ الفاتورة" type="date" value={invoiceDate} onChange={setInvoiceDate} />
          <Input label="تاريخ الاستحقاق (اختياري)" type="date" value={dueDate} onChange={setDueDate} />
          <Input label="المرجع (اختياري)" value={reference} onChange={setReference} />
        </div>

        <div className="field-label" style={{ marginTop: 8 }}>السطور</div>
        {lines.map((line, index) => (
          <div className="tender-row" key={index}>
            <Select
              value={line.productId}
              onChange={(value) => {
                const product = (products.data ?? []).find((item: Product) => String(item.id) === value);
                setLines((current) =>
                  current.map((item, i) =>
                    i === index
                      ? {
                          ...item,
                          productId: value,
                          description: product ? product.name : item.description,
                          unitPrice: product ? product.sale_price : item.unitPrice,
                        }
                      : item,
                  ),
                );
              }}
              options={(products.data ?? []).map((product: Product) => ({ value: String(product.id), label: `${product.sku} — ${product.name}` }))}
              placeholder="اختر صنفًا…"
            />
            <Input placeholder="البيان" value={line.description} onChange={(value) => setLines((current) => current.map((item, i) => (i === index ? { ...item, description: value } : item)))} />
            <Input type="number" step="0.01" min="0" value={line.quantity} onChange={(value) => setLines((current) => current.map((item, i) => (i === index ? { ...item, quantity: value } : item)))} />
            <Input type="number" step="0.01" min="0" value={line.unitPrice} onChange={(value) => setLines((current) => current.map((item, i) => (i === index ? { ...item, unitPrice: value } : item)))} />
            <Input type="number" step="0.01" min="0" value={line.discount} onChange={(value) => setLines((current) => current.map((item, i) => (i === index ? { ...item, discount: value } : item)))} />
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setLines((current) => current.filter((_, i) => i !== index))} disabled={lines.length === 1}>
              حذف
            </button>
          </div>
        ))}
        <Button variant="secondary" onClick={() => setLines((current) => [...current, { ...emptyDraftLine }])}>
          + إضافة سطر
        </Button>

        <label style={{ display: "flex", alignItems: "center", gap: 8, marginTop: 12 }}>
          <input type="checkbox" checked={postImmediately} onChange={(event) => setPostImmediately(event.target.checked)} />
          ترحيل فوري بعد الإنشاء
        </label>
        {createError && <p className="inline-error" role="alert">{createError}</p>}
        <div className="form-actions">
          <Button
            onClick={() => createMutation.mutate()}
            loading={createMutation.isPending}
            disabled={lines.some((line) => !line.description.trim() || Number(line.quantity) <= 0)}
          >
            إنشاء الفاتورة
          </Button>
          <Button variant="secondary" onClick={() => setCreateOpen(false)}>إلغاء</Button>
        </div>
      </Modal>
    </div>
  );
}
