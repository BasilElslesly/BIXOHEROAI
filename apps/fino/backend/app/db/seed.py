"""بيانات التهيئة: دليل الحسابات، الضرائب، التصنيفات، والإعدادات الافتراضية.

لا تُنشأ بيانات دخول افتراضية هنا — إنشاء المدير يتم عبر CLI أو متغيرات بيئة.
"""

from __future__ import annotations


from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.accounting import Account, AccountSubtype, AccountType
from app.models.party import Category
from app.services import settings_service

CHART_OF_ACCOUNTS: list[dict] = [
    # الأصول
    {"code": "1101", "name": "النقدية بالصندوق", "type": AccountType.ASSET, "subtype": AccountSubtype.CASH},
    {"code": "1102", "name": "البنك", "type": AccountType.ASSET, "subtype": AccountSubtype.BANK},
    {"code": "1201", "name": "ذمم العملاء", "type": AccountType.ASSET, "subtype": AccountSubtype.RECEIVABLE},
    {
        "code": "1301",
        "name": "المخزون",
        "type": AccountType.ASSET,
        "subtype": AccountSubtype.INVENTORY,
    },
    {
        "code": "1401",
        "name": "أصول ثابتة",
        "type": AccountType.ASSET,
        "subtype": AccountSubtype.FIXED_ASSET,
    },
    # الالتزامات
    {
        "code": "2201",
        "name": "ذمم الموردين",
        "type": AccountType.LIABILITY,
        "subtype": AccountSubtype.PAYABLE,
    },
    {
        "code": "2401",
        "name": "خصومات مستحقة",
        "type": AccountType.LIABILITY,
        "subtype": AccountSubtype.PREPAID,
    },
    # حقوق الملكية
    {"code": "3101", "name": "رأس المال", "type": AccountType.EQUITY, "subtype": AccountSubtype.EQUITY},
    {"code": "3201", "name": "مسحوبات المالك", "type": AccountType.EQUITY, "subtype": AccountSubtype.EQUITY},
    {"code": "3901", "name": "أرباح محتجزة", "type": AccountType.EQUITY, "subtype": AccountSubtype.EQUITY},
    # الإيرادات
    {
        "code": "4001",
        "name": "إيرادات المبيعات",
        "type": AccountType.REVENUE,
        "subtype": AccountSubtype.REVENUE,
    },
    {
        "code": "4002",
        "name": "مردودات المبيعات",
        "type": AccountType.REVENUE,
        "subtype": AccountSubtype.REVENUE,
    },
    {"code": "4101", "name": "إيرادات أخرى", "type": AccountType.REVENUE, "subtype": AccountSubtype.REVENUE},
    # المصروفات
    {
        "code": "5001",
        "name": "تكلفة البضاعة المباعة",
        "type": AccountType.EXPENSE,
        "subtype": AccountSubtype.COGS,
    },
    {
        "code": "6001",
        "name": "مصروفات تشغيلية",
        "type": AccountType.EXPENSE,
        "subtype": AccountSubtype.EXPENSE,
    },
    {
        "code": "6101",
        "name": "مصروفات إيجارات",
        "type": AccountType.EXPENSE,
        "subtype": AccountSubtype.EXPENSE,
    },
    {
        "code": "6201",
        "name": "مصروفات كهرباء ومياه",
        "type": AccountType.EXPENSE,
        "subtype": AccountSubtype.EXPENSE,
    },
    {
        "code": "6301",
        "name": "مصروفات مرتبات",
        "type": AccountType.EXPENSE,
        "subtype": AccountSubtype.EXPENSE,
    },
    {
        "code": "6901",
        "name": "مصروفات أخرى",
        "type": AccountType.EXPENSE,
        "subtype": AccountSubtype.EXPENSE,
    },
]

DEFAULT_CATEGORIES: list[str] = ["عام", "مواد غذائية", "مشروبات", "منظفات", "أدوات منزلية"]


def seed_reference_data(db: Session) -> dict[str, int]:
    """تهيئة البيانات المرجعية (دليل الحسابات، التصنيفات) إن لم تكن موجودة."""
    created_accounts = 0
    for account_data in CHART_OF_ACCOUNTS:
        exists = db.scalar(select(Account).where(Account.code == account_data["code"]))
        if exists is None:
            db.add(Account(is_system=True, is_postable=True, is_active=True, **account_data))
            created_accounts += 1

    created_categories = 0
    for name in DEFAULT_CATEGORIES:
        exists = db.scalar(select(Category).where(Category.name == name))
        if exists is None:
            db.add(Category(name=name))
            created_categories += 1

    db.commit()
    settings_service.ensure_defaults(db)
    return {
        "accounts": created_accounts,
        "categories": created_categories,
    }
