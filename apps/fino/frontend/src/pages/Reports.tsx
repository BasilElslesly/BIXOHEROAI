/** صفحة التقارير: ميزان المراجعة، المركز المالي، قائمة الدخل، كشف الحساب، أعمار الذمم، تقييم المخزون، ملخص المبيعات. */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { accountsApi, reportsApi } from "../api/endpoints";
import type {
  AgingReport,
  BalanceSheet,
  GeneralLedger,
  IncomeStatement,
  InventoryValuation,
  TrialBalance,
} from "../types";
import { Button, ErrorState, Input, Loading, Select, Table } from "../components/ui";
import { formatDate, formatLabel, formatMoney, formatNumber } from "../utils/format";

type Tab =
  | "trial-balance"
  | "balance-sheet"
  | "income-statement"
  | "general-ledger"
  | "aging"
  | "inventory-valuation"
  | "sales-summary";

const TABS: { key: Tab; label: string }[] = [
  { key: "trial-balance", label: "ميزان المراجعة" },
  { key: "balance-sheet", label: "المركز المالي" },
  { key: "income-statement", label: "قائمة الدخل" },
  { key: "general-ledger", label: "كشف الحساب" },
  { key: "aging", label: "أعمار الذمم" },
  { key: "inventory-valuation", label: "تقييم المخزون" },
  { key: "sales-summary", label: "ملخص المبيعات" },
];

export default function Reports() {
  const [tab, setTab] = useState<Tab>("trial-balance");

  return (
    <div>
      <div className="page-title">
        <h2>📈 التقارير</h2>
      </div>
      <div className="toolbar">
        {TABS.map((item) => (
          <Button key={item.key} variant={tab === item.key ? "primary" : "secondary"} onClick={() => setTab(item.key)}>
            {item.label}
          </Button>
        ))}
      </div>
      <div className="card">
        {tab === "trial-balance" && <TrialBalanceTab />}
        {tab === "balance-sheet" && <BalanceSheetTab />}
        {tab === "income-statement" && <IncomeStatementTab />}
        {tab === "general-ledger" && <GeneralLedgerTab />}
        {tab === "aging" && <AgingTab />}
        {tab === "inventory-valuation" && <InventoryValuationTab />}
        {tab === "sales-summary" && <SalesSummaryTab />}
      </div>
    </div>
  );
}

// ————————————————— ميزان المراجعة —————————————————
function TrialBalanceTab() {
  const [asOf, setAsOf] = useState("");
  const report = useQuery({
    queryKey: ["trial-balance", asOf],
    queryFn: () => reportsApi.trialBalance(asOf || undefined),
  });

  if (report.isLoading) return <Loading />;
  if (report.isError) return <ErrorState message={report.error.message} onRetry={() => void report.refetch()} />;
  const data = report.data!;

  return (
    <>
      <div className="toolbar">
        <Input label="حتى تاريخ (اختياري)" type="date" value={asOf} onChange={setAsOf} />
      </div>
      <Table<TrialBalance["rows"][number]>
        rows={data.rows}
        rowKey={(row) => row.account_id}
        columns={[
          { key: "code", header: "الرمز", render: (row) => row.code },
          { key: "name", header: "الحساب", render: (row) => row.name },
          { key: "type", header: "النوع", render: (row) => formatLabel(row.type) },
          { key: "debit", header: "مدين", render: (row) => formatMoney(row.debit) },
          { key: "credit", header: "دائن", render: (row) => formatMoney(row.credit) },
          { key: "balance", header: "الرصيد", render: (row) => formatMoney(row.balance) },
        ]}
        emptyMessage="لا توجد أرصدة حتى هذا التاريخ"
      />
      <div style={{ marginTop: 12, lineHeight: 2 }}>
        <div>إجمالي المدين: <strong>{formatMoney(data.total_debit)}</strong> — إجمالي الدائن: <strong>{formatMoney(data.total_credit)}</strong></div>
        <div style={{ color: data.balanced ? "var(--success)" : "var(--danger)" }}>
          {data.balanced ? "الميزان متوازن ✅" : "الميزان غير متوازن ⚠️"}
        </div>
      </div>
    </>
  );
}

