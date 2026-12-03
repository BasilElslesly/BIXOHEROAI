/** صفحة الاستشارات: موضع المال، سلسلة الأثر الاقتصادي، مجلس النقاش، وحزمة القرار. */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { advisoryApi } from "../api/endpoints";
import { Button, ErrorState, Loading } from "../components/ui";
import { formatMoney } from "../utils/format";

type Tab = "pack" | "chain" | "council";

const TABS: { key: Tab; label: string }[] = [
  { key: "pack", label: "حزمة القرار" },
  { key: "chain", label: "سلسلة الأثر الاقتصادي" },
  { key: "council", label: "مجلس SIRA وTIRO" },
];

export default function Advisory() {
  const [tab, setTab] = useState<Tab>("pack");

  return (
    <div>
      <div className="page-title">
        <h2>🧭 الاستشارات المالية والاستثمارية</h2>
      </div>
      <div className="toolbar">
        {TABS.map((item) => (
          <Button
            key={item.key}
            variant={tab === item.key ? "primary" : "secondary"}
            onClick={() => setTab(item.key)}
          >
            {item.label}
          </Button>
        ))}
      </div>
      <div className="card">
        {tab === "pack" && <DecisionPackTab />}
        {tab === "chain" && <ChainTab />}
        {tab === "council" && <CouncilTab />}
      </div>
    </div>
  );
}

function DecisionPackTab() {
  const pack = useQuery({ queryKey: ["advisory", "pack"], queryFn: () => advisoryApi.decisionPack() });

  if (pack.isLoading) return <Loading />;
  if (pack.isError) {
    return <ErrorState message={pack.error.message} onRetry={() => void pack.refetch()} />;
  }
  const data = pack.data!;
  const ledger = data.ledger_position;

  return (
    <div className="stack">
      <section>
        <h3>موضع المال (من الدفتر الفعلي)</h3>
        <div className="kpi-grid">
          <Metric label="نقدية وبنوك" value={formatMoney(ledger.cash_and_bank)} />
          <Metric label="ذمم مدينة" value={formatMoney(ledger.receivables)} />
          <Metric label="ذمم دائنة" value={formatMoney(ledger.payables)} />
          <Metric label="صافي السيولة" value={formatMoney(ledger.net_liquidity)} />
        </div>
        <p className="kpi-note">{ledger.source}</p>
      </section>

      <section>
        <h3>توصية الحزمة (لا تنفيذ)</h3>
        <div className="state">
          <strong>الموقف:</strong> {data.recommendation.bias} — {data.recommendation.action}
        </div>
        <p className="kpi-note">
          الأساس: {data.recommendation.basis} · كل توصية تحتاج موافقة المالك:{" "}
          {data.recommendation.requires_owner_approval ? "نعم" : "لا"}
        </p>
        <p className="kpi-note">{data.execution_policy}</p>
      </section>

      {data.portfolio && (
        <section>
          <h3>المحفظة الورقية — {data.portfolio.portfolio}</h3>
          <div className="kpi-grid">
            <Metric label="سعر التكلفة" value={formatMoney(data.portfolio.total_cost)} />
            <Metric label="قيمة السوق" value={formatMoney(data.portfolio.total_market_value)} />
            <Metric label="ربح/خسارة غير محققة" value={formatMoney(data.portfolio.total_unrealized_pnl)} />
            <Metric label="أسعار قديمة" value={String(data.portfolio.stale_quotes)} />
          </div>
          {data.portfolio.positions.length > 0 && (
            <ul className="plain-list">
              {data.portfolio.positions.map((row) => (
                <li key={row.symbol}>
                  <strong>{row.symbol}</strong> — التكلفة {formatMoney(row.cost_value)} · القيمة{" "}
                  {formatMoney(row.market_value)} · غير محقق {formatMoney(row.unrealized_pnl)}
                  {row.is_stale_quote && <span className="badge badge-postable"> سعر قديم</span>}
                  {row.price_source && <span className="kpi-note"> ({row.price_source})</span>}
                </li>
              ))}
            </ul>
          )}
          <p className="kpi-note">{data.portfolio.note}</p>
        </section>
      )}

      {data.projects.length > 0 && (
        <section>
          <h3>المشاريع</h3>
          <ul className="plain-list">
            {data.projects.map((project) => (
              <li key={project.id}>
                <strong>{project.name}</strong> ({project.code}) — {project.status} · الميزانية{" "}
                {formatMoney(project.budget)}
                {project.funding_source ? ` · التمويل: ${project.funding_source}` : ""}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function ChainTab() {
  const chain = useQuery({ queryKey: ["advisory", "chain"], queryFn: () => advisoryApi.chain() });

  if (chain.isLoading) return <Loading />;
  if (chain.isError) {
    return <ErrorState message={chain.error.message} onRetry={() => void chain.refetch()} />;
  }
  const data = chain.data!;

  return (
    <div className="stack">
      <div className="kpi-grid">
        {Object.entries(data.positions).map(([key, position]) => (
          <div className="kpi" key={key}>
            <div className="kpi-label">{position.label}</div>
            <div className="kpi-value">{position.direction}</div>
            <div className="kpi-note">الدرجة {position.score}</div>
          </div>
        ))}
      </div>
      <p className="kpi-note">
        عدد الإشارات النشطة: {data.signals_count} — {data.note}
      </p>
      {data.trail.length > 0 && (
        <ul className="plain-list">
          {data.trail.map((row, index) => (
            <li key={`${row.signal_code ?? ""}-${index}`}>
              <strong>{row.signal_code}</strong> → {row.scope} · {row.direction}
              {row.channel ? ` · قناة: ${row.channel}` : ""} · الأثر {row.impact}
              {row.note ? ` — ${row.note}` : ""}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function CouncilTab() {
  const briefs = useQuery({ queryKey: ["advisory", "council"], queryFn: () => advisoryApi.councilBriefs(10) });

  if (briefs.isLoading) return <Loading />;
  if (briefs.isError) {
    return <ErrorState message={briefs.error.message} onRetry={() => void briefs.refetch()} />;
  }
  const items = briefs.data ?? [];

  if (items.length === 0) {
    return <p className="kpi-note">لا توجد موجزات مجلس بعد. الموجزات تصل من محرك المجلس عند تشغيل جلسة.</p>;
  }

  return (
    <div className="stack">
      {items.map((brief) => (
        <section key={brief.id}>
          <h3>
            {brief.topic} <span className="badge">{brief.cycle}</span>{" "}
            <span className="badge badge-postable">
              {brief.status === "consensus" ? "توافق" : brief.status === "dissent" ? "خلاف" : "قيد النقاش"}
            </span>
          </h3>
          <p className="kpi-note">
            درجة التوافق {brief.agreement_score} · الأدلة {brief.evidence_count} · الجولات {brief.rounds}
          </p>
          {brief.synthesis && <p>{brief.synthesis}</p>}
          {brief.dissent && (
            <div className="state state-error">
              <strong>مواضع الخلاف:</strong>
              <pre className="plain-pre">{brief.dissent}</pre>
            </div>
          )}
          <details>
            <summary>عرض حجج الوكيلين</summary>
            <ul className="plain-list">
              {brief.arguments.map((argument) => (
                <li key={argument.id}>
                  <strong>{argument.agent}</strong> ({argument.stance}) — {argument.claim}
                  {argument.evidence_source ? ` [${argument.evidence_source}]` : ""}
                </li>
              ))}
            </ul>
          </details>
        </section>
      ))}
    </div>
  );
}

function Metric({ label, value }: { label: string; value: string }) {
  return (
    <div className="kpi">
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value}</div>
    </div>
  );
}
