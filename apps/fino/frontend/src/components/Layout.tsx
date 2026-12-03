/** الهيكل العام: قائمة جانبية حسب الدور، رأس الصفحة، وتنبيهات. */
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { hasCapability } from "../utils/permissions";
import type { Capability } from "../utils/permissions";
import { formatLabel } from "../utils/format";

interface NavItem {
  to: string;
  label: string;
  icon: string;
  capability?: Capability;
}

const NAV_ITEMS: NavItem[] = [
  { to: "/", label: "لوحة التحكم", icon: "📊" },
  { to: "/pos", label: "نقطة البيع", icon: "🛒", capability: "pos" },
  { to: "/products", label: "المنتجات", icon: "📦" },
  { to: "/partners", label: "العملاء والموردون", icon: "🤝" },
  { to: "/invoices", label: "الفواتير", icon: "🧾" },
  { to: "/payments", label: "المدفوعات", icon: "💸", capability: "pos" },
  { to: "/journals", label: "القيود", icon: "📒" },
  { to: "/accounts", label: "دليل الحسابات", icon: "🌳" },
  { to: "/periods", label: "الفترات", icon: "🗓️" },
  { to: "/reports", label: "التقارير", icon: "📈" },
  { to: "/advisory", label: "الاستشارات", icon: "🧭" },
  { to: "/admin", label: "الإدارة", icon: "⚙️", capability: "users_read" },
];

export default function Layout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();

  const handleLogout = () => {
    logout();
    navigate("/login", { replace: true });
  };

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark">FINO</span>
          <span className="brand-sub">الإدارة المالية</span>
        </div>
        <nav>
          {NAV_ITEMS.filter((item) => !item.capability || hasCapability(user?.role, item.capability)).map((item) => (
            <NavLink key={item.to} to={item.to} className={({ isActive }) => `nav-link ${isActive ? "active" : ""}`} end={item.to === "/"}>
              <span aria-hidden="true">{item.icon}</span> {item.label}
            </NavLink>
          ))}
        </nav>
      </aside>
      <div className="main">
        <header className="topbar">
          <div className="topbar-title">
            مرحبًا، {user?.full_name || user?.username}{" "}
            <span className={`role-badge role-${user?.role}`}>{formatLabel(user?.role ?? "")}</span>
          </div>
          <button type="button" className="btn btn-ghost" onClick={handleLogout}>
            تسجيل الخروج
          </button>
        </header>
        <main className="content">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
