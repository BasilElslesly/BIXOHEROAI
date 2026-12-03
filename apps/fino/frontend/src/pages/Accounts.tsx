/** دليل الحسابات: عرض مسطح وشجري، إضافة/تعديل (accountant فأعلى). */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { accountsApi } from "../api/endpoints";
import type { Account, AccountTreeNode } from "../types";
import { Button, ErrorState, Input, Loading, Modal, Select, Table, useToast } from "../components/ui";
import { formatLabel } from "../utils/format";
import { useAuth } from "../auth/AuthContext";
import { hasCapability } from "../utils/permissions";

const ACCOUNT_TYPES: Account["type"][] = ["asset", "liability", "equity", "revenue", "expense"];

function TreeNodes({ nodes }: { nodes: AccountTreeNode[] }) {
  return (
    <ul>
      {nodes.map((node) => (
        <li key={node.id}>
          <div className="tree-node">
            <span className="code">{node.code}</span>
            <span>{node.name}</span>
            <span className="badge">{formatLabel(node.type)}</span>
            {node.is_postable && <span className="badge badge-postable">قابل للترحيل</span>}
          </div>
          {node.children.length > 0 && <TreeNodes nodes={node.children} />}
        </li>
      ))}
    </ul>
  );
}

export default function Accounts() {
  const { user } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const canWrite = hasCapability(user?.role, "accounting");

  const [view, setView] = useState<"tree" | "flat">("tree");
  const [search, setSearch] = useState("");
  const [createOpen, setCreateOpen] = useState(false);
  const [form, setForm] = useState({ code: "", name: "", type: "asset", parentId: "", isPostable: "yes", description: "" });
  const [formError, setFormError] = useState<string | null>(null);

  const flat = useQuery({
    queryKey: ["accounts", search],
    queryFn: () => accountsApi.list(search ? { q: search } : undefined),
  });
  const tree = useQuery({ queryKey: ["accounts-tree"], queryFn: accountsApi.tree });

  const createMutation = useMutation({
    mutationFn: () =>
      accountsApi.create({
        code: form.code.trim(),
        name: form.name.trim(),
        type: form.type as Account["type"],
        parent_id: form.parentId ? Number(form.parentId) : null,
        is_postable: form.isPostable === "yes",
        description: form.description.trim() || null,
      }),
    onSuccess: (account) => {
      toast.success(`تمت إضافة الحساب ${account.code} — ${account.name}`);
      setCreateOpen(false);
      void queryClient.invalidateQueries({ queryKey: ["accounts"] });
      void queryClient.invalidateQueries({ queryKey: ["accounts-tree"] });
    },
    onError: (error: Error) => setFormError(error.message),
  });

  return (
    <div>
      <div className="page-title">
        <h2>🌳 دليل الحسابات</h2>
        <div style={{ display: "flex", gap: 8 }}>
          <Button variant={view === "tree" ? "primary" : "secondary"} onClick={() => setView("tree")}>شجرة</Button>
          <Button variant={view === "flat" ? "primary" : "secondary"} onClick={() => setView("flat")}>قائمة</Button>
          {canWrite && <Button onClick={() => { setFormError(null); setCreateOpen(true); }}>+ حساب جديد</Button>}
        </div>
      </div>

      {view === "flat" && (
        <>
          <div className="toolbar">
            <Input placeholder="ابحث بالرمز أو الاسم…" value={search} onChange={setSearch} />
          </div>
          {flat.isLoading && <Loading />}
          {flat.isError && <ErrorState message={flat.error.message} onRetry={() => void flat.refetch()} />}
          {flat.data && (
            <Table<Account>
              rows={flat.data}
              rowKey={(account) => account.id}
              columns={[
                { key: "code", header: "الرمز", render: (account) => account.code },
                { key: "name", header: "الاسم", render: (account) => account.name },
                { key: "type", header: "النوع", render: (account) => formatLabel(account.type) },
                { key: "subtype", header: "التصنيف", render: (account) => account.subtype ? formatLabel(account.subtype) : "—" },
                { key: "postable", header: "ترحيل", render: (account) => (account.is_postable ? "نعم" : "لا") },
                { key: "system", header: "نظامي", render: (account) => (account.is_system ? "نعم" : "—") },
                { key: "active", header: "الحالة", render: (account) => formatLabel(account.is_active ? "posted" : "cancelled") },
              ]}
              emptyMessage="لا توجد حسابات مطابقة"
            />
          )}
        </>
      )}

      {view === "tree" && (
        <>
          {tree.isLoading && <Loading />}
          {tree.isError && <ErrorState message={tree.error.message} onRetry={() => void tree.refetch()} />}
          {tree.data && (
            <div className="card tree">
              {tree.data.length > 0 ? <TreeNodes nodes={tree.data} /> : <p>لا توجد حسابات بعد</p>}
            </div>
          )}
        </>
      )}

      <Modal open={createOpen} title="حساب جديد" onClose={() => setCreateOpen(false)}>
        <div className="form-grid">
          <Input label="الرمز" value={form.code} onChange={(value) => setForm({ ...form, code: value })} required />
          <Input label="الاسم" value={form.name} onChange={(value) => setForm({ ...form, name: value })} required />
          <Select
            label="النوع"
            value={form.type}
            onChange={(value) => setForm({ ...form, type: value })}
            options={ACCOUNT_TYPES.map((value) => ({ value, label: formatLabel(value) }))}
          />
          <Select
            label="الحساب الأب (اختياري)"
            placeholder="بدون"
            value={form.parentId}
            onChange={(value) => setForm({ ...form, parentId: value })}
            options={(tree.data ?? []).flatMap((node) => collectNodes(node)).map((node) => ({
              value: String(node.id),
              label: `${node.code} — ${node.name}`,
            }))}
          />
          <Select
            label="قابل للترحيل"
            value={form.isPostable}
            onChange={(value) => setForm({ ...form, isPostable: value })}
            options={[
              { value: "yes", label: "نعم" },
              { value: "no", label: "لا (حساب تجميعي)" },
            ]}
          />
        </div>
        <Input label="الوصف (اختياري)" value={form.description} onChange={(value) => setForm({ ...form, description: value })} />
        {formError && <p className="inline-error" role="alert">{formError}</p>}
        <div className="form-actions">
          <Button onClick={() => createMutation.mutate()} loading={createMutation.isPending}>إضافة</Button>
          <Button variant="secondary" onClick={() => setCreateOpen(false)}>إلغاء</Button>
        </div>
      </Modal>
    </div>
  );
}

function collectNodes(node: AccountTreeNode): AccountTreeNode[] {
  return [node, ...node.children.flatMap(collectNodes)];
}
