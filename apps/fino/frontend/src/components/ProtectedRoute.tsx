/** حماية المسارات: توجيه لصفحة الدخول عند عدم وجود جلسة صالحة. */
import { Navigate, Outlet, useLocation } from "react-router-dom";
import { readStoredUser } from "../auth/AuthContext";

export default function ProtectedRoute() {
  const location = useLocation();
  const user = readStoredUser();
  if (!user || !localStorage.getItem("fino_access_token")) {
    return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  }
  return <Outlet />;
}
