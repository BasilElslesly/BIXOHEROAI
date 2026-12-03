"""مخططات Pydantic (v2) لواجهة FINO."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.accounting import (
    AccountSubtype,
    AccountType,
    CashFlowCategory,
    JournalStatus,
    JournalType,
    PeriodStatus,
)
from app.models.advisory import (
    ProjectStatus,
    SignalDirection,
    SignalScope,
    Stance,
    ThesisStatus,
)
from app.models.party import (
    InvoiceStatus,
    InvoiceType,
    PartnerType,
    PaymentMethod,
    PaymentType,
)
from app.models.system import UserRole

Money = Decimal


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------ المصادقة
class LoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=80)
    password: str = Field(min_length=6, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserRead


class UserRead(ORMModel):
    id: int
    username: str
    full_name: str | None = None
    email: str | None = None
    role: UserRole
    is_active: bool
    last_login_at: datetime | None = None


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9_.-]+$")
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(max_length=160)
    email: str | None = Field(max_length=160)
    role: UserRole = UserRole.VIEWER


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=160)
    email: str | None = Field(default=None, max_length=160)
    role: UserRole | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


class PasswordReset(BaseModel):
    new_password: str = Field(min_length=8, max_length=128)


# ------------------------------------------------------------------ الحسابات
class AccountCreate(BaseModel):
    code: str = Field(min_length=1, max_length=50)
    name: str = Field(min_length=1, max_length=200)
    name_en: str | None = Field(default=None, max_length=200)
    type: AccountType
    subtype: AccountSubtype | None = None
    parent_id: int | None = None
    is_postable: bool = True
    description: str | None = None


class AccountUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    name_en: str | None = Field(default=None, max_length=200)
    subtype: AccountSubtype | None = None
    parent_id: int | None = None
    is_postable: bool | None = None
    is_active: bool | None = None
    description: str | None = None


class AccountRead(ORMModel):
    id: int
    code: str
    name: str
    name_en: str | None = None
    type: AccountType
    subtype: AccountSubtype | None = None
    parent_id: int | None = None
    is_postable: bool
    is_system: bool
    is_active: bool
    description: str | None = None


# ------------------------------------------------------------------ الشركاء
class PartnerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    type: PartnerType = PartnerType.CUSTOMER
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=120)
    address: str | None = None
    credit_limit: Money = Money("0.00")


class PartnerUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    type: PartnerType | None = None
    phone: str | None = Field(default=None, max_length=40)
    email: str | None = Field(default=None, max_length=120)
    address: str | None = None
    credit_limit: Money | None = None
    is_active: bool | None = None


class PartnerRead(ORMModel):
    id: int
    code: str
    name: str
    type: PartnerType
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    credit_limit: Money
    is_active: bool


# ------------------------------------------------------------------- المنتجات
class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    name_en: str | None = Field(default=None, max_length=120)


class CategoryRead(ORMModel):
    id: int
    name: str
    name_en: str | None = None
    parent_id: int | None = None
    is_active: bool


class ProductCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=200)
    name_en: str | None = Field(default=None, max_length=200)
    unit: str = Field(default="قطعة", max_length=20)
    category_id: int | None = None
    sale_price: Money = Money("0.00")
    cost_price: Money = Money("0.00")
    is_service: bool = False

    @field_validator("sale_price", "cost_price")
    @classmethod
    def non_negative(cls, value: Money) -> Money:
        if value < 0:
            raise ValueError("السعر لا يمكن أن يكون سالبًا")
        return value


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    name_en: str | None = Field(default=None, max_length=200)
    unit: str | None = Field(default=None, max_length=20)
    category_id: int | None = None
    sale_price: Money | None = None
    cost_price: Money | None = None
    is_service: bool | None = None
    is_active: bool | None = None


class ProductRead(ORMModel):
    id: int
    sku: str
    name: str
    name_en: str | None = None
    unit: str
    category_id: int | None = None
    sale_price: Money
    cost_price: Money
    quantity: Money
    is_service: bool
    is_active: bool


# ------------------------------------------------------------------ الفواتير
class InvoiceLineInput(BaseModel):
    product_id: int | None = None
    description: str = Field(min_length=1, max_length=300)
    quantity: Money = Field(gt=0)
    unit_price: Money = Field(ge=0)
    discount: Money = Money("0.00")

    @field_validator("discount")
    @classmethod
    def non_negative_discount(cls, value: Money) -> Money:
        if value < 0:
            raise ValueError("الخصم لا يمكن أن يكون سالبًا")
        return value


class InvoiceCreate(BaseModel):
    type: InvoiceType = InvoiceType.SALES
    partner_id: int | None = None
    invoice_date: date
    due_date: date | None = None
    reference: str | None = Field(default=None, max_length=80)
    notes: str | None = None
    lines: list[InvoiceLineInput] = Field(min_length=1)
    post_immediately: bool = False


class InvoiceLineRead(ORMModel):
    id: int
    product_id: int | None = None
    description: str
    quantity: Money
    unit_price: Money
    discount: Money
    line_total: Money
    unit_cost: Money


class InvoiceRead(ORMModel):
    id: int
    number: str
    type: InvoiceType
    status: InvoiceStatus
    partner_id: int | None = None
    partner_name: str | None = None
    invoice_date: date
    due_date: date | None = None
    reference: str | None = None
    subtotal: Money
    discount_total: Money
    total: Money
    paid_total: Money
    notes: str | None = None
    journal_id: int | None = None
    created_at: datetime | None = None
    posted_at: datetime | None = None
    lines: list[InvoiceLineRead] = Field(default_factory=list)


# ------------------------------------------------------------------ المدفوعات
class PaymentCreate(BaseModel):
    type: PaymentType = PaymentType.RECEIPT
    partner_id: int | None = None
    invoice_id: int | None = None
    account_id: int
    payment_date: date
    amount: Money = Field(gt=0)
    method: PaymentMethod = PaymentMethod.CASH
    reference: str | None = Field(default=None, max_length=120)
    notes: str | None = None


class PaymentRead(ORMModel):
    id: int
    number: str
    type: PaymentType
    status: str
    partner_id: int | None = None
    invoice_id: int | None = None
    account_id: int
    payment_date: date
    amount: Money
    method: PaymentMethod
    reference: str | None = None
    journal_id: int | None = None


# ------------------------------------------------------------------- القيود
class JournalLineInput(BaseModel):
    account_id: int
    debit: Money = Money("0.00")
    credit: Money = Money("0.00")
    partner_id: int | None = None
    product_id: int | None = None
    cash_flow_category: CashFlowCategory | None = None
    description: str | None = Field(default=None, max_length=300)


class JournalCreate(BaseModel):
    entry_date: date
    type: JournalType = JournalType.GENERAL
    description: str | None = None
    lines: list[JournalLineInput] = Field(min_length=2)


class JournalLineRead(ORMModel):
    id: int
    line_no: int
    account_id: int
    partner_id: int | None = None
    product_id: int | None = None
    debit: Money
    credit: Money
    cash_flow_category: CashFlowCategory | None = None
    description: str | None = None


class JournalRead(ORMModel):
    id: int
    number: str
    type: JournalType
    status: JournalStatus
    entry_date: date
    description: str | None = None
    source: str
    reference: str | None = None
    is_reversal: bool
    reverses_journal_id: int | None = None
    posted_at: datetime | None = None
    lines: list[JournalLineRead] = Field(default_factory=list)


# ------------------------------------------------------------------ الفترات
class PeriodCreate(BaseModel):
    code: str = Field(min_length=1, max_length=30)
    name: str = Field(min_length=1, max_length=120)
    start_date: date
    end_date: date


class PeriodRead(ORMModel):
    id: int
    code: str
    name: str
    start_date: date
    end_date: date
    status: PeriodStatus
    closed_at: datetime | None = None


# -------------------------------------------------------------------- التقارير
class Paginated(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[Any]


# ------------------------------------------------------- نطاق الاستشارات
class MacroSignalCreate(BaseModel):
    code: str = Field(min_length=2, max_length=60)
    title: str = Field(min_length=2, max_length=255)
    scope: SignalScope = SignalScope.GLOBAL
    direction: SignalDirection = SignalDirection.NEUTRAL
    magnitude: Decimal = Field(default=Decimal("0"), ge=0, le=1)
    confidence: Decimal = Field(default=Decimal("0"), ge=0, le=1)
    horizon_days: int = Field(default=30, ge=1, le=365)
    source_name: str = Field(min_length=2, max_length=160)
    source_url: str | None = Field(default=None, max_length=500)
    published_at: datetime | None = None
    notes: str | None = None

    @field_validator("magnitude", "confidence")
    @classmethod
    def _two_decimals(cls, value: Decimal) -> Decimal:
        return value.quantize(Decimal("0.0001"))


class MacroSignalRead(ORMModel):
    id: int
    code: str
    title: str
    scope: SignalScope
    direction: SignalDirection
    magnitude: Decimal
    confidence: Decimal
    horizon_days: int
    source_name: str
    source_url: str | None = None
    published_at: datetime | None = None
    observed_at: datetime
    is_active: bool
    notes: str | None = None


class TransmissionLinkCreate(BaseModel):
    signal_code: str
    to_scope: SignalScope
    channel: str = Field(min_length=2, max_length=120)
    direction: SignalDirection
    elasticity: Decimal = Field(default=Decimal("1"), ge=0, le=5)
    lag_days: int = Field(default=0, ge=0, le=365)
    note: str | None = None


class CouncilArgumentInput(BaseModel):
    round_no: int = Field(default=1, ge=1, le=20)
    agent: str = Field(min_length=2, max_length=30)
    stance: Stance = Stance.NEUTRAL
    claim: str = Field(min_length=2)
    confidence: Decimal = Field(default=Decimal("0.5"), ge=0, le=1)
    evidence: dict[str, Any] | None = None


class CouncilBriefIngest(BaseModel):
    topic: str = Field(min_length=2, max_length=255)
    cycle: str | None = Field(default=None, max_length=20)
    sira_summary: str | None = None
    tiro_summary: str | None = None
    synthesis: str | None = None
    dissent: str | None = None
    agreement_score: Decimal = Field(default=Decimal("0"), ge=0, le=1)
    confidence: Decimal = Field(default=Decimal("0"), ge=0, le=1)
    evidence_count: int = Field(default=0, ge=0, le=1000)
    rounds: int = Field(default=0, ge=0, le=20)
    source: str = Field(default="council", max_length=60)
    expires_at: datetime | None = None
    arguments: list[CouncilArgumentInput] = Field(default_factory=list)


class ThesisCreate(BaseModel):
    title: str = Field(min_length=2, max_length=255)
    scope: str = Field(default="portfolio", max_length=40)
    rationale: str = Field(min_length=5)
    risks: str | None = None
    allocation: dict[str, Any] | None = None
    confidence: Decimal = Field(default=Decimal("0"), ge=0, le=1)
    council_brief_id: int | None = None


class ThesisRead(ORMModel):
    id: int
    title: str
    scope: str
    rationale: str
    risks: str | None = None
    allocation: str | None = None
    confidence: Decimal
    status: ThesisStatus
    requires_owner_approval: bool
    council_brief_id: int | None = None
    created_at: datetime


class ThesisDecision(BaseModel):
    decision: ThesisStatus
    note: str | None = None


class PortfolioCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    currency: str = Field(default="EGP", min_length=3, max_length=10)
    base_capital: Decimal = Field(default=Decimal("0"), ge=0)
    notes: str | None = None


class PortfolioRead(ORMModel):
    id: int
    name: str
    currency: str
    base_capital: Decimal
    is_paper_only: bool
    notes: str | None = None


class PositionCreate(BaseModel):
    symbol: str = Field(min_length=1, max_length=30)
    venue: str = Field(default="egx", max_length=30)
    quantity: Decimal = Field(gt=0)
    average_cost: Decimal = Field(ge=0)
    last_price: Decimal | None = Field(default=None, ge=0)
    price_source: str | None = Field(default=None, max_length=160)
    price_at: datetime | None = None
    notes: str | None = None


class PositionUpdate(BaseModel):
    last_price: Decimal | None = Field(default=None, ge=0)
    price_source: str | None = Field(default=None, max_length=160)
    price_at: datetime | None = None
    average_cost: Decimal | None = Field(default=None, ge=0)
    quantity: Decimal | None = Field(default=None, gt=0)
    notes: str | None = None


class PositionRead(ORMModel):
    id: int
    portfolio_id: int
    symbol: str
    venue: str
    quantity: Decimal
    average_cost: Decimal
    last_price: Decimal | None = None
    price_source: str | None = None
    price_at: datetime | None = None
    is_stale_quote: bool
    notes: str | None = None


class ProjectCreate(BaseModel):
    code: str = Field(min_length=2, max_length=40)
    name: str = Field(min_length=2, max_length=255)
    status: ProjectStatus = ProjectStatus.PLANNED
    budget: Decimal = Field(default=Decimal("0"), ge=0)
    funding_source: str | None = Field(default=None, max_length=120)
    target_return_pct: Decimal | None = Field(default=None, ge=0, le=1000)
    expense_account_codes: list[str] = Field(default_factory=list)
    starts_on: date | None = None
    ends_on: date | None = None
    notes: str | None = None


class ProjectRead(ORMModel):
    id: int
    code: str
    name: str
    status: ProjectStatus
    budget: Decimal
    funding_source: str | None = None
    target_return_pct: Decimal | None = None
    expense_account_codes: str | None = None
    starts_on: date | None = None
    ends_on: date | None = None
    notes: str | None = None


TokenPair.model_rebuild()
