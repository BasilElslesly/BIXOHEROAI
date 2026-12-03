"""remove tax domain (no VAT / e-invoicing)

Revision ID: 0004_remove_taxes
Revises: 0003_advisory_domain
Create Date: 2026-11-20

قرار المالك: FINO لا يحتاج ضرائب ولا فاتورة إلكترونية. تُزال جداول/أعمدة الضريبة
كليًا حتى لا تبقى بيانات أو مسارات ميتة تُوهم بوجود التزام ضريبي.

هذه المراجعة تأتي بعد 0003_advisory_domain لتبقى سلسلة Alembic خطية بلا رؤوس متفرعة.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0004_remove_taxes"
down_revision = "0003_advisory_domain"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # فهارس/قيود FK على المنتجات
    with op.batch_alter_table("products") as batch:
        batch.drop_constraint("products_tax_id_fkey", type_="foreignkey")
        batch.drop_column("tax_id")
    op.drop_column("partners", "tax_number")
    op.drop_column("invoice_lines", "tax_rate")
    op.drop_column("invoice_lines", "tax_amount")
    op.drop_column("invoices", "tax_total")
    op.drop_table("taxes")

    # مفاتيح الإعدادات الضريبية لم تعد مستخدمة
    op.execute("DELETE FROM settings WHERE key LIKE 'account.vat_%'")


def downgrade() -> None:
    op.create_table(
        "taxes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=30), nullable=False, unique=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("rate", sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notes", sa.Text(), nullable=True),
    )
    with op.batch_alter_table("products") as batch:
        batch.add_column(sa.Column("tax_id", sa.Integer(), nullable=True))
        batch.create_foreign_key(
            "products_tax_id_fkey", "taxes", ["tax_id"], ["id"], ondelete="SET NULL"
        )
    op.add_column("partners", sa.Column("tax_number", sa.String(length=60), nullable=True))
    op.add_column(
        "invoice_lines",
        sa.Column("tax_rate", sa.Numeric(precision=6, scale=2), nullable=False, server_default="0"),
    )
    op.add_column(
        "invoice_lines",
        sa.Column("tax_amount", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0"),
    )
    op.add_column(
        "invoices",
        sa.Column("tax_total", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0"),
    )