// ————————————————— المركز المالي —————————————————
function BalanceSheetTab() {
  const [asOf, setAsOf] = useState("");
  const report = useQuery({
    queryKey: ["balance-sheet", asOf],
    queryFn: () => reportsApi.balanceSheet(asOf || undefined),
  });

  if (report.isLoading) return <Loading />;
  if (report.isError) return <ErrorState message={report.error.message} onRetry={() => void report.refetch()} />;
  const data = report.data!;

  const section = (title: string, rows: BalanceSheet["assets"], total: string) => (
    <div className="card" style={{ marginBottom: 12 }}>
      <h3>{title}</h3>
      {rows.length > 0 ? (
        <Table<BalanceSheet["assets"][number]>
          rows={rows}
          rowKey={(row) => row.code}
          columns={[
            { key: "code", header: "الرمز", render: (row) => row.code },
            { key: "name", header: "الحساب", render: (row) => row.name },
            { key: "amount", header: "المبلغ", render: (row) => formatMoney(row.amount) },
          ]}
        />
      ) : (
        <p style={{ color: "var(--muted)" }}>لا توجد أرصدة في هذا القسم</p>
      )}
      <div style={{ marginTop: 8 }}><strong>الإجمالي: {formatMoney(total)}</strong></div>
    </div>
  );

  return (
    <>
      <div className="toolbar">
        <Input label="حتى تاريخ (اختياري)" type="date" value={asOf} onChange={setAsOf} />
      </div>
      {section("الأصول", data.assets, data.total_assets)}
      {section("الالتزامات", data.liabilities, data.total_liabilities)}
      {section("حقوق الملكية", data.equity, data.total_equity)}
      <div style={{ lineHeight: 2 }}>
        <div>صافي الدخل: <strong>{formatMoney(data.net_income)}</strong></div>
        <div>الالتزامات + حقوق الملكية: <strong>{formatMoney(data.total_liabilities_and_equity)}</strong></div>
        <div style={{ color: data.balanced ? "var(--success)" : "var(--danger)" }}>
          {data.balanced ? "الميزانية متوازنة ✅" : "الميزانية غير متوازنة ⚠️"}
        </div>
      </div>
    </>
  );
}

// ————————————————— قائمة الدخل —————————————————
function IncomeStatementTab() {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const report = useQuery({
    queryKey: ["income-statement", from, to],
    queryFn: () => reportsApi.incomeStatement(from || undefined, to || undefined),
  });

  if (report.isLoading) return <Loading />;
  if (report.isError) return <ErrorState message={report.error.message} onRetry={() => void report.refetch()} />;
  const data = report.data!;

  return (
    <>
      <div className="toolbar">
        <Input label="من تاريخ" type="date" value={from} onChange={setFrom} />
        <Input label="إلى تاريخ" type="date" value={to} onChange={setTo} />
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
        <div className="card">
          <h3>الإيرادات</h3>
          <Table<IncomeStatement["revenue"]["rows"][number]>
            rows={data.revenue.rows}
            rowKey={(row) => row.code}
            columns={[
              { key: "code", header: "الرمز", render: (row) => row.code },
              { key: "name", header: "الحساب", render: (row) => row.name },
              { key: "amount", header: "المبلغ", render: (row) => formatMoney(row.amount) },
            ]}
            emptyMessage="لا توجد إيرادات في الفترة"
          />
          <div style={{ marginTop: 8 }}><strong>صافي الإيرادات: {formatMoney(data.revenue.net_revenue)}</strong></div>
        </div>
        <div className="card">
          <h3>المصروفات</h3>
          <Table<IncomeStatement["expense"]["rows"][number]>
            rows={data.expense.rows}
            rowKey={(row) => row.code}
            columns={[
              { key: "code", header: "الرمز", render: (row) => row.code },
              { key: "name", header: "الحساب", render: (row) => row.name },
              { key: "amount", header: "المبلغ", render: (row) => formatMoney(row.amount) },
            ]}
            emptyMessage="لا توجد مصروفات في الفترة"
          />
          <div style={{ marginTop: 8 }}><strong>صافي المصروفات: {formatMoney(data.expense.net_expense)}</strong></div>
        </div>
      </div>
      <div style={{ marginTop: 12, fontSize: 16 }}>
        <strong>النتيجة الإجمالية: {formatMoney(data.gross_result)}</strong>
      </div>
    </>
  );
}

