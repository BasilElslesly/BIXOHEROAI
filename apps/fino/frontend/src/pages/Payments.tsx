/** صفحة المدفوعات: قائمة + إنشاء سند قبض/صرف. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { accountsApi, partnersApi, paymentsApi } from "../api/endpoints";
import type { Payment } from "../types";
import { Button, ErrorState, Input, Loading, Modal, Select, Table, useToast } from "../components/ui";
import { formatDate, formatLabel, formatMoney, todayLocalISO } from "../utils/format";
import { useAuth } from "../auth/AuthContext";
import { hasCapability } from "../utils/permissions";

const METHODS = ["cash", "card", "bank", "transfer", "check"] as const;

export default function Payments() {
  const { user } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const canWrite = hasCapability(user?.role, "pos");

  const [typeFilter, setTypeFilter] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const [form, setForm] = useState({
    type: "receipt",
    partnerId: "",
    accountId: "",
    amount: "",
    method: "cash",
    paymentDate: todayLocalISO(),
    reference: "",
  });
  const [formError, setFormError] = useState<string | null>(null);

  const payments = useQuery({
    queryKey: ["payments", typeFilter],
    queryFn: () => paymentsApi.list({ payment_type: typeFilter || undefined }),
  });
  const partners = useQuery({ queryKey: ["payment-partners"], queryFn: () => partnersApi.list({}), enabled: createOpen });
  const accounts = useQuery({ queryKey: ["payment-accounts"], queryFn: () => accountsApi.list({ is_active: true }), enabled: createOpen });

  const createMutation = useMutation({
    mutationFn: () =>
      paymentsApi.create({
        type: form.type as "receipt" | "payment",
        partner_id: form.partnerId ? Number(form.partnerId) : null,
        account_id: Number(form.accountId),
        amount: form.amount,
        method: form.method as (typeof METHODS)[number],
        payment_date: form.paymentDate,
        reference: form.reference.trim() || null,
      }),
    onSuccess: (payment) => {
      toast.success(`تم إنشاء السند ${payment.number}`);
      setCreateOpen(false);
      void queryClient.invalidateQueries({ queryKey: ["payments"] });
    },
    onError: (error: Error) => setFormError(error.message),
  });

  if (payments.isLoading) return <Loading />;
  if (payments.isError) return <ErrorState message={payments.error.message} onRetry={() => void payments.refetch()} />;

  return (
    <div>
      <div className="page-title">
        <h2>💸 المدفوعات</h2>
        {canWrite && <Button onClick={() => { setFormError(null); setCreateOpen(true); }}>+ سند جديد</Button>}
      </div>
      <div className="toolbar">
        <Select
          label="النوع"
          placeholder="الكل"
          value={typeFilter}
          onChange={setTypeFilter}
          options={[
            { value: "receipt", label: "سند قبض" },
            { value: "payment", label: "سند صرف" },
          ]}
        />
      </div>

      <Table<Payment>
        rows={payments.data ?? []}
        rowKey={(payment) => payment.id}
        columns={[
          { key: "number", header: "الرقم", render: (payment) => payment.number },
          { key: "type", header: "النوع", render: (payment) => formatLabel(payment.type) },
          { key: "date", header: "التاريخ", render: (payment) => formatDate(payment.payment_date) },
          { key: "partner", header: "الطرف", render: (payment) => (payment.partner_id ? `#${payment.partner_id}` : "نقدي") },
          { key: "account", header: "الحساب", render: (payment) => `#${payment.account_id}` },
          { key: "method", header: "الوسيلة", render: (payment) => formatLabel(payment.method) },
          { key: "amount", header: "المبلغ", render: (payment) => formatMoney(payment.amount) },
          { key: "reference", header: "المرجع", render: (payment) => payment.reference ?? "—" },
        ]}
        emptyMessage="لا توجد مدفوعات مسجلة"
      />

      <Modal open={createOpen} title="سند جديد (قبض/صرف)" onClose={() => setCreateOpen(false)}>
        <div className="form-grid">
          <Select
            label="النوع"
            value={form.type}
            onChange={(value) => setForm({ ...form, type: value })}
            options={[
              { value: "receipt", label: "سند قبض (تحصيل من عميل)" },
              { value: "payment", label: "سند صرف (سداد لمورد)" },
            ]}
          />
          <Select
            label="الطرف"
            placeholder="نقدي (بدون طرف)"
            value={form.partnerId}
            onChange={(value) => setForm({ ...form, partnerId: value })}
            options={(partners.data ?? []).map((partner) => ({ value: String(partner.id), label: `${partner.name} (${partner.code})` }))}
          />
          <Select
            label="حساب الخزنة/البنك"
            value={form.accountId}
            onChange={(value) => setForm({ ...form, accountId: value })}
            options={(accounts.data ?? []).filter((account) => account.is_postable).map((account) => ({
              value: String(account.id),
              label: `${account.code} — ${account.name}`,
            }))}
          />
          <Input label="المبلغ" type="number" step="0.01" min="0" value={form.amount} onChange={(value) => setForm({ ...form, amount: value })} required />
          <Select
            label="وسيلة الدفع"
            value={form.method}
            onChange={(value) => setForm({ ...form, method: value })}
            options={METHODS.map((method) => ({ value: method, label: formatLabel(method) }))}
          />
          <Input label="التاريخ" type="date" value={form.paymentDate} onChange={(value) => setForm({ ...form, paymentDate: value })} />
        </div>
        <Input label="المرجع (اختياري)" value={form.reference} onChange={(value) => setForm({ ...form, reference: value })} />
        {formError && <p className="inline-error" role="alert">{formError}</p>}
        <div className="form-actions">
          <Button
            onClick={() => createMutation.mutate()}
            loading={createMutation.isPending}
            disabled={!form.accountId || Number(form.amount) <= 0}
          >
            إنشاء السند
          </Button>
          <Button variant="secondary" onClick={() => setCreateOpen(false)}>إلغاء</Button>
        </div>
      </Modal>
    </div>
  );
}
