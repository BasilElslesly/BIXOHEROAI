/** صفحة القيود: قائمة، تفاصيل السطور، قيد يدوي متوازن، قيد عكسي. */
import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { accountsApi, journalsApi } from "../api/endpoints";
import type { Journal } from "../types";
import { Button, ErrorState, Input, Loading, Modal, Select, Table, useToast } from "../components/ui";
import { formatDate, formatLabel, formatMoney, todayLocalISO } from "../utils/format";
import { useAuth } from "../auth/AuthContext";
import { hasCapability } from "../utils/permissions";

const JOURNAL_TYPES = ["general", "adjustment", "opening", "closing"] as const;

interface DraftLine {
  accountId: string;
  debit: string;
  credit: string;
  description: string;
}

const emptyLine: DraftLine = { accountId: "", debit: "0", credit: "0", description: "" };

export default function Journals() {
  const { user } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const canWrite = hasCapability(user?.role, "accounting");

  const [typeFilter, setTypeFilter] = useState("");
  const [detailsFor, setDetailsFor] = useState<Journal | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [entryDate, setEntryDate] = useState(() => todayLocalISO());
  const [type, setType] = useState<string>("general");
  const [description, setDescription] = useState("");
  const [lines, setLines] = useState<DraftLine[]>([{ ...emptyLine }, { ...emptyLine }]);
  const [createError, setCreateError] = useState<string | null>(null);

  const journals = useQuery({
    queryKey: ["journals", typeFilter],
    queryFn: () => journalsApi.list({ journal_type: typeFilter || undefined }),
  });
  const accounts = useQuery({ queryKey: ["journal-accounts"], queryFn: () => accountsApi.list({ is_active: true }), enabled: createOpen });
  const details = useQuery({
    queryKey: ["journal", detailsFor?.id],
    queryFn: () => journalsApi.get(detailsFor!.id),
    enabled: detailsFor !== null,
  });

  const debitTotal = useMemo(
    () => lines.reduce((sum, line) => sum + (Number(line.debit) || 0), 0),
    [lines],
  );
  const creditTotal = useMemo(
    () => lines.reduce((sum, line) => sum + (Number(line.credit) || 0), 0),
    [lines],
  );
  const balanced = debitTotal > 0 && Math.abs(debitTotal - creditTotal) < 0.005;

  const createMutation = useMutation({
    mutationFn: () =>
      journalsApi.create({
        entry_date: entryDate,
        type: type as Journal["type"],
        description: description.trim() || null,
        lines: lines.map((line) => ({
          account_id: Number(line.accountId),
          debit: line.debit,
          credit: line.credit,
          description: line.description.trim() || null,
        })),
      }),
    onSuccess: (journal) => {
      toast.success(`تم إنشاء القيد ${journal.number}`);
      setCreateOpen(false);
      setLines([{ ...emptyLine }, { ...emptyLine }]);
      setDescription("");
      void queryClient.invalidateQueries({ queryKey: ["journals"] });
    },
    onError: (error: Error) => setCreateError(error.message),
  });

  const reverseMutation = useMutation({
    mutationFn: (id: number) => journalsApi.reverse(id),
    onSuccess: (reversal) => {
      toast.success(`تم إنشاء القيد العكسي ${reversal.number}`);
      void queryClient.invalidateQueries({ queryKey: ["journals"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  if (journals.isLoading) return <Loading />;
  if (journals.isError) return <ErrorState message={journals.error.message} onRetry={() => void journals.refetch()} />;

  return (
    <div>
      <div className="page-title">
        <h2>📒 القيود اليومية</h2>
        {canWrite && <Button onClick={() => { setCreateError(null); setCreateOpen(true); }}>+ قيد يدوي</Button>}
      </div>
      <div className="toolbar">
        <Select
          label="النوع"
          placeholder="الكل"
          value={typeFilter}
          onChange={setTypeFilter}
          options={[
            { value: "sales", label: "مبيعات" },
            { value: "purchase", label: "مشتريات" },
            { value: "cash", label: "نقدي" },
            { value: "general", label: "عام" },
            { value: "adjustment", label: "تسوية" },
            { value: "opening", label: "افتتاحي" },
          ]}
        />
      </div>

      <Table<Journal>
        rows={journals.data ?? []}
        rowKey={(journal) => journal.id}
        columns={[
          { key: "number", header: "الرقم", render: (journal) => journal.number },
          { key: "date", header: "التاريخ", render: (journal) => formatDate(journal.entry_date) },
          { key: "type", header: "النوع", render: (journal) => formatLabel(journal.type) },
          { key: "source", header: "المصدر", render: (journal) => formatLabel(journal.source) },
          { key: "desc", header: "البيان", render: (journal) => journal.description ?? "—" },
          { key: "reversal", header: "عكسي", render: (journal) => (journal.is_reversal ? "نعم" : "—") },
          {
            key: "actions",
            header: "إجراءات",
            render: (journal) => (
              <div style={{ display: "flex", gap: 6 }}>
                <Button variant="secondary" onClick={() => setDetailsFor(journal)}>السطور</Button>
                {canWrite && !journal.is_reversal && (
                  <Button variant="danger" onClick={() => reverseMutation.mutate(journal.id)} loading={reverseMutation.isPending && reverseMutation.variables === journal.id}>
                    قيد عكسي
                  </Button>
                )}
              </div>
            ),
          },
        ]}
        emptyMessage="لا توجد قيود مطابقة"
      />

      {/* تفاصيل القيد */}
      <Modal open={detailsFor !== null} wide title={detailsFor ? `القيد ${detailsFor.number}` : ""} onClose={() => setDetailsFor(null)}>
        {details.isLoading && <Loading />}
        {details.isError && <ErrorState message={details.error.message} onRetry={() => void details.refetch()} />}
        {details.data && (
          <>
            <div style={{ lineHeight: 2, marginBottom: 10 }}>
              <div>التاريخ: {formatDate(details.data.entry_date)} — النوع: {formatLabel(details.data.type)} — المصدر: {formatLabel(details.data.source)}</div>
              {details.data.description && <div>البيان: {details.data.description}</div>}
            </div>
            <Table
              rows={details.data.lines}
              rowKey={(line) => line.id}
              columns={[
                { key: "no", header: "#", render: (line) => line.line_no },
                { key: "account", header: "الحساب", render: (line) => `#${line.account_id}` },
                { key: "desc", header: "البيان", render: (line) => line.description ?? "—" },
                { key: "debit", header: "مدين", render: (line) => formatMoney(line.debit) },
                { key: "credit", header: "دائن", render: (line) => formatMoney(line.credit) },
              ]}
            />
          </>
        )}
      </Modal>

      {/* قيد يدوي */}
      <Modal open={createOpen} wide title="قيد يومية يدوي" onClose={() => setCreateOpen(false)}>
        <div className="form-grid">
          <Input label="التاريخ" type="date" value={entryDate} onChange={setEntryDate} />
          <Select
            label="نوع القيد"
            value={type}
            onChange={setType}
            options={JOURNAL_TYPES.map((value) => ({ value, label: formatLabel(value) }))}
          />
        </div>
        <Input label="البيان" value={description} onChange={setDescription} />

        <div className="field-label" style={{ marginTop: 8 }}>السطور (يجب أن يتوازن المدين والدائن)</div>
        {lines.map((line, index) => (
          <div className="tender-row" key={index}>
            <Select
              value={line.accountId}
              onChange={(value) => setLines((current) => current.map((item, i) => (i === index ? { ...item, accountId: value } : item)))}
              options={(accounts.data ?? []).filter((account) => account.is_postable).map((account) => ({
                value: String(account.id),
                label: `${account.code} — ${account.name}`,
              }))}
              placeholder="اختر الحساب…"
            />
            <Input type="number" step="0.01" min="0" value={line.debit} onChange={(value) => setLines((current) => current.map((item, i) => (i === index ? { ...item, debit: value } : item)))} />
            <Input type="number" step="0.01" min="0" value={line.credit} onChange={(value) => setLines((current) => current.map((item, i) => (i === index ? { ...item, credit: value } : item)))} />
            <Input placeholder="البيان" value={line.description} onChange={(value) => setLines((current) => current.map((item, i) => (i === index ? { ...item, description: value } : item)))} />
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setLines((current) => current.filter((_, i) => i !== index))} disabled={lines.length <= 2}>
              حذف
            </button>
          </div>
        ))}
        <Button variant="secondary" onClick={() => setLines((current) => [...current, { ...emptyLine }])}>
          + إضافة سطر
        </Button>
        <div style={{ marginTop: 10, display: "flex", gap: 16 }}>
          <span>مدين: <strong>{formatMoney(debitTotal)}</strong></span>
          <span>دائن: <strong>{formatMoney(creditTotal)}</strong></span>
          <span style={{ color: balanced ? "var(--success)" : "var(--danger)" }}>
            {balanced ? "متوازن ✅" : "غير متوازن ⚠️"}
          </span>
        </div>
        {createError && <p className="inline-error" role="alert">{createError}</p>}
        <div className="form-actions">
          <Button
            onClick={() => createMutation.mutate()}
            loading={createMutation.isPending}
            disabled={!balanced || lines.some((line) => !line.accountId)}
          >
            إنشاء القيد
          </Button>
          <Button variant="secondary" onClick={() => setCreateOpen(false)}>إلغاء</Button>
        </div>
      </Modal>
    </div>
  );
}
