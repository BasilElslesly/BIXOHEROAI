"""مسارات دليل الحسابات والشركاء والتصنيفات والمنتجات."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select

from app.api.deps import (
    CurrentUser,
    DbSession,
    require_accountant,
    require_cashier,
)
from app.models.accounting import Account
from app.models.party import Category, Partner, PartnerType, Product
from app.schemas import (
    AccountCreate,
    AccountRead,
    AccountUpdate,
    CategoryCreate,
    CategoryRead,
    PartnerCreate,
    PartnerRead,
    PartnerUpdate,
    ProductCreate,
    ProductRead,
    ProductUpdate,
)
from app.services import audit

accounts_router = APIRouter(prefix="/accounts", tags=["دليل الحسابات"])
partners_router = APIRouter(prefix="/partners", tags=["العملاء والموردون"])
products_router = APIRouter(prefix="/products", tags=["المنتجات"])
categories_router = APIRouter(prefix="/categories", tags=["التصنيفات"])


# --------------------------------------------------------------- الحسابات
@accounts_router.get("", response_model=list[AccountRead])
def list_accounts(
    db: DbSession,
    _: CurrentUser,
    q: str | None = Query(default=None, description="بحث بالرمز أو الاسم"),
    account_type: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list[Account]:
    stmt = select(Account).order_by(Account.code)
    if q:
        pattern = f"%{q}%"
        stmt = stmt.where(or_(Account.code.ilike(pattern), Account.name.ilike(pattern)))
    if account_type:
        stmt = stmt.where(Account.type == account_type)
    if is_active is not None:
        stmt = stmt.where(Account.is_active.is_(is_active))
    stmt = stmt.offset(offset).limit(limit)
    return list(db.scalars(stmt).all())


@accounts_router.get("/tree", response_model=list[dict])
def account_tree(db: DbSession, _: CurrentUser) -> list[dict]:
    """دليل الحسابات كشجرة (parent/children)."""
    accounts = list(db.scalars(select(Account).order_by(Account.code)).all())
    lookup = {acc.id: acc for acc in accounts}
    children: dict[int | None, list[Account]] = {}
    for acc in accounts:
        children.setdefault(acc.parent_id, []).append(acc)

    def build(parent_id: int | None) -> list[dict]:
        nodes = []
        for acc in children.get(parent_id, []):
            nodes.append(
                {
                    "id": acc.id,
                    "code": acc.code,
                    "name": acc.name,
                    "type": acc.type.value,
                    "is_postable": acc.is_postable,
                    "children": build(acc.id),
                }
            )
        return nodes

    del lookup
    return build(None)


@accounts_router.get("/{account_id}", response_model=AccountRead)
def get_account(account_id: int, db: DbSession, _: CurrentUser) -> Account:
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="الحساب غير موجود")
    return account


@accounts_router.post("", response_model=AccountRead, status_code=status.HTTP_201_CREATED)
def create_account(
    payload: AccountCreate,
    db: DbSession,
    user=Depends(require_accountant),
) -> Account:
    if db.query(Account).filter(Account.code == payload.code).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="رمز الحساب مستخدم بالفعل")
    account = Account(**payload.model_dump())
    db.add(account)
    db.flush()
    audit.record(
        db,
        action="account.create",
        user_id=user.id,
        username=user.username,
        entity_type="account",
        entity_id=account.id,
        details={"code": account.code},
    )
    db.commit()
    db.refresh(account)
    return account


@accounts_router.patch("/{account_id}", response_model=AccountRead)
def update_account(
    account_id: int,
    payload: AccountUpdate,
    db: DbSession,
    user=Depends(require_accountant),
) -> Account:
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="الحساب غير موجود")
    if account.is_system and payload.is_postable is False:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="لا يمكن إلغاء قابلية ترحيل حساب نظامي",
        )
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(account, field, value)
    db.flush()
    audit.record(
        db,
        action="account.update",
        user_id=user.id,
        username=user.username,
        entity_type="account",
        entity_id=account.id,
    )
    db.commit()
    db.refresh(account)
    return account


# --------------------------------------------------------------- الشركاء
@partners_router.get("", response_model=list[PartnerRead])
def list_partners(
    db: DbSession,
    _: CurrentUser,
    q: str | None = Query(default=None),
    partner_type: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[Partner]:
    stmt = select(Partner).order_by(Partner.name)
    if q:
        pattern = f"%{q}%"
        stmt = stmt.where(
            or_(Partner.name.ilike(pattern), Partner.code.ilike(pattern), Partner.phone.ilike(pattern))
        )
    if partner_type:
        stmt = stmt.where(Partner.type.in_([partner_type, PartnerType.BOTH.value]))
    if is_active is not None:
        stmt = stmt.where(Partner.is_active.is_(is_active))
    stmt = stmt.offset(offset).limit(limit)
    return list(db.scalars(stmt).all())


@partners_router.get("/{partner_id}", response_model=PartnerRead)
def get_partner(partner_id: int, db: DbSession, _: CurrentUser) -> Partner:
    partner = db.get(Partner, partner_id)
    if partner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="العميل/المورد غير موجود")
    return partner


@partners_router.post("", response_model=PartnerRead, status_code=status.HTTP_201_CREATED)
def create_partner(
    payload: PartnerCreate,
    db: DbSession,
    user=Depends(require_cashier),
) -> Partner:
    count = db.scalar(select(func.count()).select_from(Partner)) or 0
    code = f"P-{count + 1:05d}"
    while db.query(Partner).filter(Partner.code == code).first():
        count += 1
        code = f"P-{count + 1:05d}"
    partner = Partner(code=code, **payload.model_dump())
    db.add(partner)
    db.flush()
    audit.record(
        db,
        action="partner.create",
        user_id=user.id,
        username=user.username,
        entity_type="partner",
        entity_id=partner.id,
        details={"name": partner.name, "type": partner.type.value},
    )
    db.commit()
    db.refresh(partner)
    return partner


@partners_router.patch("/{partner_id}", response_model=PartnerRead)
def update_partner(
    partner_id: int,
    payload: PartnerUpdate,
    db: DbSession,
    user=Depends(require_cashier),
) -> Partner:
    partner = db.get(Partner, partner_id)
    if partner is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="العميل/المورد غير موجود")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(partner, field, value)
    db.flush()
    audit.record(
        db,
        action="partner.update",
        user_id=user.id,
        username=user.username,
        entity_type="partner",
        entity_id=partner.id,
    )
    db.commit()
    db.refresh(partner)
    return partner


# -------------------------------------------------------------- التصنيفات
@categories_router.get("", response_model=list[CategoryRead])
def list_categories(
    db: DbSession,
    _: CurrentUser,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list[Category]:
    stmt = select(Category).order_by(Category.name).offset(offset).limit(limit)
    return list(db.scalars(stmt).all())


@categories_router.post("", response_model=CategoryRead, status_code=status.HTTP_201_CREATED)
def create_category(
    payload: CategoryCreate,
    db: DbSession,
    user=Depends(require_cashier),
) -> Category:
    if db.query(Category).filter(Category.name == payload.name).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="التصنيف موجود بالفعل")
    category = Category(**payload.model_dump())
    db.add(category)
    db.flush()
    audit.record(
        db,
        action="category.create",
        user_id=user.id,
        username=user.username,
        entity_type="category",
        entity_id=category.id,
    )
    db.commit()
    db.refresh(category)
    return category


# --------------------------------------------------------------- المنتجات
@products_router.get("", response_model=list[ProductRead])
def list_products(
    db: DbSession,
    _: CurrentUser,
    q: str | None = Query(default=None),
    category_id: int | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    low_stock: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> list[Product]:
    stmt = select(Product).order_by(Product.sku)
    if q:
        pattern = f"%{q}%"
        stmt = stmt.where(or_(Product.name.ilike(pattern), Product.sku.ilike(pattern)))
    if category_id is not None:
        stmt = stmt.where(Product.category_id == category_id)
    if is_active is not None:
        stmt = stmt.where(Product.is_active.is_(is_active))
    if low_stock:
        stmt = stmt.where(Product.quantity <= 5)
    stmt = stmt.offset(offset).limit(limit)
    return list(db.scalars(stmt).all())


@products_router.get("/{product_id}", response_model=ProductRead)
def get_product(product_id: int, db: DbSession, _: CurrentUser) -> Product:
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="الصنف غير موجود")
    return product


@products_router.post("", response_model=ProductRead, status_code=status.HTTP_201_CREATED)
def create_product(payload: ProductCreate, db: DbSession, user=Depends(require_cashier)) -> Product:
    if db.query(Product).filter(Product.sku == payload.sku).first():
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="رمز الصنف مستخدم بالفعل")
    product = Product(**payload.model_dump())
    db.add(product)
    db.flush()
    audit.record(
        db,
        action="product.create",
        user_id=user.id,
        username=user.username,
        entity_type="product",
        entity_id=product.id,
        details={"sku": product.sku},
    )
    db.commit()
    db.refresh(product)
    return product


@products_router.patch("/{product_id}", response_model=ProductRead)
def update_product(
    product_id: int,
    payload: ProductUpdate,
    db: DbSession,
    user=Depends(require_cashier),
) -> Product:
    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="الصنف غير موجود")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(product, field, value)
    db.flush()
    audit.record(
        db,
        action="product.update",
        user_id=user.id,
        username=user.username,
        entity_type="product",
        entity_id=product.id,
    )
    db.commit()
    db.refresh(product)
    return product


@products_router.get("/{product_id}/moves")
def product_moves(product_id: int, db: DbSession, _: CurrentUser) -> list[dict]:
    """سجل حركات الصنف."""
    from app.models.party import InventoryMove

    product = db.get(Product, product_id)
    if product is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="الصنف غير موجود")
    moves = db.scalars(
        select(InventoryMove)
        .where(InventoryMove.product_id == product_id)
        .order_by(InventoryMove.move_date, InventoryMove.id)
    ).all()
    return [
        {
            "id": move.id,
            "date": move.move_date,
            "type": move.move_type.value,
            "quantity": move.quantity,
            "unit_cost": move.unit_cost,
            "value": move.value,
            "reference_type": move.reference_type,
            "reference_id": move.reference_id,
        }
        for move in moves
    ]

