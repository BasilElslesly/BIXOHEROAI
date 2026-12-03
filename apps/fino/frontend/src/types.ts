/** الأنواع المشتركة للواجهة — مطابقة لمخططات Pydantic في الباك-إند. */

export type Role = "admin" | "accountant" | "cashier" | "viewer";

export interface User {
  id: number;
  username: string;
  full_name: string | null;
  email: string | null;
  role: Role;
  is_active: boolean;
  last_login_at: string | null;
}

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
  user: User;
}

export interface Account {
  id: number;
  code: string;
  name: string;
  name_en: string | null;
  type: "asset" | "liability" | "equity" | "revenue" | "expense";
  subtype: string | null;
  parent_id: number | null;
  is_postable: boolean;
  is_system: boolean;
  is_active: boolean;
  description: string | null;
}

export interface AccountTreeNode {
  id: number;
  code: string;
  name: string;
  type: Account["type"];
  is_postable: boolean;
  children: AccountTreeNode[];
}

export interface Partner {
  id: number;
  code: string;
  name: string;
  type: "customer" | "supplier" | "both";
  phone: string | null;
  email: string | null;
  address: string | null;
  credit_limit: string;
  is_active: boolean;
}

export interface Product {
  id: number;
  sku: string;
  name: string;
  name_en: string | null;
  unit: string;
  category_id: number | null;
  sale_price: string;
  cost_price: string;
  quantity: string;
  is_service: boolean;
  is_active: boolean;
}

/** الباك-إند يرجع الأصناف في POS مبسطة. */
export interface PosProduct {
  id: number;
  sku: string;
  name: string;
  unit: string;
  sale_price: string;
  quantity: string;
  is_service: boolean;
}

export interface InvoiceLine {
  id: number;
  product_id: number | null;
  description: string;
  quantity: string;
  unit_price: string;
  discount: string;
  line_total: string;
  unit_cost: string;
}

export type InvoiceType = "sales" | "purchase" | "sales_return" | "purchase_return";
export type InvoiceStatus = "draft" | "posted" | "cancelled";

export interface Invoice {
  id: number;
  number: string;
  type: InvoiceType;
  status: InvoiceStatus;
  partner_id: number | null;
  partner_name: string | null;
  invoice_date: string;
  due_date: string | null;
  reference: string | null;
  subtotal: string;
  discount_total: string;
  total: string;
  paid_total: string;
  notes: string | null;
  journal_id: number | null;
  created_at: string | null;
  posted_at: string | null;
  lines: InvoiceLine[];
}

export interface Payment {
  id: number;
  number: string;
  type: "receipt" | "payment";
  status: string;
  partner_id: number | null;
  invoice_id: number | null;
  account_id: number;
  payment_date: string;
  amount: string;
  method: PaymentMethod;
  reference: string | null;
  journal_id: number | null;
}

export type PaymentMethod = "cash" | "bank" | "card" | "transfer" | "check";

export interface JournalLine {
  id: number;
  line_no: number;
  account_id: number;
  partner_id: number | null;
  product_id: number | null;
  debit: string;
  credit: string;
  description: string | null;
}

export interface Journal {
  id: number;
  number: string;
  type: "opening" | "sales" | "purchase" | "cash" | "general" | "closing" | "adjustment";
  status: "draft" | "posted";
  entry_date: string;
  description: string | null;
  source: string;
  reference: string | null;
  is_reversal: boolean;
  posted_at: string | null;
  lines: JournalLine[];
}

export interface Period {
  id: number;
  code: string;
  name: string;
  start_date: string;
  end_date: string;
  status: "open" | "closed";
  closed_at: string | null;
}

export interface ProductMove {
  id: number;
  date: string;
  type: string;
  quantity: string;
  unit_cost: string;
  value: string;
  reference_type: string | null;
  reference_id: number | null;
}

export interface AuditLog {
  id: number;
  user_id: number | null;
  username: string | null;
  action: string;
  entity_type: string | null;
  entity_id: number | null;
  ip_address: string | null;
  details: unknown;
  created_at: string;
}

// ————— أشكال التقارير (كما ترجعها خدمات الباك-إند) —————
export interface TrialBalance {
  as_of: string;
  rows: { account_id: number; code: string; name: string; type: string; debit: string; credit: string; balance: string }[];
  total_debit: string;
  total_credit: string;
  balanced: boolean;
}

export interface BalanceSheet {
  as_of: string;
  assets: { code: string; name: string; amount: string }[];
  liabilities: { code: string; name: string; amount: string }[];
  equity: { code: string; name: string; amount: string }[];
  total_assets: string;
  total_liabilities: string;
  total_equity: string;
  total_liabilities_and_equity: string;
  balanced: boolean;
  net_income: string;
}

