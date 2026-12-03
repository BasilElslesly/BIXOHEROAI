"""retire legacy VAT accounts (tax removal cleanup)

Revision ID: 0005_retire_vat_accounts
Revises: 0004_remove_taxes
Create Date: 2026-11-23

قواعد بيانات أُنشئت قبل قرار إزالة الضرائب قد تحتفظ بحسابي 1302/2301.
لا نحذفهما إن كانت لهما حركات (تاريخ محاسبي)، بل نعطّلهما ونوضّح اسمهما.
"""

from __future__ import annotations

from alembic import op


revision = "0005_retire_vat_accounts"
down_revision = "0004_remove_taxes"
branch_labels = None
depends_on = None

_SUFFIX = " (مُلغى — إزالة الضرائب)"


def upgrade() -> None:
    op.execute(
        f"""
        UPDATE accounts
        SET is_active = false,
            is_postable = false,
            name = name || '{_SUFFIX}'
        WHERE code IN ('1302', '2301')
          AND name NOT LIKE '%{_SUFFIX.strip()}%'
        """
    )
    op.execute("DELETE FROM settings WHERE key LIKE 'account.vat_%'")


def downgrade() -> None:
    op.execute(
        f"""
        UPDATE accounts
        SET is_active = true,
            is_postable = true,
            name = replace(name, '{_SUFFIX}', '')
        WHERE code IN ('1302', '2301')
        """
    )
