/** اختبارات نطاق الاستشارات في الواجهة: تعريف الأنواع وعقد المسارات. */
import { describe, expect, it } from "vitest";
import type { CouncilBrief, DecisionPack, TransmissionChain } from "../types";

describe("أنواع نطاق الاستشارات", () => {
  it("يحدد مواقف سلسلة الأثر الثلاثة", () => {
    const chain: TransmissionChain = {
      generated_at: "2026-11-20T00:00:00Z",
      signals_count: 2,
      positions: {
        global: { label: "الاقتصاد العالمي", score: "-0.5000", direction: "سلبي", weight: "1" },
        egypt: { label: "الاقتصاد المصري", score: "0.1000", direction: "محايد", weight: "1" },
        egx: { label: "البورصة المصرية", score: "0.2500", direction: "إيجابي", weight: "1" },
      },
      trail: [{ signal_code: "oil", scope: "egypt", direction: "negative", impact: "-0.2" }],
      note: "قراءة ماكرو",
    };
    expect(Object.keys(chain.positions)).toHaveLength(3);
    expect(chain.positions.egx.direction).toBe("إيجابي");
  });

  it("يحمل موجز المجلس مواقف الوكيلين والخلاف", () => {
    const brief: CouncilBrief = {
      id: 1,
      topic: "موضوع",
      cycle: "2026-11-20",
      status: "dissent",
      agreement_score: "0.4000",
      confidence: "0.7000",
      evidence_count: 3,
      rounds: 2,
      sira_summary: "أدلة",
      tiro_summary: "قراءة سوق",
      synthesis: "خلاف قائم",
      dissent: "tiro ينقض sira",
      created_at: null,
      expires_at: null,
      arguments: [
        {
          id: 1,
          round_no: 1,
          agent: "sira",
          stance: "support",
          claim: "حجة",
          evidence_url: null,
          evidence_source: "مصدر",
          evidence_date: null,
          confidence: "0.8000",
        },
      ],
    };
    expect(brief.status).toBe("dissent");
    expect(brief.arguments[0].agent).toBe("sira");
  });

  it("يلزم موافقة المالك في كل توصية", () => {
    const pack: DecisionPack = {
      generated_at: "2026-11-20T00:00:00Z",
      ledger_position: {
        cash_and_bank: "1000.00",
        receivables: "0.00",
        payables: "0.00",
        net_liquidity: "1000.00",
        account_balances: { "1101": "1000.00" },
        source: "دفتر FINO",
      },
      portfolio: null,
      macro_chain: {
        generated_at: "2026-11-20T00:00:00Z",
        signals_count: 0,
        positions: {},
        trail: [],
        note: "",
      },
      council_briefs: [],
      projects: [],
      open_theses: [],
      recommendation: {
        bias: "محايد",
        score: "0.0000",
        action: "بقاء على الحياد",
        requires_owner_approval: true,
        basis: "سلسلة الأثر",
      },
      execution_policy: "استشاري فقط",
    };
    expect(pack.recommendation.requires_owner_approval).toBe(true);
    expect(pack.execution_policy).toContain("استشاري");
  });
});
