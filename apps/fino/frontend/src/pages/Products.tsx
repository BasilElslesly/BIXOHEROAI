/** صفحة المنتجات: قائمة، إضافة/تعديل، سجل حركات الصنف. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { productsApi } from "../api/endpoints";
import type { Product, ProductMove } from "../types";
import { Button, ErrorState, Input, Loading, Modal, Select, Table, useToast } from "../components/ui";
import { formatDate, formatLabel, formatMoney, formatNumber } from "../utils/format";
import { useAuth } from "../auth/AuthContext";
import { hasCapability } from "../utils/permissions";

const emptyForm = { sku: "", name: "", unit: "قطعة", sale_price: "0", cost_price: "0", is_service: "no" };

export default function Products() {
  const { user } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const canWrite = hasCapability(user?.role, "write");

  const [search, setSearch] = useState("");
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Product | null>(null);
  const [form, setForm] = useState(emptyForm);
  const [formError, setFormError] = useState<string | null>(null);
  const [movesFor, setMovesFor] = useState<Product | null>(null);

  const products = useQuery({
    queryKey: ["products", search],
    queryFn: () => productsApi.list(search ? { q: search } : undefined),
  });
  const moves = useQuery({
    queryKey: ["product-moves", movesFor?.id],
    queryFn: () => productsApi.moves(movesFor!.id),
    enabled: movesFor !== null,
  });

  const saveMutation = useMutation({
    mutationFn: () => {
      const payload = {
        sku: form.sku.trim(),
        name: form.name.trim(),
        unit: form.unit.trim() || "قطعة",
        sale_price: form.sale_price,
        cost_price: form.cost_price,
        is_service: form.is_service === "yes",
      };
      return editing ? productsApi.update(editing.id, payload) : productsApi.create(payload);
    },
    onSuccess: (product) => {
      toast.success(editing ? `تم تحديث الصنف ${product.name}` : `تمت إضافة الصنف ${product.name}`);
      setModalOpen(false);
      void queryClient.invalidateQueries({ queryKey: ["products"] });
    },
    onError: (error: Error) => setFormError(error.message),
  });

  const openCreate = () => {
    setEditing(null);
    setForm(emptyForm);
    setFormError(null);
    setModalOpen(true);
  };

  const openEdit = (product: Product) => {
    setEditing(product);
    setForm({
      sku: product.sku,
      name: product.name,
      unit: product.unit,
      sale_price: product.sale_price,
      cost_price: product.cost_price,
      is_service: product.is_service ? "yes" : "no",
    });
    setFormError(null);
    setModalOpen(true);
  };

  if (products.isLoading) return <Loading />;
  if (products.isError) return <ErrorState message={products.error.message} onRetry={() => void products.refetch()} />;

  return (
    <div>
      <div className="page-title">
        <h2>📦 المنتجات</h2>
        {canWrite && <Button onClick={openCreate}>+ منتج جديد</Button>}
      </div>
      <div className="toolbar">
        <Input placeholder="ابحث بالاسم أو الرمز…" value={search} onChange={setSearch} />
      </div>

      <Table<Product>
        rows={products.data ?? []}
        rowKey={(product) => product.id}
        columns={[
          { key: "sku", header: "الرمز", render: (product) => product.sku },
          { key: "name", header: "الاسم", render: (product) => product.name },
          { key: "unit", header: "الوحدة", render: (product) => product.unit },
          { key: "qty", header: "الكمية", render: (product) => formatNumber(product.quantity) },
          { key: "cost", header: "سعر التكلفة", render: (product) => formatMoney(product.cost_price) },
          { key: "sale", header: "سعر البيع", render: (product) => formatMoney(product.sale_price) },
          { key: "service", header: "النوع", render: (product) => (product.is_service ? "خدمة" : "صنف") },
          { key: "active", header: "الحالة", render: (product) => formatLabel(product.is_active ? "posted" : "draft") },
          {
            key: "actions",
            header: "إجراءات",
            render: (product) => (
              <div style={{ display: "flex", gap: 6 }}>
                <Button variant="secondary" onClick={() => setMovesFor(product)}>الحركات</Button>
                {canWrite && <Button variant="secondary" onClick={() => openEdit(product)}>تعديل</Button>}
              </div>
            ),
          },
        ]}
        emptyMessage="لا توجد منتجات مطابقة"
      />

      <Modal open={modalOpen} title={editing ? `تعديل الصنف: ${editing.name}` : "منتج جديد"} onClose={() => setModalOpen(false)}>
        <div className="form-grid">
          <Input label="الرمز (SKU)" value={form.sku} onChange={(value) => setForm({ ...form, sku: value })} disabled={editing !== null} required />
          <Input label="الاسم" value={form.name} onChange={(value) => setForm({ ...form, name: value })} required />
          <Input label="الوحدة" value={form.unit} onChange={(value) => setForm({ ...form, unit: value })} />
          <Input label="سعر التكلفة" type="number" step="0.01" min="0" value={form.cost_price} onChange={(value) => setForm({ ...form, cost_price: value })} />
          <Input label="سعر البيع" type="number" step="0.01" min="0" value={form.sale_price} onChange={(value) => setForm({ ...form, sale_price: value })} />
          <Select
            label="النوع"
            value={form.is_service}
            onChange={(value) => setForm({ ...form, is_service: value })}
            options={[
              { value: "no", label: "صنف (مخزني)" },
              { value: "yes", label: "خدمة" },
            ]}
          />
        </div>
        {formError && <p className="inline-error" role="alert">{formError}</p>}
        <div className="form-actions">
          <Button onClick={() => saveMutation.mutate()} loading={saveMutation.isPending}>
            {editing ? "حفظ التعديلات" : "إضافة"}
          </Button>
          <Button variant="secondary" onClick={() => setModalOpen(false)}>إلغاء</Button>
        </div>
      </Modal>

      <Modal
        open={movesFor !== null}
        wide
        title={movesFor ? `حركات الصنف: ${movesFor.name}` : ""}
        onClose={() => setMovesFor(null)}
      >
        {moves.isLoading && <Loading />}
        {moves.isError && <ErrorState message={moves.error.message} onRetry={() => void moves.refetch()} />}
        {moves.data && (
          <Table<ProductMove>
            rows={moves.data}
            rowKey={(move) => move.id}
            columns={[
              { key: "date", header: "التاريخ", render: (move) => formatDate(move.date) },
              { key: "type", header: "النوع", render: (move) => formatLabel(move.type) },
              { key: "qty", header: "الكمية", render: (move) => formatNumber(move.quantity) },
              { key: "cost", header: "تكلفة الوحدة", render: (move) => formatMoney(move.unit_cost) },
              { key: "value", header: "القيمة", render: (move) => formatMoney(move.value) },
              { key: "ref", header: "المرجع", render: (move) => (move.reference_id ? `${formatLabel(move.reference_type ?? "")} #${move.reference_id}` : "—") },
            ]}
            emptyMessage="لا توجد حركات مسجلة لهذا الصنف"
          />
        )}
      </Modal>
    </div>
  );
}
