"""advisory domain: signals, transmission links, council, theses, portfolios, projects.

Revision ID: 0003_advisory_domain
Revises: 0002_cash_flow_category
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_advisory_domain"
down_revision = "0002_cash_flow_category"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "macro_signals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=60), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("scope", sa.String(length=20), nullable=False),
        sa.Column("direction", sa.String(length=20), nullable=False),
        sa.Column("magnitude", sa.Numeric(6, 4), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column("horizon_days", sa.Integer(), nullable=False),
        sa.Column("source_name", sa.String(length=160), nullable=False),
        sa.Column("source_url", sa.String(length=500), nullable=True),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "observed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
    )
    op.create_index("ix_macro_signals_code", "macro_signals", ["code"], unique=True)
    op.create_index("ix_macro_signals_scope", "macro_signals", ["scope"])
    op.create_index("ix_macro_signals_observed_at", "macro_signals", ["observed_at"])

    op.create_table(
        "transmission_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("signal_id", sa.Integer(), nullable=False),
        sa.Column("to_scope", sa.String(length=20), nullable=False),
        sa.Column("channel", sa.String(length=120), nullable=False),
        sa.Column("direction", sa.String(length=20), nullable=False),
        sa.Column("elasticity", sa.Numeric(6, 4), nullable=False),
        sa.Column("lag_days", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["signal_id"], ["macro_signals.id"], ondelete="CASCADE"
        ),
    )
    op.create_index(
        "ix_transmission_links_to_scope", "transmission_links", ["to_scope"]
    )

    op.create_table(
        "council_briefs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("topic", sa.String(length=255), nullable=False),
        sa.Column("cycle", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("sira_summary", sa.Text(), nullable=True),
        sa.Column("tiro_summary", sa.Text(), nullable=True),
        sa.Column("synthesis", sa.Text(), nullable=True),
        sa.Column("dissent", sa.Text(), nullable=True),
        sa.Column("agreement_score", sa.Numeric(5, 4), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column("evidence_count", sa.Integer(), nullable=False),
        sa.Column("rounds", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(length=60), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_council_briefs_topic", "council_briefs", ["topic"])
    op.create_index("ix_council_briefs_cycle", "council_briefs", ["cycle"])
    op.create_index("ix_council_briefs_created_at", "council_briefs", ["created_at"])

    op.create_table(
        "council_arguments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("brief_id", sa.Integer(), nullable=False),
        sa.Column("round_no", sa.Integer(), nullable=False),
        sa.Column("agent", sa.String(length=30), nullable=False),
        sa.Column("stance", sa.String(length=20), nullable=False),
        sa.Column("claim", sa.Text(), nullable=False),
        sa.Column("evidence_url", sa.String(length=500), nullable=True),
        sa.Column("evidence_source", sa.String(length=160), nullable=True),
        sa.Column("evidence_date", sa.Date(), nullable=True),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column("rebuts_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["brief_id"], ["council_briefs.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["rebuts_id"], ["council_arguments.id"], ondelete="SET NULL"
        ),
    )
    op.create_index("ix_council_arguments_brief_id", "council_arguments", ["brief_id"])

    op.create_table(
        "advisory_theses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("scope", sa.String(length=40), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("risks", sa.Text(), nullable=True),
        sa.Column("allocation", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Numeric(5, 4), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("requires_owner_approval", sa.Boolean(), nullable=False),
        sa.Column("council_brief_id", sa.Integer(), nullable=True),
        sa.Column("created_by_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["council_brief_id"], ["council_briefs.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["created_by_id"], ["users.id"], ondelete="SET NULL"
        ),
    )
    op.create_index(
        "ix_advisory_theses_created_at", "advisory_theses", ["created_at"]
    )

    op.create_table(
        "portfolios",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("currency", sa.String(length=10), nullable=False),
        sa.Column("base_capital", sa.Numeric(18, 2), nullable=False),
        sa.Column("is_paper_only", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_portfolios_name", "portfolios", ["name"], unique=True)

    op.create_table(
        "portfolio_positions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("portfolio_id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(length=30), nullable=False),
        sa.Column("venue", sa.String(length=30), nullable=False),
        sa.Column("quantity", sa.Numeric(18, 6), nullable=False),
        sa.Column("average_cost", sa.Numeric(18, 4), nullable=False),
        sa.Column("last_price", sa.Numeric(18, 4), nullable=True),
        sa.Column("price_source", sa.String(length=160), nullable=True),
        sa.Column("price_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_stale_quote", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["portfolio_id"], ["portfolios.id"], ondelete="CASCADE"
        ),
    )
    op.create_index(
        "ix_portfolio_positions_portfolio_id", "portfolio_positions", ["portfolio_id"]
    )
    op.create_index("ix_portfolio_positions_symbol", "portfolio_positions", ["symbol"])

    op.create_table(
        "projects",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("budget", sa.Numeric(18, 2), nullable=False),
        sa.Column("funding_source", sa.String(length=120), nullable=True),
        sa.Column("target_return_pct", sa.Numeric(6, 3), nullable=True),
        sa.Column("expense_account_codes", sa.Text(), nullable=True),
        sa.Column("starts_on", sa.Date(), nullable=True),
        sa.Column("ends_on", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.create_index("ix_projects_code", "projects", ["code"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_projects_code", table_name="projects")
    op.drop_table("projects")
    op.drop_index("ix_portfolio_positions_symbol", table_name="portfolio_positions")
    op.drop_index("ix_portfolio_positions_portfolio_id", table_name="portfolio_positions")
    op.drop_table("portfolio_positions")
    op.drop_index("ix_portfolios_name", table_name="portfolios")
    op.drop_table("portfolios")
    op.drop_index("ix_advisory_theses_created_at", table_name="advisory_theses")
    op.drop_table("advisory_theses")
    op.drop_index("ix_council_arguments_brief_id", table_name="council_arguments")
    op.drop_table("council_arguments")
    op.drop_index("ix_council_briefs_created_at", table_name="council_briefs")
    op.drop_index("ix_council_briefs_cycle", table_name="council_briefs")
    op.drop_index("ix_council_briefs_topic", table_name="council_briefs")
    op.drop_table("council_briefs")
    op.drop_index("ix_transmission_links_to_scope", table_name="transmission_links")
    op.drop_table("transmission_links")
    op.drop_index("ix_macro_signals_observed_at", table_name="macro_signals")
    op.drop_index("ix_macro_signals_scope", table_name="macro_signals")
    op.drop_index("ix_macro_signals_code", table_name="macro_signals")
    op.drop_table("macro_signals")