export interface IncomeStatement {
  revenue: { rows: { code: string; name: string; amount: string }[]; net_revenue: string };
  expense: { rows: { code: string; name: string; amount: string }[]; net_expense: string };
  gross_result: string;
}

export interface GeneralLedger {
  account: { id: number; code: string; name: string; type: string };
  rows: { date: string; journal_number: string; journal_type: string; description: string | null; debit: string; credit: string; balance: string }[];
  total_debit: string;
  total_credit: string;
  closing_balance: string;
}

export interface AgingReport {
  as_of: string;
  party_type: "customer" | "supplier";
  account_code: string | null;
  rows: { partner_id: number; partner_name: string; total: string; buckets: Record<string, string> }[];
  totals: Record<string, string>;
  grand_total: string;
}

export interface InventoryValuation {
  rows: { product_id: number; sku: string; name: string; unit: string; quantity: string; average_cost: string; value: string }[];
  total_value: string;
  total_quantity: string;
}

export interface SalesSummary {
  start: string | null;
  end: string | null;
  invoice_count: number;
  total_sales: string;
  total_returns: string;
  cogs: string;
  gross_profit: string;
}

export interface DashboardSummary {
  date: string;
  month_sales: SalesSummary;
  cash_balance: string;
  trial_balance_balanced: boolean;
  low_stock: { sku: string; name: string; quantity: string }[];
}

export interface MonthlyTrendPoint {
  month: string;
  total_sales: string;
  gross_profit: string;
}

export interface ZReport {
  date: string;
  invoice_count: number;
  total_sales: string;
  total_collected: string;
  by_method: Record<string, string>;
  gross_profit: string;
}

/* ————————————————— نطاق الاستشارات ————————————————— */

export interface MacroSignal {
  id: number;
  code: string;
  title: string;
  scope: "global" | "egypt" | "egx";
  direction: "positive" | "neutral" | "negative";
  magnitude: string;
  confidence: string;
  horizon_days: number;
  source_name: string;
  source_url: string | null;
  observed_at: string;
  is_active: boolean;
  notes: string | null;
}

export interface ChainPosition {
  label: string;
  score: string;
  direction: string;
  weight: string;
}

export interface TransmissionChain {
  generated_at: string;
  signals_count: number;
  positions: Record<string, ChainPosition>;
  trail: Record<string, string | null>[];
  note: string;
}

export interface CouncilArgument {
  id: number;
  round_no: number;
  agent: string;
  stance: "support" | "oppose" | "neutral";
  claim: string;
  evidence_url: string | null;
  evidence_source: string | null;
  evidence_date: string | null;
  confidence: string;
}

export interface CouncilBrief {
  id: number;
  topic: string;
  cycle: string;
  status: "draft" | "consensus" | "dissent" | "expired";
  agreement_score: string;
  confidence: string;
  evidence_count: number;
  rounds: number;
  sira_summary: string | null;
  tiro_summary: string | null;
  synthesis: string | null;
  dissent: string | null;
  created_at: string | null;
  expires_at: string | null;
  arguments: CouncilArgument[];
}

export interface LedgerPosition {
  cash_and_bank: string;
  receivables: string;
  payables: string;
  net_liquidity: string;
  account_balances: Record<string, string>;
  source: string;
}

export interface ValuationRow {
  symbol: string;
  venue: string;
  quantity: string;
  average_cost: string;
  last_price: string | null;
  price_source: string | null;
  price_at: string | null;
  price_age_hours: number | null;
  is_stale_quote: boolean;
  cost_value: string;
  market_value: string;
  unrealized_pnl: string;
}

export interface PortfolioValuation {
  portfolio: string;
  currency: string;
  base_capital: string;
  positions: ValuationRow[];
  allocation: { symbol: string; venue: string; weight_percent: string }[];
  total_cost: string;
  total_market_value: string;
  total_unrealized_pnl: string;
  stale_quotes: number;
  mode: string;
  note: string;
}

export interface DecisionPack {
  generated_at: string;
  ledger_position: LedgerPosition;
  portfolio: PortfolioValuation | null;
  macro_chain: TransmissionChain;
  council_briefs: {
    id: number;
    topic: string;
    cycle: string;
    status: string;
    agreement_score: string;
    confidence: string;
    rounds: number;
    synthesis: string | null;
    dissent: string | null;
    created_at: string | null;
    expires_at: string | null;
  }[];
  projects: {
    id: number;
    code: string;
    name: string;
    status: string;
    budget: string;
    funding_source: string | null;
  }[];
  open_theses: {
    id: number;
    title: string;
    scope: string;
    status: string;
    confidence: string;
    requires_owner_approval: boolean;
  }[];
  recommendation: {
    bias: string;
    score: string;
    action: string;
    requires_owner_approval: boolean;
    basis: string;
  };
  execution_policy: string;
}
