/** نقاط النهاية المكتوبة بشكل منظم فوق طبقة الـAPI الموحدة. */
import { api } from "./client";
import type {
  Account,
  AccountTreeNode,
  AgingReport,
  AuditLog,
  BalanceSheet,
  DashboardSummary,
  GeneralLedger,
  IncomeStatement,
  InventoryValuation,
  Invoice,
  Journal,
  MonthlyTrendPoint,
  Partner,
  Payment,
  PaymentMethod,
  Period,
  PosProduct,
  Product,
  ProductMove,
  SalesSummary,
  TokenPair,
  TrialBalance,
  User,
  ZReport,
  CouncilBrief,
  DecisionPack,
  MacroSignal,
  PortfolioValuation,
  TransmissionChain,
} from "../types";

export interface PosLineInput {
  product_id: number;
  quantity: string | number;
  unit_price?: string | number | null;
  discount?: string | number;
}

export interface PosTenderInput {
  account_id: number;
  method: PaymentMethod;
  amount: string | number;
  reference?: string | null;
}

export interface PosSaleInput {
  invoice_date?: string;
  partner_id?: number | null;
  lines: PosLineInput[];
  tenders: PosTenderInput[];
  notes?: string | null;
}

export interface InvoiceLineInput {
  product_id?: number | null;
  description: string;
  quantity: string | number;
  unit_price: string | number;
  discount?: string | number;
}

export interface InvoiceInput {
  type: Invoice["type"];
  partner_id?: number | null;
  invoice_date: string;
  due_date?: string | null;
  reference?: string | null;
  notes?: string | null;
  lines: InvoiceLineInput[];
  post_immediately: boolean;
}

export interface JournalLineInput {
  account_id: number;
  debit: string | number;
  credit: string | number;
  partner_id?: number | null;
  description?: string | null;
}

export interface JournalInput {
  entry_date: string;
  type: Journal["type"];
  description?: string | null;
  lines: JournalLineInput[];
}

// ————————————————— المصادقة —————————————————
export const authApi = {
  login: (username: string, password: string) =>
    api.post<TokenPair>("/auth/login", { username, password }),
  me: () => api.get<User>("/auth/me"),
  /** إبطال رمز التحديث على الخادم قبل مسح الجلسة محليًا (إلا في تعطل الشبكة). */
  logout: (refreshToken: string) =>
    api.post<void>("/auth/logout", { refresh_token: refreshToken }),
};

// ————————————————— لوحة التحكم والتقارير —————————————————
export const dashboardApi = {
  summary: () => api.get<DashboardSummary>("/dashboard/summary"),
  monthlyTrend: (months = 6) => api.get<MonthlyTrendPoint[]>("/reports/monthly-trend", { months }),
};

export const reportsApi = {
  trialBalance: (asOf?: string) => api.get<TrialBalance>("/reports/trial-balance", { as_of: asOf }),
  balanceSheet: (asOf?: string) => api.get<BalanceSheet>("/reports/balance-sheet", { as_of: asOf }),
  incomeStatement: (from?: string, to?: string) =>
    api.get<IncomeStatement>("/reports/income-statement", { date_from: from, date_to: to }),
  generalLedger: (accountId: number, from?: string, to?: string) =>
    api.get<GeneralLedger>("/reports/general-ledger", {
      account_id: accountId,
      date_from: from,
      date_to: to,
    }),
  aging: (partyType: "customer" | "supplier", asOf?: string) =>
    api.get<AgingReport>("/reports/aging", { party_type: partyType, as_of: asOf }),
  inventoryValuation: () => api.get<InventoryValuation>("/reports/inventory-valuation"),
  salesSummary: (from?: string, to?: string) =>
    api.get<SalesSummary>("/reports/sales-summary", { date_from: from, date_to: to }),
};

// ————————————————— نطاق الاستشارات —————————————————
export const advisoryApi = {
  decisionPack: (portfolio?: string) =>
    api.get<DecisionPack>("/advisory/decision-pack", portfolio ? { portfolio } : undefined),
  chain: () => api.get<TransmissionChain>("/advisory/transmission-chain"),
  signals: () => api.get<MacroSignal[]>("/advisory/signals"),
  councilBriefs: (limit = 10) => api.get<CouncilBrief[]>("/advisory/council-briefs", { limit }),
  portfolios: () => api.get<{ id: number; name: string; currency: string; base_capital: string }[]>("/advisory/portfolios"),
  valuation: (portfolioId: number) => api.get<PortfolioValuation>(`/advisory/portfolios/${portfolioId}/valuation`),
};

