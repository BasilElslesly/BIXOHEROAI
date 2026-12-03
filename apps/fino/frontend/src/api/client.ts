/**
 * طبقة الـAPI الموحّدة لـFINO.
 * - base URL من VITE_FINO_API_URL (افتراضي http://localhost:8001/api/v1)
 * - إضافة Authorization: Bearer من localStorage
 * - عند 401: محاولة تحديث التوكن مرة واحدة ثم إعادة الطلب؛ عند الفشل مسح التوكن والتحويل لصفحة الدخول
 * - استخراج رسالة الخطأ العربية من {detail}
 */

const BASE_URL: string =
  import.meta.env.VITE_FINO_API_URL ?? "http://localhost:8001/api/v1";

export const TOKEN_KEY = "fino_access_token";
export const REFRESH_TOKEN_KEY = "fino_refresh_token";
export const USER_KEY = "fino_user";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function getRefreshToken(): string | null {
  return localStorage.getItem(REFRESH_TOKEN_KEY);
}

export function clearSession(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(REFRESH_TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

export function redirectToLogin(): void {
  if (!window.location.hash.endsWith("#/login") && !window.location.pathname.endsWith("/login")) {
    window.location.assign("/login");
  }
}

/** استخراج رسالة الخطأ العربية من استجابة FastAPI (detail نصّي أو قائمة تحقق). */
async function extractError(response: Response): Promise<string> {
  let detail = "حدث خطأ غير متوقع";
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") {
      detail = body.detail;
    } else if (Array.isArray(body.detail)) {
      const parts = (body.detail as { msg?: string; loc?: unknown[] }[]).map(
        (item) => item.msg ?? JSON.stringify(item),
      );
      detail = parts.join("؛ ");
    } else if (body.detail != null) {
      detail = String(body.detail);
    }
  } catch {
    // استجابة بلا جسم JSON — نُبقي الرسالة الافتراضية
  }
  return detail;
}

interface ApiOptions extends Omit<RequestInit, "body"> {
  body?: unknown;
  query?: Record<string, string | number | boolean | undefined | null>;
}

function buildUrl(path: string, query?: ApiOptions["query"]): string {
  const url = new URL(BASE_URL.replace(/\/$/, "") + path);
  if (query) {
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== null && value !== "") {
        url.searchParams.set(key, String(value));
      }
    }
  }
  return url.toString();
}

async function rawRequest<T>(path: string, options: ApiOptions, retryOn401 = true): Promise<T> {
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");
  if (options.body !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  const token = getToken();
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const response = await fetch(buildUrl(path, options.query), {
    method: options.method ?? "GET",
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });

  if (response.ok) {
    if (response.status === 204) {
      return undefined as T;
    }
    return (await response.json()) as T;
  }

  // انتهاء صلاحية التوكن: تحديث مرة واحدة ثم إعادة المحاولة
  if (response.status === 401 && retryOn401 && getToken() && !path.startsWith("/auth/")) {
    const refreshed = await tryRefresh();
    if (refreshed) {
      return rawRequest<T>(path, options, false);
    }
    clearSession();
    redirectToLogin();
    throw new ApiError(401, "انتهت الجلسة، يرجى تسجيل الدخول من جديد");
  }

  throw new ApiError(response.status, await extractError(response));
}

async function tryRefresh(): Promise<boolean> {
  const refreshToken = getRefreshToken();
  if (!refreshToken) return false;
  try {
    const response = await fetch(buildUrl("/auth/refresh"), {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    if (!response.ok) return false;
    const data = (await response.json()) as {
      access_token: string;
      refresh_token: string;
    };
    localStorage.setItem(TOKEN_KEY, data.access_token);
    localStorage.setItem(REFRESH_TOKEN_KEY, data.refresh_token);
    return true;
  } catch {
    return false;
  }
}

export const api = {
  get<T>(path: string, query?: ApiOptions["query"], options?: Omit<ApiOptions, "query" | "method" | "body">) {
    return rawRequest<T>(path, { ...options, query });
  },
  post<T>(path: string, body?: unknown, options?: Omit<ApiOptions, "query" | "method" | "body">) {
    return rawRequest<T>(path, { ...options, method: "POST", body });
  },
  patch<T>(path: string, body?: unknown, options?: Omit<ApiOptions, "query" | "method" | "body">) {
    return rawRequest<T>(path, { ...options, method: "PATCH", body });
  },
};
