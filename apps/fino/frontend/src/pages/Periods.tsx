/** الفترات المحاسبية: قائمة، إنشاء (محاسب)، إغلاق/إعادة فتح (admin). */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { periodsApi } from "../api/endpoints";
import type { Period } from "../types";
import { Button, ErrorState, Input, Loading, Modal, Table, useToast } from "../components/ui";
import { formatDate, formatDateTime, formatLabel } from "../utils/format";
import { useAuth } from "../auth/AuthContext";
import { hasCapability } from "../utils/permissions";

export default function Periods() {
  const { user } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const isAdmin = hasCapability(user?.role, "admin");
  const isAccountant = hasCapability(user?.role, "accounting");

  const [createOpen, setCreateOpen] = useState(false);
  const [form, setForm] = useState({ code: "", name: "", startDate: "", endDate: "" });
  const [formError, setFormError] = useState<string | null>(null);

  const periods = useQuery({ queryKey: ["periods"], queryFn: periodsApi.list });

  const createMutation = useMutation({
    mutationFn: () =>
      periodsApi.create({
        code: form.code.trim(),
        name: form.name.trim(),
        start_date: form.startDate,
        end_date: form.endDate,
      }),
    onSuccess: (period) => {
      toast.success(`تمت إضافة الفترة ${period.code}`);
      setCreateOpen(false);
      void queryClient.invalidateQueries({ queryKey: ["periods"] });
    },
    onError: (error: Error) => setFormError(error.message),
  });
  const closeMutation = useMutation({
    mutationFn: (id: number) => periodsApi.close(id),
    onSuccess: (period) => {
      toast.success(`تم إغلاق الفترة ${period.code}`);
      void queryClient.invalidateQueries({ queryKey: ["periods"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });
  const reopenMutation = useMutation({
    mutationFn: (id: number) => periodsApi.reopen(id),
    onSuccess: (period) => {
      toast.success(`تمت إعادة فتح الفترة ${period.code}`);
      void queryClient.invalidateQueries({ queryKey: ["periods"] });
    },
    onError: (error: Error) => toast.error(error.message),
  });

  if (periods.isLoading) return <Loading />;
  if (periods.isError) return <ErrorState message={periods.error.message} onRetry={() => void periods.refetch()} />;

  return (
    <div>
      <div className="page-title">
        <h2>🗓️ الفترات المحاسبية</h2>
        {isAccountant && <Button onClick={() => { setFormError(null); setCreateOpen(true); }}>+ فترة جديدة</Button>}
      </div>

      <Table<Period>
        rows={periods.data ?? []}
        rowKey={(period) => period.id}
        columns={[
          { key: "code", header: "الرمز", render: (period) => period.code },
          { key: "name", header: "الاسم", render: (period) => period.name },
          { key: "start", header: "من", render: (period) => formatDate(period.start_date) },
          { key: "end", header: "إلى", render: (period) => formatDate(period.end_date) },
          { key: "status", header: "الحالة", render: (period) => formatLabel(period.status) },
          { key: "closedAt", header: "أُغلقت في", render: (period) => (period.closed_at ? formatDateTime(period.closed_at) : "—") },
          {
            key: "actions",
            header: "إجراءات",
            render: (period) =>
              isAdmin ? (
                period.status === "open" ? (
                  <Button variant="danger" onClick={() => closeMutation.mutate(period.id)} loading={closeMutation.isPending && closeMutation.variables === period.id}>
                    إغلاق الفترة
                  </Button>
                ) : (
                  <Button variant="secondary" onClick={() => reopenMutation.mutate(period.id)} loading={reopenMutation.isPending && reopenMutation.variables === period.id}>
                    إعادة فتح
                  </Button>
                )
              ) : (
                <span className="badge">الإغلاق/الفتح للمدير فقط</span>
              ),
          },
        ]}
        emptyMessage="لا توجد فترات محاسبية بعد"
      />

      <Modal open={createOpen} title="فترة محاسبية جديدة" onClose={() => setCreateOpen(false)}>
        <Input label="الرمز (مثل 2025-01)" value={form.code} onChange={(value) => setForm({ ...form, code: value })} required />
        <Input label="الاسم" value={form.name} onChange={(value) => setForm({ ...form, name: value })} required />
        <div className="form-grid">
          <Input label="تاريخ البداية" type="date" value={form.startDate} onChange={(value) => setForm({ ...form, startDate: value })} required />
          <Input label="تاريخ النهاية" type="date" value={form.endDate} onChange={(value) => setForm({ ...form, endDate: value })} required />
        </div>
        {formError && <p className="inline-error" role="alert">{formError}</p>}
        <div className="form-actions">
          <Button
            onClick={() => createMutation.mutate()}
            loading={createMutation.isPending}
            disabled={!form.code.trim() || !form.name.trim() || !form.startDate || !form.endDate}
          >
            إضافة
          </Button>
          <Button variant="secondary" onClick={() => setCreateOpen(false)}>إلغاء</Button>
        </div>
      </Modal>
    </div>
  );
}
