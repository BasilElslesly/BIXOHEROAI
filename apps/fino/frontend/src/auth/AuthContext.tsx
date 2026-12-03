/** سياق المصادقة: حفظ التوكنات وبيانات المستخدم في localStorage. */
import { createContext, useCallback, useContext, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { REFRESH_TOKEN_KEY, TOKEN_KEY, USER_KEY, clearSession, getRefreshToken } from "../api/client";
import { authApi } from "../api/endpoints";
import type { User } from "../types";

interface AuthState {
  user: User | null;
  loginSuccess: (accessToken: string, refreshToken: string, user: User) => void;
  logout: () => void;
}

const AuthContext = createContext<AuthState | null>(null);

export function readStoredUser(): User | null {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as User) : null;
  } catch {
    return null;
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(() => readStoredUser());

  const loginSuccess = useCallback((accessToken: string, refreshToken: string, nextUser: User) => {
    localStorage.setItem(TOKEN_KEY, accessToken);
    localStorage.setItem(REFRESH_TOKEN_KEY, refreshToken);
    localStorage.setItem(USER_KEY, JSON.stringify(nextUser));
    setUser(nextUser);
  }, []);

  const logout = useCallback(() => {
    // إبطال رمز التحديث على الخادم أولًا حتى لا يبقى صالحًا بعد الخروج
    const refreshToken = getRefreshToken();
    if (refreshToken) {
      void authApi.logout(refreshToken).catch(() => undefined);
    }
    clearSession();
    setUser(null);
  }, []);

  const value = useMemo(
    () => ({ user, loginSuccess, logout }),
    [user, loginSuccess, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth يجب استخدامه داخل AuthProvider");
  return ctx;
}
