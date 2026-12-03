/** لوحة التحكم: ملخص اليوم + اتجاه المبيعات الشهري. */
import { useQuery } from "@tanstack/react-query";
import { dashboardApi } from "../api/endpoints";
import { ErrorState, Loading, Table } from "../components/ui";
import { formatDate, formatMoney, formatNumber, formatYearMonth } from "../utils/format";
import type { MonthlyTrendPoint } from "../types";

export default function Dashboard() {
  const summary = useQuery({ queryKey: ["dashboard-summary"], queryFn: dashboardApi.summary });
  const trend = useQuery({ queryKey: ["monthly-trend"], queryFn: () => dashboardApi.monthlyTrend(6) });

  if (summary.isLoading || trend.isLoading) return <Loading />;
  if (summary.isError) {
    return <ErrorState message={summary.error.message} onRetry={() => void summary.refetch()} />;
  }
  if (trend.isError) {
    return <ErrorState message={trend.error.message} onRetry={() => void trend.refetch()} />;
  }

  const data = summary.data!;
  const monthSales = data.month_sales;

  return (
    <div>
      <div className="page-title">
        <h2>📊 لوحة التحكم</h2>
        <span className="badge">تاريخ اليوم: {formatDate(data.date)}</span>
      </div>

      <div className="kpi-grid">
        <div className="kpi">
          <div className="kpi-label">مبيعات الشهر</div>
          <div className="kpi-value">{formatMoney(monthSales.total_sales)}</div>
          <div className="kpi-note">{formatNumber(monthSales.invoice_count)} فاتورة مُرحَّلة</div>
        </div>
        <div className="kpi">
          <div className="kpi-label">الربح الإجمالي للشهر</div>
          <div className="kpi-value">{formatMoney(monthSales.gross_profit)}</div>
          <div className="kpi-note">بعد تكلفة البضاعة المباعة والمرتجعات</div>
        </div>
        <div className="kpi">
          <div className="kpi-label">رصيد النقدية (صندوق + بنك)</div>
          <div className="kpi-value">{formatMoney(data.cash_balance)}</div>
        </div>
        <div className="kpi">
          <div className="kpi-label">ميزان المراجعة</div>
          <div className="kpi-value">{data.trial_balance_balanced ? "متوازن ✅" : "غير متوازن ⚠️"}</div>
        </div>
      </div>

      <div className="dash-grid">
        <div className="card">
          <h3>اتجاه المبيعات الشهري (آخر 6 أشهر)</h3>
          {trend.data && trend.data.length > 0 ? (
            <Table<MonthlyTrendPoint>
              rows={trend.data}
              rowKey={(row) => row.month}
              columns={[
                { key: "month", header: "الشهر", render: (row) => formatYearMonth(row.month) },
                { key: "sales", header: "المبيعات", render: (row) => formatMoney(row.total_sales) },
                { key: "profit", header: "الربح الإجمالي", render: (row) => formatMoney(row.gross_profit) },
                {
                  key: "bar",
                  header: "",
                  render: (row) => {
                    const max = Math.max(...trend.data!.map((point) => Number(point.total_sales)), 1);
                    return (
                      <div className="trend-bar" style={{ width: `${Math.max(4, (Number(row.total_sales) / max) * 100)}%` }} />
                    );
                  },
                },
              ]}
            />
          ) : (
            <p className="trend-label">لا توجد مبيعات مسجلة بعد</p>
          )}
        </div>

        <div className="card">
          <h3>أصناف على وشك النفاد (5 أو أقل)</h3>
          {data.low_stock.length > 0 ? (
            <ul style={{ margin: 0, paddingRight: 18, lineHeight: 2 }}>
              {data.low_stock.map((item) => (
                <li key={item.sku}>
                  {item.name} <span className="badge">{formatNumber(item.quantity)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="trend-label">لا توجد أصناف منخفضة المخزون 👍</p>
          )}
        </div>
      </div>

    </div>
  );
}
