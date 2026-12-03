/** اختبار مكون Table: عرض الصفوف والأعمدة وحالة الفراغ. */
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Table } from "../components/ui";

interface Row {
  id: number;
  name: string;
  amount: string;
}

const rows: Row[] = [
  { id: 1, name: "سكر", amount: "100" },
  { id: 2, name: "شاي", amount: "250" },
];

describe("Table", () => {
  it("يعرض رؤوس الأعمدة وصفوف البيانات", () => {
    render(
      <Table<Row>
        rows={rows}
        rowKey={(row) => row.id}
        columns={[
          { key: "name", header: "الصنف", render: (row) => row.name },
          { key: "amount", header: "المبلغ", render: (row) => row.amount },
        ]}
      />,
    );
    expect(screen.getByText("الصنف")).toBeInTheDocument();
    expect(screen.getByText("المبلغ")).toBeInTheDocument();
    expect(screen.getByText("سكر")).toBeInTheDocument();
    expect(screen.getByText("شاي")).toBeInTheDocument();
    expect(screen.getByText("100")).toBeInTheDocument();
  });

  it("يعرض حالة الفراغ عند عدم وجود صفوف", () => {
    render(
      <Table<Row> rows={[]} rowKey={(row) => row.id} columns={[]} emptyMessage="لا توجد بيانات للعرض" />,
    );
    expect(screen.getByText("لا توجد بيانات للعرض")).toBeInTheDocument();
  });
});
