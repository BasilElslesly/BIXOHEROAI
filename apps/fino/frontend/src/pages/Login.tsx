/** صفحة الدخول: POST /auth/login وحفظ التوكنات وبيانات المستخدم. */
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { authApi } from "../api/endpoints";
import { useAuth } from "../auth/AuthContext";
import { Button, Input } from "../components/ui";

export default function Login() {
  const { loginSuccess } = useAuth();
  const navigate = useNavigate();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const handleSubmit = async () => {
    setError(null);
    if (username.trim().length < 3 || password.length < 6) {
      setError("اسم المستخدم يجب أن يكون 3 أحرف على الأقل وكلمة المرور 6 أحرف على الأقل");
      return;
    }
    setLoading(true);
    try {
      const tokens = await authApi.login(username.trim(), password);
      loginSuccess(tokens.access_token, tokens.refresh_token, tokens.user);
      navigate("/", { replace: true });
    } catch (err) {
      setError(err instanceof Error ? err.message : "تعذر تسجيل الدخول، حاول مرة أخرى");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="login-page">
      <form
        className="login-card"
        onSubmit={(event) => {
          event.preventDefault();
          void handleSubmit();
        }}
      >
        <h1>FINO</h1>
        <p className="login-sub">نظام الإدارة المالية — تسجيل الدخول</p>
        <Input label="اسم المستخدم" value={username} onChange={setUsername} required placeholder="username" />
        <Input label="كلمة المرور" value={password} onChange={setPassword} type="password" required />
        {error && <p className="inline-error" role="alert">{error}</p>}
        <Button type="submit" loading={loading} disabled={loading}>
          دخول
        </Button>
      </form>
    </div>
  );
}
