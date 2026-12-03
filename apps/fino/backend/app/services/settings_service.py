"""إعدادات النظام: mappings الحسابات الافتراضية المستخدمة في الترحيل الآلي."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.system import Setting

# مفاتيح الإعدادات التي تربط العمليات الآلية بحسابات محددة في دليل الحسابات
MAPPING_KEYS: tuple[str, ...] = (
    "account.cash",
    "account.bank",
    "account.receivable",
    "account.payable",
    "account.inventory",
    "account.cogs",
    "account.sales",
    "account.sales_returns",
    "account.purchase_expense",
)

DEFAULT_MAPPING: dict[str, str] = {
    "account.cash": "1101",
    "account.bank": "1102",
    "account.receivable": "1201",
    "account.payable": "2201",
    "account.inventory": "1301",
    "account.cogs": "5001",
    "account.sales": "4001",
    "account.sales_returns": "4002",
    "account.purchase_expense": "6001",
}


def get_mapping(db: Session) -> dict[str, str]:
    """قراءة خريطة الإعدادات مع القيم الافتراضية عند غياب أي مفتاح."""
    stored = {row.key: row.value for row in db.scalars(select(Setting)).all()}
    merged = dict(DEFAULT_MAPPING)
    for key, value in stored.items():
        if key in MAPPING_KEYS and value:
            merged[key] = value
    return merged


def set_mapping_value(db: Session, key: str, value: str) -> Setting:
    """تحديث قيمة إعداد (مع التحقق من المفتاح ووجود حساب صالح وقابل للترحيل)."""
    if key not in MAPPING_KEYS:
        raise ValueError(f"مفتاح إعداد غير معروف: {key}")
    from app.models.accounting import Account

    account = db.scalar(select(Account).where(Account.code == value))
    if account is None:
        raise ValueError(f"لا يوجد حساب بالرمز {value} في دليل الحسابات")
    if not account.is_postable:
        raise ValueError(f"الحساب {value} غير قابل للترحيل")
    if not account.is_active:
        raise ValueError(f"الحساب {value} غير نشط")
    row = db.scalar(select(Setting).where(Setting.key == key))
    if row is None:
        row = Setting(key=key, value=value)
        db.add(row)
    else:
        row.value = value
    return row


def ensure_defaults(db: Session) -> None:
    """تهيئة الإعدادات الافتراضية مرة واحدة."""
    existing = {row.key for row in db.scalars(select(Setting)).all()}
    created = False
    for key, value in DEFAULT_MAPPING.items():
        if key not in existing:
            db.add(Setting(key=key, value=value))
            created = True
    if created:
        db.commit()
