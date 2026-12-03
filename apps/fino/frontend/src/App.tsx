import { Route, Routes } from "react-router-dom";
import { AuthProvider } from "./auth/AuthContext";
import { ToastProvider } from "./components/ui";
import ProtectedRoute from "./components/ProtectedRoute";
import Layout from "./components/Layout";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import Pos from "./pages/Pos";
import Products from "./pages/Products";
import Partners from "./pages/Partners";
import Invoices from "./pages/Invoices";
import Payments from "./pages/Payments";
import Journals from "./pages/Journals";
import Accounts from "./pages/Accounts";
import Periods from "./pages/Periods";
import Reports from "./pages/Reports";
import Advisory from "./pages/Advisory";
import Admin from "./pages/Admin";

export default function App() {
  return (
    <AuthProvider>
      <ToastProvider>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route element={<ProtectedRoute />}>
            <Route element={<Layout />}>
              <Route path="/" element={<Dashboard />} />
              <Route path="/pos" element={<Pos />} />
              <Route path="/products" element={<Products />} />
              <Route path="/partners" element={<Partners />} />
              <Route path="/invoices" element={<Invoices />} />
              <Route path="/payments" element={<Payments />} />
              <Route path="/journals" element={<Journals />} />
              <Route path="/accounts" element={<Accounts />} />
              <Route path="/periods" element={<Periods />} />
              <Route path="/reports" element={<Reports />} />
          <Route path="/advisory" element={<Advisory />} />
              <Route path="/admin" element={<Admin />} />
              <Route path="*" element={<NotFound />} />
            </Route>
          </Route>
        </Routes>
      </ToastProvider>
    </AuthProvider>
  );
}

function NotFound() {
  return (
    <div className="state state-empty">
      <span aria-hidden="true">🧭</span>
      <span>الصفحة غير موجودة</span>
    </div>
  );
}
