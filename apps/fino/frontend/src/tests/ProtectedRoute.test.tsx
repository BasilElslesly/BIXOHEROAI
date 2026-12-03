/** اختبار ProtectedRoute: يوجّه لصفحة الدخول عند عدم وجود جلسة، ويسمح بالمرور مع جلسة. */
import { render, screen } from "@testing-library/react";
import { describe, expect, it, beforeEach, afterEach } from "vitest";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import ProtectedRoute from "../components/ProtectedRoute";
import { AuthProvider } from "../auth/AuthContext";
import type { User } from "../types";

function LoginPage() {
  return <div>صفحة تسجيل الدخول</div>;
}
function InnerPage() {
  return <div>محتوى محمي</div>;
}

function renderRoutes() {
  return render(
    <AuthProvider>
      <MemoryRouter initialEntries={["/secret"]}>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route element={<ProtectedRoute />}>
            <Route path="/secret" element={<InnerPage />} />
          </Route>
        </Routes>
      </MemoryRouter>
    </AuthProvider>,
  );
}

const sampleUser: User = {
  id: 1,
  username: "tester",
  full_name: null,
  email: null,
  role: "admin",
  is_active: true,
  last_login_at: null,
};

beforeEach(() => {
  localStorage.clear();
});
afterEach(() => {
  localStorage.clear();
});

describe("ProtectedRoute", () => {
  it("يوجّه لصفحة الدخول عند عدم وجود توكن", () => {
    renderRoutes();
    expect(screen.getByText("صفحة تسجيل الدخول")).toBeInTheDocument();
    expect(screen.queryByText("محتوى محمي")).not.toBeInTheDocument();
  });

  it("يسمح بالوصول للمحتوى عند وجود جلسة صالحة", () => {
    localStorage.setItem("fino_access_token", "dummy-access-token");
    localStorage.setItem("fino_user", JSON.stringify(sampleUser));
    renderRoutes();
    expect(screen.getByText("محتوى محمي")).toBeInTheDocument();
    expect(screen.queryByText("صفحة تسجيل الدخول")).not.toBeInTheDocument();
  });
});