// ————————————————— كشف الحساب —————————————————
function GeneralLedgerTab() {
  const [accountId, setAccountId] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const accounts = useQuery({ queryKey: ["gl-accounts"], queryFn: () => accountsApi.list({}) });
  const report = useQuery({
    queryKey: ["general-ledger", accountId, from, to],
    queryFn: () => reportsApi.generalLedger(Number(accountId), from || undefined, to || undefined),
    enabled: accountId !== "",
  });

  return (
    <>
      <div className="toolbar">
        <Select
          label="الحساب"
          placeholder="اختر الحساب…"
          value={accountId}
          onChange={setAccountId}
          options={(accounts.data ?? []).map((account) => ({
            value: String(account.id),
            label: `${account.code} — ${account.name}`,
          }))}
        />
        <Input label="من تاريخ" type="date" value={from} onChange={setFrom} />
        <Input label="إلى تاريخ" type="date" value={to} onChange={setTo} />
      </div>
      {accounts.isLoading && <Loading />}
      {accounts.isError && <ErrorState message={accounts.error.message} onRetry={() => void accounts.refetch()} />}
      {accountId === "" && <p style={{ color: "var(--muted)" }}>اختر حسابًا لعرض كشف الحساب</p>}
      {report.isFetching && <Loading message="جارٍ جلب كشف الحساب…" />}
      {report.isError && <ErrorState message={report.error.message} onRetry={() => void report.refetch()} />}
      {report.data && accountId !== "" && !report.isFetching && <LedgerTable data={report.data} />}
    </>
  );
}

function LedgerTable({ data }: { data: GeneralLedger }) {
  return (
    <>
      <p style={{ color: "var(--muted)" }}>
        الحساب: <strong>{data.account.code} — {data.account.name}</strong>
      </p>
      <Table<GeneralLedger["rows"][number]>
        rows={data.rows}
        rowKey={(row, index) => `${row.journal_number}-${index}`}
        columns={[
          { key: "date", header: "التاريخ", render: (row) => formatDate(row.date) },
          { key: "journal", header: "القيد", render: (row) => row.journal_number },
          { key: "type", header: "النوع", render: (row) => formatLabel(row.journal_type) },
          { key: "desc", header: "البيان", render: (row) => row.description ?? "—" },
          { key: "debit", header: "مدين", render: (row) => formatMoney(row.debit) },
          { key: "credit", header: "دائن", render: (row) => formatMoney(row.credit) },
          { key: "balance", header: "الرصيد", render: (row) => formatMoney(row.balance) },
        ]}
        emptyMessage="لا توجد حركات على هذا الحساب في الفترة"
      />
      <div style={{ marginTop: 12, lineHeight: 2 }}>
        <div>إجمالي المدين: {formatMoney(data.total_debit)} — إجمالي الدائن: {formatMoney(data.total_credit)}</div>
        <div><strong>الرصيد الختامي: {formatMoney(data.closing_balance)}</strong></div>
      </div>
    </>
  );
}

