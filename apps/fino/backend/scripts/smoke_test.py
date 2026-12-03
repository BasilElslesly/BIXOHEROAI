"""اختبار دخان شامل على قاعدة بيانات حقيقية (PostgreSQL).

الاستخدام:
    FINO_BASE_URL=http://127.0.0.1:8001 FINO_USERNAME=admin FINO_PASSWORD=... \
        python scripts/smoke_test.py

يفحص: المصادقة → دليل الحسابات → صنف → فاتورة شراء → فاتورة بيع → POS →
ميزان المراجعة → المركز المالي → قائمة الدخل → تقييم المخزون → Z-Report.
"""

from __future__ import annotations

import os
import sys
from datetime import date, datetime

import httpx

BASE_URL = os.getenv("FINO_BASE_URL", "http://127.0.0.1:8001")
API = f"{BASE_URL}/api/v1"
USERNAME = os.getenv("FINO_USERNAME", "admin")
PASSWORD = os.getenv("FINO_PASSWORD", "")

failures: list[str] = []


def check(label: str, condition: bool, detail: str = "") -> None:
    status = "OK " if condition else "FAIL"
    print(f"[{status}] {label}" + (f" — {detail}" if detail else ""))
    if not condition:
        failures.append(label)


def main() -> int:
    if not PASSWORD:
        print("FINO_PASSWORD مطلوب")
        return 2

    with httpx.Client(timeout=30.0) as client:
        login = client.post(f"{API}/auth/login", json={"username": USERNAME, "password": PASSWORD})
        check("تسجيل الدخول", login.status_code == 200, login.text[:200])
        if login.status_code != 200:
            return 1
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        accounts = client.get(f"{API}/accounts", headers=headers).json()
        codes = {row["code"]: row["id"] for row in accounts}
        check("دليل الحساباتSeed", "1101" in codes and "4001" in codes, f"{len(accounts)} حساب")

        sku = f"SMOKE-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        product = client.post(
            f"{API}/products",
            headers=headers,
            json={
                "sku": sku,
                "name": "صنف اختبار دخان",
                "sale_price": "150.00",
                "cost_price": "100.00",
            },
        )
        check("إنشاء صنف", product.status_code == 201, product.text[:200])
        product_id = product.json()["id"]

        purchase = client.post(
            f"{API}/invoices",
            headers=headers,
            json={
                "type": "purchase",
                "invoice_date": str(date.today()),
                "lines": [
                    {
                        "product_id": product_id,
                        "description": "توريد اختبار",
                        "quantity": "10",
                        "unit_price": "100.00",
                        "tax_rate": "0",
                    }
                ],
                "post_immediately": True,
            },
        )
        check("فاتورة شراء", purchase.status_code == 201, purchase.text[:200])

        sale = client.post(
            f"{API}/invoices",
            headers=headers,
            json={
                "type": "sales",
                "invoice_date": str(date.today()),
                "lines": [
                    {
                        "product_id": product_id,
                        "description": "بيع اختبار",
                        "quantity": "2",
                        "unit_price": "150.00",
                        "tax_rate": "14.00",
                    }
                ],
                "post_immediately": True,
            },
        )
        check("فاتورة بيع", sale.status_code == 201, sale.text[:200])
        if sale.status_code == 201:
            check("إجمالي الفاتورة", sale.json()["total"] == "342.00", sale.json()["total"])

        pos = client.post(
            f"{API}/pos/sales",
            headers=headers,
            json={
                "lines": [{"product_id": product_id, "quantity": "1"}],
                "tenders": [{"account_id": codes["1101"], "method": "cash", "amount": "171.00"}],
            },
        )
        check("عملية نقطة بيع", pos.status_code == 201, pos.text[:200])

        trial = client.get(f"{API}/reports/trial-balance", headers=headers).json()
        check("ميزان المراجعة متوازن", trial["balanced"] is True, str(trial.get("total_debit")))

        sheet = client.get(f"{API}/reports/balance-sheet", headers=headers).json()
        check("المركز المالي متوازن", sheet["balanced"] is True, str(sheet.get("total_assets")))

        income = client.get(
            f"{API}/reports/income-statement", headers=headers
        ).json()
        check(
            "قائمة الدخل بها إيراد",
            float(income["revenue"]["net_revenue"]) > 0,
            str(income["revenue"]["net_revenue"]),
        )

        stock = client.get(f"{API}/reports/inventory-valuation", headers=headers).json()
        check("تقييم المخزون", float(stock["total_value"]) > 0, str(stock["total_value"]))

        z = client.get(f"{API}/pos/z-report", headers=headers).json()
        check("تقرير اليوم", z["invoice_count"] >= 1, str(z["invoice_count"]))

        product_state = client.get(
            f"{API}/products/{product_id}", headers=headers
        ).json()
        check(
            "رصيد المخزون بعد البيع",
            float(product_state["quantity"]) == 7.0,
            str(product_state["quantity"]),
        )

    print()
    if failures:
        print(f"فشل {len(failures)} فحصًا: {failures}")
        return 1
    print("نجح كل فحوص الدخان")
    return 0


if __name__ == "__main__":
    sys.exit(main())
