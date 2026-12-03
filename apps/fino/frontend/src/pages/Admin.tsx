/** صفحة الإدارة (admin): المستخدمون + سجل التدقيق. */
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { auditApi, usersApi } from "../api/endpoints";
import type { AuditLog, User } from "../types";
import { Button, ErrorState, Input, Loading, Modal, Select, Table, useToast } from "../components/ui";
import { formatDateTime, formatLabel } from "../utils/format";
import { useAuth } from "../auth/AuthContext";
import { hasCapability } from "../utils/permissions";

const ROLES: User["role"][] = ["admin", "accountant", "cashier", "viewer"];

export default function Admin() {
  const { user: currentUser } = useAuth();
  const toast = useToast();
  const queryClient = useQueryClient();
  const isAdmin = hasCapability(currentUser?.role, "admin");
  const canReadUsers = hasCapability(currentUser?.role, "users_read");

  const [createOpen, setCreateOpen] = useState(false);
  const [form, setForm] = useState({ username: "", password: "", fullName: "", email: "", role: "viewer" });
  const [formError, setFormError] = useState<string | null>(null);
  const [editing, setEditing] = useState<User | null>(null);
  const [editPassword, setEditPassword] = useState("");

  const users = useQuery({ queryKey: ["users"], queryFn: usersApi.list, enabled: canReadUsers });
  const logs = useQuery({ queryKey: ["audit-logs"], queryFn: () => auditApi.list({ limit: 200 }) });

  const createMutation = useMutation({
    mutationFn: () =>
      usersApi.create({
        username: form.username.trim(),
        password: form.password,
        full_name: form.fullName.trim() || null,
        email: form.email.trim() || null,
        role: form.role as User["role"],
      }),
    onSuccess: (user) => {
      toast.success(`تم إنشاء المستخدم ${user.username}`);
      setCreateOpen(false);
      void queryClient.invalidateQueries({ queryKey: ["users"] });
    },
    onError: (error: Error) => setFormError(error.message),
  });

  const updateMutation = useMutation({
    mutationFn: () =>
      usersApi.update(editing!.id, {
        full_name: editing!.full_name,
        email: editing!.email,
        role: editing!.role,
        is_active: editing!.is_active,
        ...(editPassword ? { password: editPassword } : {}),
      }),
    onSuccess: () => {
      toast.success("تم تحديث المستخدم");
      setEditing(null);
      setEditPassword("");
      void queryClient.invalidateQueries({ queryKey: ["users"] });
    },
    onError: (error: Error) => setFormError(error.message),
  });

  if (!canReadUsers) {
    return (
      <div>
        <div className="page-title"><h2>⚙️ الإدارة</h2></div>
        <ErrorState message="هذه الصفحة متاحة للمدير والمحاسب فقط" />
      </div>
    );
  }

  return (
    <div>
      <div className="page-title">
        <h2>⚙️ الإدارة</h2>
        {isAdmin && <Button onClick={() => { setFormError(null); setCreateOpen(true); }}>+ مستخدم جديد</Button>}
      </div>

      <div className="card" style={{ marginBottom: 16 }}>
        <h3>المستخدمون</h3>
        {users.isLoading && <Loading />}
        {users.isError && <ErrorState message={users.error.message} onRetry={() => void users.refetch()} />}
        {users.data && (
          <Table<User>
            rows={users.data}
            rowKey={(user) => user.id}
            columns={[
              { key: "username", header: "اسم المستخدم", render: (user) => user.username },
              { key: "fullName", header: "الاسم", render: (user) => user.full_name ?? "—" },
              { key: "email", header: "البريد", render: (user) => user.email ?? "—" },
              { key: "role", header: "الدور", render: (user) => formatLabel(user.role) },
              { key: "active", header: "نشط", render: (user) => (user.is_active ? "نعم" : "لا") },
              { key: "lastLogin", header: "آخر دخول", render: (user) => (user.last_login_at ? formatDateTime(user.last_login_at) : "—") },
              {
                key: "actions",
                header: "إجراءات",
                render: (user) =>
                  isAdmin ? (
                    <Button
                      variant="secondary"
                      onClick={() => {
                        setFormError(null);
                        setEditPassword("");
                        setEditing({ ...user });
                      }}
                    >
                      تعديل
                    </Button>
                  ) : (
                    <span className="badge">تعديل المستخدمين للمدير فقط</span>
                  ),
              },
            ]}
            emptyMessage="لا يوجد مستخدمون"
          />
        )}
      </div>

      <div className="card">
        <h3>سجل التدقيق (آخر 200 عملية)</h3>
        {logs.isLoading && <Loading />}
        {logs.isError && <ErrorState message={logs.error.message} onRetry={() => void logs.refetch()} />}
        {logs.data && (
          <Table<AuditLog>
            rows={logs.data}
            rowKey={(log) => log.id}
            columns={[
              { key: "time", header: "الوقت", render: (log) => formatDateTime(log.created_at) },
              { key: "user", header: "المستخدم", render: (log) => log.username ?? "نظام" },
              { key: "action", header: "الإجراء", render: (log) => log.action },
              { key: "entity", header: "الكيان", render: (log) => (log.entity_type ? `${formatLabel(log.entity_type)}${log.entity_id ? ` #${log.entity_id}` : ""}` : "—") },
              { key: "ip", header: "عنوان IP", render: (log) => log.ip_address ?? "—" },
            ]}
            emptyMessage="سجل التدقيق فارغ"
          />
        )}
      </div>

      <Modal open={createOpen} title="مستخدم جديد" onClose={() => setCreateOpen(false)}>
        <div className="form-grid">
          <Input label="اسم المستخدم" value={form.username} onChange={(value) => setForm({ ...form, username: value })} required placeholder="حروف إنجليزية وأرقام فقط" />
          <Input label="كلمة المرور (8 أحرف على الأقل)" type="password" value={form.password} onChange={(value) => setForm({ ...form, password: value })} required />
          <Input label="الاسم الكامل" value={form.fullName} onChange={(value) => setForm({ ...form, fullName: value })} />
          <Input label="البريد الإلكتروني" type="email" value={form.email} onChange={(value) => setForm({ ...form, email: value })} />
          <Select
            label="الدور"
            value={form.role}
            onChange={(value) => setForm({ ...form, role: value })}
            options={ROLES.map((role) => ({ value: role, label: formatLabel(role) }))}
          />
        </div>
        {formError && <p className="inline-error" role="alert">{formError}</p>}
        <div className="form-actions">
          <Button
            onClick={() => createMutation.mutate()}
            loading={createMutation.isPending}
            disabled={!form.username.trim() || form.password.length < 8}
          >
            إنشاء
          </Button>
          <Button variant="secondary" onClick={() => setCreateOpen(false)}>إلغاء</Button>
        </div>
      </Modal>

      <Modal open={editing !== null} title={editing ? `تعديل المستخدم: ${editing.username}` : ""} onClose={() => setEditing(null)}>
        {editing && (
          <>
            <Input label="الاسم الكامل" value={editing.full_name ?? ""} onChange={(value) => setEditing({ ...editing, full_name: value })} />
            <Input label="البريد الإلكتروني" type="email" value={editing.email ?? ""} onChange={(value) => setEditing({ ...editing, email: value })} />
            <Select
              label="الدور"
              value={editing.role}
              onChange={(value) => setEditing({ ...editing, role: value as User["role"] })}
              options={ROLES.map((role) => ({ value: role, label: formatLabel(role) }))}
            />
            <Select
              label="نشط"
              value={editing.is_active ? "yes" : "no"}
              onChange={(value) => setEditing({ ...editing, is_active: value === "yes" })}
              options={[
                { value: "yes", label: "نعم" },
                { value: "no", label: "لا (تعطيل الحساب)" },
              ]}
            />
            <Input label="كلمة مرور جديدة (اتركها فارغًا للإبقاء)" type="password" value={editPassword} onChange={setEditPassword} />
            {formError && <p className="inline-error" role="alert">{formError}</p>}
            <div className="form-actions">
              <Button onClick={() => updateMutation.mutate()} loading={updateMutation.isPending}>حفظ</Button>
              <Button variant="secondary" onClick={() => setEditing(null)}>إلغاء</Button>
            </div>
          </>
        )}
      </Modal>
    </div>
  );
}
