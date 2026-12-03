"""أدوات سطر الأوامر لإدارة FINO.

الاستخدام:
    python -m app.cli init-db
    python -m app.cli create-admin --username admin --password '...' --full-name '...'
    python -m app.cli create-user --username cashier --role cashier --password '...'
    python -m app.cli seed-demo
"""

from __future__ import annotations

import argparse
import getpass
import sys
from decimal import Decimal

from app.core.security import hash_password
from app.db.seed import seed_reference_data
from app.db.session import Base, SessionLocal, engine
from app.models.system import User, UserRole


def _init_db() -> None:
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        result = seed_reference_data(db)
    print(f"تمت تهيئة قاعدة البيانات: {result}")


def _create_user(
    username: str,
    role: str,
    password: str | None,
    full_name: str | None,
    email: str | None,
) -> None:
    if not password:
        password = getpass.getpass("كلمة المرور: ")
    if len(password) < 8:
        print("كلمة المرور يجب ألا تقل عن 8 أحرف", file=sys.stderr)
        raise SystemExit(1)
    hashed = hash_password(password)
    with SessionLocal() as db:
        if db.query(User).filter(User.username == username).first():
            print("اسم المستخدم موجود بالفعل", file=sys.stderr)
            raise SystemExit(1)
        user = User(
            username=username,
            full_name=full_name,
            email=email,
            role=UserRole(role),
            password_hash=hashed,
        )
        db.add(user)
        db.commit()
    print(f"تم إنشاء المستخدم {username} بدور {role}")


def _seed_demo() -> None:
    """بيانات تجريبية للاختبار اليدوي فقط — لا تُستخدم في الإنتاج."""
    from datetime import date, timedelta

    from app.models.party import Category, Partner, PartnerType, Product
    from app.services import inventory

    with SessionLocal() as db:
        seed_reference_data(db)
        if db.query(Partner).filter(Partner.code == "P-00001").first():
            print("البيانات التجريبية موجودة بالفعل")
            return
        customer = Partner(code="P-00001", name="عميل تجريبي", type=PartnerType.CUSTOMER)
        supplier = Partner(code="P-00002", name="مورد تجريبي", type=PartnerType.SUPPLIER)
        db.add_all([customer, supplier])
        db.flush()
        category = db.query(Category).filter(Category.name == "عام").first()
        product = Product(
            sku="DEMO-001",
            name="صنف تجريبي",
            unit="قطعة",
            category_id=category.id if category else None,
            sale_price=Decimal("150.00"),
            cost_price=Decimal("100.00"),
        )
        db.add(product)
        db.flush()
        inventory.receive(
            db,
            product,
            quantity=Decimal(10),
            unit_cost=Decimal("100.00"),
            move_date=date.today() - timedelta(days=1),
        )
        db.commit()
    print("تمت إضافة بيانات تجريبية (للاختبار اليدوي فقط)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fino", description="أدوات إدارة FINO")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init-db", help="إنشاء الجداول وبيانات التهيئة المرجعية")

    admin_parser = sub.add_parser("create-admin", help="إنشاء مستخدم مدير")
    admin_parser.add_argument("--username", required=True)
    admin_parser.add_argument("--password")
    admin_parser.add_argument("--full-name")
    admin_parser.add_argument("--email")

    user_parser = sub.add_parser("create-user", help="إنشاء مستخدم بدور محدد")
    user_parser.add_argument("--username", required=True)
    user_parser.add_argument("--role", default="viewer", choices=[r.value for r in UserRole])
    user_parser.add_argument("--password")
    user_parser.add_argument("--full-name")
    user_parser.add_argument("--email")

    sub.add_parser("seed-demo", help="بيانات تجريبية للاختبار اليدوي فقط")

    args = parser.parse_args(argv)

    if args.command == "init-db":
        _init_db()
    elif args.command == "create-admin":
        _create_user(args.username, UserRole.ADMIN.value, args.password, args.full_name, args.email)
    elif args.command == "create-user":
        _create_user(args.username, args.role, args.password, args.full_name, args.email)
    elif args.command == "seed-demo":
        _seed_demo()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