// ————————————————— نقطة البيع —————————————————
export const posApi = {
  products: (q?: string) => api.get<PosProduct[]>("/pos/products", { q }),
  createSale: (payload: PosSaleInput) => api.post<Invoice>("/pos/sales", payload),
  zReport: (date?: string) => api.get<ZReport>("/pos/z-report", { report_date: date }),
};

// ————————————————— المنتجات —————————————————
export const productsApi = {
  list: (params?: { q?: string; is_active?: boolean; low_stock?: boolean }) =>
    api.get<Product[]>("/products", params),
  create: (payload: Partial<Product> & { sku: string; name: string }) =>
    api.post<Product>("/products", payload),
  update: (id: number, payload: Partial<Product>) => api.patch<Product>(`/products/${id}`, payload),
  moves: (id: number) => api.get<ProductMove[]>(`/products/${id}/moves`),
};

// ————————————————— العملاء والموردون —————————————————
export const partnersApi = {
  list: (params?: { q?: string; partner_type?: string; is_active?: boolean }) =>
    api.get<Partner[]>("/partners", params),
  create: (payload: Partial<Partner> & { name: string }) => api.post<Partner>("/partners", payload),
  update: (id: number, payload: Partial<Partner>) => api.patch<Partner>(`/partners/${id}`, payload),
};

// ————————————————— الفواتير —————————————————
export const invoicesApi = {
  list: (params?: { invoice_type?: string; invoice_status?: string; partner_id?: number }) =>
    api.get<Invoice[]>("/invoices", params),
  get: (id: number) => api.get<Invoice>(`/invoices/${id}`),
  create: (payload: InvoiceInput) => api.post<Invoice>("/invoices", payload),
  post: (id: number) => api.post<Invoice>(`/invoices/${id}/post`),
  cancel: (id: number) => api.post<Invoice>(`/invoices/${id}/cancel`),
};

// ————————————————— المدفوعات —————————————————
export const paymentsApi = {
  list: (params?: { payment_type?: string; partner_id?: number }) =>
    api.get<Payment[]>("/payments", params),
  create: (payload: {
    type: "receipt" | "payment";
    partner_id?: number | null;
    invoice_id?: number | null;
    account_id: number;
    payment_date: string;
    amount: string | number;
    method: PaymentMethod;
    reference?: string | null;
    notes?: string | null;
  }) => api.post<Payment>("/payments", payload),
};

// ————————————————— القيود —————————————————
export const journalsApi = {
  list: (params?: { date_from?: string; date_to?: string; journal_type?: string; source?: string }) =>
    api.get<Journal[]>("/journals", params),
  get: (id: number) => api.get<Journal>(`/journals/${id}`),
  create: (payload: JournalInput) => api.post<Journal>("/journals", payload),
  reverse: (id: number) => api.post<Journal>(`/journals/${id}/reverse`),
};

// ————————————————— دليل الحسابات —————————————————
export const accountsApi = {
  list: (params?: { q?: string; account_type?: string; is_active?: boolean }) =>
    api.get<Account[]>("/accounts", params),
  tree: () => api.get<AccountTreeNode[]>("/accounts/tree"),
  create: (payload: {
    code: string;
    name: string;
    type: Account["type"];
    parent_id?: number | null;
    is_postable?: boolean;
    description?: string | null;
  }) => api.post<Account>("/accounts", payload),
  update: (id: number, payload: Partial<Account>) => api.patch<Account>(`/accounts/${id}`, payload),
};

// ————————————————— الفترات —————————————————
export const periodsApi = {
  list: () => api.get<Period[]>("/periods"),
  create: (payload: { code: string; name: string; start_date: string; end_date: string }) =>
    api.post<Period>("/periods", payload),
  close: (id: number) => api.post<Period>(`/periods/${id}/close`),
  reopen: (id: number) => api.post<Period>(`/periods/${id}/reopen`),
};

// ————————————————— الإدارة —————————————————
export const usersApi = {
  list: () => api.get<User[]>("/users"),
  create: (payload: {
    username: string;
    password: string;
    full_name?: string | null;
    email?: string | null;
    role: User["role"];
  }) => api.post<User>("/users", payload),
  update: (id: number, payload: { full_name?: string | null; email?: string | null; role?: User["role"]; is_active?: boolean; password?: string }) =>
    api.patch<User>(`/users/${id}`, payload),
};

export const auditApi = {
  list: (params?: { action?: string; user_id?: number; limit?: number }) =>
    api.get<AuditLog[]>("/audit-logs", params),
};