// ————————————————— أعمار الذمم —————————————————
function AgingTab() {
  const [partyType, setPartyType] = useState<"customer" | "supplier">("customer");
  const report = useQuery({
    queryKey: ["aging", partyType],
    queryFn: () => reportsApi.aging(partyType),
  });

  if (report.isLoading) return <Loading />;
  if (report.isError) return <ErrorState message={report.error.message} onRetry={() => void report.refetch()} />;
  const data = report.data!;
  const bucketKeys = Object.keys(data.totals);

  return (
    <>
      <div className="toolbar">
        <Select
          label="نوع الطرف"
          value={partyType}
          onChange={(value) => setPartyType(value as "customer" | "supplier")}
          options={[
            { value: "customer", label: "العملاء (ذمم مدينة)" },
            { value: "supplier", label: "الموردون (ذمم دائنة)" },
          ]}
        />
      </div>
      <Table<AgingReport["rows"][number]>
        rows={data.rows}
        rowKey={(row) => row.partner_id}
        columns={[
          { key: "partner", header: "الطرف", render: (row) => row.partner_name },
          ...bucketKeys.map((key) => ({
            key,
            header: key,
            render: (row: AgingReport["rows"][number]) => formatMoney(row.buckets[key] ?? "0"),
          })),
          { key: "total", header: "الإجمالي", render: (row) => formatMoney(row.total) },
        ]}
        emptyMessage="لا توجد ذمم غير مسددة"
      />
      <div style={{ marginTop: 12 }}>
        <strong>الإجمالي العام: {formatMoney(data.grand_total)}</strong>
      </div>
    </>
  );
}

// ————————————————— تقييم المخزون —————————————————
function InventoryValuationTab() {
  const report = useQuery({ queryKey: ["inventory-valuation"], queryFn: reportsApi.inventoryValuation });

  if (report.isLoading) return <Loading />;
  if (report.isError) return <ErrorState message={report.error.message} onRetry={() => void report.refetch()} />;
  const data = report.data!;

  return (
    <>
      <Table<InventoryValuation["rows"][number]>
        rows={data.rows}
        rowKey={(row) => row.product_id}
        columns={[
          { key: "sku", header: "الرمز", render: (row) => row.sku },
          { key: "name", header: "الصنف", render: (row) => row.name },
          { key: "unit", header: "الوحدة", render: (row) => row.unit },
          { key: "qty", header: "الكمية", render: (row) => formatNumber(row.quantity) },
          { key: "cost", header: "متوسط التكلفة", render: (row) => formatMoney(row.average_cost) },
          { key: "value", header: "القيمة", render: (row) => formatMoney(row.value) },
        ]}
        emptyMessage="لا توجد أصناف مخزنية نشطة"
      />
      <div style={{ marginTop: 12, lineHeight: 2 }}>
        <div>إجمالي الكميات: <strong>{formatNumber(data.total_quantity)}</strong></div>
        <div>القيمة الإجمالية للمخزون: <strong>{formatMoney(data.total_value)}</strong></div>
      </div>
    </>
  );
}

// ————————————————— ملخص المبيعات —————————————————
function SalesSummaryTab() {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const report = useQuery({
    queryKey: ["sales-summary", from, to],
    queryFn: () => reportsApi.salesSummary(from || undefined, to || undefined),
  });

  if (report.isLoading) return <Loading />;
  if (report.isError) return <ErrorState message={report.error.message} onRetry={() => void report.refetch()} />;
  const data = report.data!;

  return (
    <>
      <div className="toolbar">
        <Input label="من تاريخ" type="date" value={from} onChange={setFrom} />
        <Input label="إلى تاريخ" type="date" value={to} onChange={setTo} />
      </div>
      <div className="kpi-grid">
        <div className="kpi">
          <div className="kpi-label">عدد الفواتير</div>
          <div className="kpi-value">{formatNumber(data.invoice_count)}</div>
        </div>
        <div className="kpi">
          <div className="kpi-label">إجمالي المبيعات</div>
          <div className="kpi-value">{formatMoney(data.total_sales)}</div>
        </div>
        <div className="kpi">
          <div className="kpi-label">المرتجعات</div>
          <div className="kpi-value">{formatMoney(data.total_returns)}</div>
        </div>
        <div className="kpi">
          <div className="kpi-label">تكلفة البضاعة المباعة</div>
          <div className="kpi-value">{formatMoney(data.cogs)}</div>
        </div>
        <div className="kpi">
          <div className="kpi-label">الربح الإجمالي</div>
          <div className="kpi-value">{formatMoney(data.gross_profit)}</div>
        </div>
      </div>
    </>
  );
}
