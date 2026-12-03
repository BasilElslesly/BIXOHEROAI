/** صفحة العملاء والموردون: قائمة، إضافة، تعديل. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { partnersApi } from "../api/endpoints";
import type { Partner } from "../types";
import { Button, ErrorState, Input, Loading, Modal, Select, Table, useToast } from "../components/ui";
import { formatLabel, formatMoney } from "../utils/format";
import { useAuth } from "../auth/AuthContext";
import { hasCapability } from "../utils/permissions";

const emptyForm = {
  name: "",
  type: "customer",
  phone: "",
  email: "",
  address: "",
  credit_limit: "0",
};

export default function Partners() {
  const { user } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const canWrite = hasCapability(user?.role, "write");

  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Partner | null>(null);
  const [form, setForm] = useState(emptyForm);
  const [formError, setFormError] = useState<string | null>(null);

  const partners = useQuery({
    queryKey: ["partners", search, typeFilter],
    queryFn: () =>
      partnersApi.list({
        q: search || undefined,
        partner_type: typeFilter || undefined,
      }),
  });

  const saveMutation = useMutation({
    mutationFn: () => {
      const payload = {
        name: form.name.trim(),
        type: form.type as Partner["type"],
        phone: form.phone.trim() || null,
        email: form.email.trim() || null,
        address: form.address.trim() || null,
        credit_limit: form.credit_limit,
      };
      return editing ? partnersApi.update(editing.id, payload) : partnersApi.create(payload);
    },
    onSuccess: (partner) => {
      toast.success(editing ? `تم تحديث ${partner.name}` : `تمت إضافة ${partner.name}`);
      setModalOpen(false);
      void queryClient.invalidateQueries({ queryKey: ["partners"] });
    },
    onError: (error: Error) => setFormError(error.message),
  });

  if (partners.isLoading) return <Loading />;
  if (partners.isError) return <ErrorState message={partners.error.message} onRetry={() => void partners.refetch()} />;

  return (
    <div>
      <div className="page-title">
        <h2>🤝 العملاء والموردون</h2>
        {canWrite && (
          <Button
            onClick={() => {
              setEditing(null);
              setForm(emptyForm);
              setFormError(null);
              setModalOpen(true);
            }}
          >
            + حساب جديد
          </Button>
        )}
      </div>
      <div className="toolbar">
        <Input placeholder="ابحث بالاسم أو الهاتف…" value={search} onChange={setSearch} />
        <Select
          label="النوع"
          placeholder="الكل"
          value={typeFilter}
          onChange={setTypeFilter}
          options={[
            { value: "customer", label: "عميل" },
            { value: "supplier", label: "مورد" },
          ]}
        />
      </div>

      <Table<Partner>
        rows={partners.data ?? []}
        rowKey={(partner) => partner.id}
        columns={[
          { key: "code", header: "الرمز", render: (partner) => partner.code },
          { key: "name", header: "الاسم", render: (partner) => partner.name },
          { key: "type", header: "النوع", render: (partner) => formatLabel(partner.type) },
          { key: "phone", header: "الهاتف", render: (partner) => partner.phone ?? "—" },
          { key: "email", header: "البريد", render: (partner) => partner.email ?? "—" },
          { key: "limit", header: "حد الائتمان", render: (partner) => formatMoney(partner.credit_limit) },
          { key: "active", header: "الحالة", render: (partner) => formatLabel(partner.is_active ? "posted" : "cancelled") },
          {
            key: "actions",
            header: "إجراءات",
            render: (partner) =>
              canWrite ? (
                <Button
                  variant="secondary"
                  onClick={() => {
                    setEditing(partner);
                    setForm({
                      name: partner.name,
                      type: partner.type,
                      phone: partner.phone ?? "",
                      email: partner.email ?? "",
                      address: partner.address ?? "",
                      credit_limit: partner.credit_limit,
                    });
                    setFormError(null);
                    setModalOpen(true);
                  }}
                >
                  تعديل
                </Button>
              ) : (
                "—"
              ),
          },
        ]}
        emptyMessage="لا توجد حسابات تجارية مطابقة"
      />

      <Modal open={modalOpen} title={editing ? `تعديل: ${editing.name}` : "حساب تجاري جديد"} onClose={() => setModalOpen(false)}>
        <div className="form-grid">
          <Input label="الاسم" value={form.name} onChange={(value) => setForm({ ...form, name: value })} required />
          <Select
            label="النوع"
            value={form.type}
            onChange={(value) => setForm({ ...form, type: value })}
            options={[
              { value: "customer", label: "عميل" },
              { value: "supplier", label: "مورد" },
              { value: "both", label: "عميل ومورد" },
            ]}
          />
          <Input label="الهاتف" value={form.phone} onChange={(value) => setForm({ ...form, phone: value })} />
          <Input label="البريد الإلكتروني" type="email" value={form.email} onChange={(value) => setForm({ ...form, email: value })} />
          <Input label="حد الائتمان" type="number" step="0.01" min="0" value={form.credit_limit} onChange={(value) => setForm({ ...form, credit_limit: value })} />
        </div>
        <Input label="العنوان" value={form.address} onChange={(value) => setForm({ ...form, address: value })} />
        {formError && <p className="inline-error" role="alert">{formError}</p>}
        <div className="form-actions">
          <Button onClick={() => saveMutation.mutate()} loading={saveMutation.isPending}>
            {editing ? "حفظ التعديلات" : "إضافة"}
          </Button>
          <Button variant="secondary" onClick={() => setModalOpen(false)}>إلغاء</Button>
        </div>
      </Modal>
    </div>
  );
}
