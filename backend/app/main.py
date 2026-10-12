"""FastAPI inventory MVP. All stock decisions use the actual persisted inventory.

Run from backend/: python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
"""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal
import os
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator
from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker
from app.database import build_engine, initialization_transaction
from app.models import Activity, AppSetting, Base, Product


MAX_QUANTITY = 1_000_000
MAX_PRICE = Decimal("10000000.00")
StockNumber = Annotated[StrictInt, Field(ge=0, le=MAX_QUANTITY)]
Money = Annotated[Decimal, Field(ge=0, le=MAX_PRICE, max_digits=10, decimal_places=2)]
StockStatus = Literal["LOW STOCK", "SUFFICIENT STOCK"]
Severity = Literal["critical", "warning", "healthy"]


class ProductFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("name", check_fields=False)
    @classmethod
    def clean_name(cls, value):
        if value is not None and (not value.strip() or any(ord(c) < 32 for c in value)):
            raise ValueError("Product name must contain visible text without control characters")
        return value

    @field_validator("price", mode="before", check_fields=False)
    @classmethod
    def price_is_not_boolean(cls, value):
        if isinstance(value, bool):
            raise ValueError("Price must be a finite amount in rupees")
        return value


class ProductCreate(ProductFields):
    name: str = Field(min_length=1, max_length=120)
    price: Money
    quantity: StockNumber
    min_threshold: StockNumber = 10


class ProductUpdate(ProductFields):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    price: Money | None = None
    quantity: StockNumber | None = None
    min_threshold: StockNumber | None = None


class RestockInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: Annotated[StrictInt, Field(gt=0, le=MAX_QUANTITY)]


class ProductResponse(BaseModel):
    id: int
    name: str
    price: float
    quantity: int
    min_threshold: int
    status: StockStatus
    restock_quantity: int
    severity: Severity
    inventory_value: float


class SummaryResponse(BaseModel):
    total_products: int
    total_units: int
    low_stock_count: int
    healthy_count: int
    inventory_value: float


class ActivityResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    product_id: int | None
    product_name: str
    action: str
    details: str
    created_at: str
    before: dict | None
    after: dict | None


class SaleInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: Annotated[StrictInt, Field(gt=0)]
    quantity: StockNumber


class SimulationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sales: list[SaleInput] = Field(max_length=1000)


class ProjectedProduct(ProductResponse):
    projected_quantity: int
    projected_status: StockStatus
    projected_restock_quantity: int
    projected_severity: Severity
    sales_quantity: int
    unmet_demand: int


class SimulationResponse(BaseModel):
    simulation: bool = True
    products: list[ProjectedProduct]
    low_stock_count: int
    total_remaining_units: int


def detect_low_stock(quantity: int, min_threshold: int) -> StockStatus:
    """A quantity equal to its minimum threshold is sufficient stock."""
    return "LOW STOCK" if quantity < min_threshold else "SUFFICIENT STOCK"


def stock_severity(quantity: int, min_threshold: int) -> Severity:
    # Zero available units are critical even if the admin disables alerts with 0.
    if quantity == 0:
        return "critical"
    return "warning" if quantity < min_threshold else "healthy"


def serialize_product(product: Product, *, quantity: int | None = None) -> dict:
    # An atomic restock can reconstruct its prior snapshot from the returned row.
    quantity = product.quantity if quantity is None else quantity
    return {
        "id": product.id,
        "name": product.name,
        "price": product.price_cents / 100,
        "quantity": quantity,
        "min_threshold": product.min_threshold,
        "status": detect_low_stock(quantity, product.min_threshold),
        "restock_quantity": max(0, product.min_threshold - quantity),
        "severity": stock_severity(quantity, product.min_threshold),
        "inventory_value": (product.price_cents * quantity) / 100,
    }


def record_activity(session: Session, product: Product, action: str, details: str,
                    before: dict | None = None, after: dict | None = None) -> None:
    session.add(Activity(
        product_id=product.id, product_name=product.name, action=action, details=details,
        created_at=datetime.now(timezone.utc).isoformat(), before=before, after=after,
    ))


DEMO_PRODUCTS = [
    ("Wireless Mouse", 59900, 25, 10),
    ("Keyboard", 99900, 5, 10),
    ("Headphones", 149900, 18, 10),
    ("USB Cable", 19900, 3, 10),
    ("Laptop Stand", 89900, 12, 10),
]


def initialize_database(engine, session_factory) -> None:
    with initialization_transaction(engine) as connection:
        Base.metadata.create_all(connection)
        # Bind the session to this connection so schema creation, the PostgreSQL
        # advisory lock, seed rows and the marker share one outer transaction.
        with session_factory(bind=connection) as session, session.begin():
            # A persistent marker ensures deliberately empty inventories stay empty.
            if session.get(AppSetting, "demo_seed_v1") is None:
                for name, price_cents, quantity, threshold in DEMO_PRODUCTS:
                    product = Product(name=name, price_cents=price_cents,
                                      quantity=quantity, min_threshold=threshold)
                    session.add(product)
                    session.flush()
                    record_activity(session, product, "seeded", "Demo inventory initialized",
                                    after=serialize_product(product))
                session.add(AppSetting(key="demo_seed_v1", value="complete"))


def create_app(database_url: str | None = None, *, blob_store=None) -> FastAPI:
    """Create an independently testable app; each restart reconnects to the same DB."""
    blob_mode = blob_store is not None or (
        database_url is None and os.getenv("INVENTORY_STORAGE") == "vercel_blob"
    )
    if blob_mode and database_url is not None:
        raise ValueError("Choose either a database URL or Blob snapshot storage")
    if blob_mode:
        from app.blob_transport import VercelBlobStore
        blob_store = blob_store if blob_store is not None else VercelBlobStore.from_env()
        engine = None
        session_factory = None
    else:
        engine = build_engine(database_url)
        session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if engine is not None:
            initialize_database(engine, session_factory)
        yield
        if engine is not None:
            engine.dispose()

    api = FastAPI(title="Smart Store Optimizer API", version="1.0.0", lifespan=lifespan)
    api.state.engine = engine
    api.state.storage = "vercel_blob" if blob_mode else "database"
    api.add_middleware(
        CORSMiddleware,
        allow_origins=os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(","),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    if blob_mode:
        from app.blob_inventory import BlobInventoryMiddleware
        api.add_middleware(BlobInventoryMiddleware, store=blob_store,
                           initialize=initialize_database)

    def get_session(request: Request):
        factory = session_factory if session_factory is not None else request.state.inventory_session_factory
        with factory() as session:
            yield session

    DBSession = Annotated[Session, Depends(get_session)]

    def find_product(product_id: int, session: Session) -> Product:
        product = session.get(Product, product_id)
        if product is None:
            raise HTTPException(status_code=404, detail="Product not found")
        return product

    @api.get("/api/health")
    def health(session: DBSession):
        session.execute(select(AppSetting).limit(1))
        return {"status": "ok", "database": "connected", "version": "1.0.0"}

    @api.get("/api/products", response_model=list[ProductResponse])
    def list_products(session: DBSession):
        return [serialize_product(p) for p in session.scalars(select(Product).order_by(Product.id))]

    @api.get("/api/low-stock", response_model=list[ProductResponse])
    def low_stock(session: DBSession):
        products = session.scalars(select(Product).where(Product.quantity < Product.min_threshold).order_by(Product.quantity, Product.id))
        return [serialize_product(p) for p in products]

    @api.post("/api/products", response_model=ProductResponse, status_code=status.HTTP_201_CREATED)
    def add_product(body: ProductCreate, session: DBSession):
        product = Product(name=body.name, price_cents=int(body.price * 100),
                          quantity=body.quantity, min_threshold=body.min_threshold)
        session.add(product)
        session.flush()
        result = serialize_product(product)
        record_activity(session, product, "created", f"Added {product.quantity} inventory units", after=result)
        session.commit()
        return result

    @api.patch("/api/products/{product_id}", response_model=ProductResponse)
    def update_product(product_id: int, body: ProductUpdate, session: DBSession):
        changes = body.model_dump(exclude_unset=True)
        if not changes:
            raise HTTPException(status_code=422, detail="Provide at least one product field to update")
        if any(value is None for value in changes.values()):
            raise HTTPException(status_code=422, detail="Product fields cannot be null")
        product = find_product(product_id, session)
        before = serialize_product(product)
        for field, value in changes.items():
            setattr(product, "price_cents" if field == "price" else field,
                    int(value * 100) if field == "price" else value)
        after = serialize_product(product)
        if before != after:
            labels = {"name": "Name", "price": "Price", "quantity": "Stock", "min_threshold": "Threshold"}
            parts = [f"{labels[key]}: {before[key]} → {after[key]}"
                     for key in changes if before[key] != after[key]]
            record_activity(session, product, "updated", "; ".join(parts), before=before, after=after)
            session.commit()
        return after

    @api.delete("/api/products/{product_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_product(product_id: int, session: DBSession):
        product = find_product(product_id, session)
        record_activity(session, product, "deleted", "Product removed from inventory", before=serialize_product(product))
        session.delete(product)
        session.commit()
        return Response(status_code=204)

    @api.post("/api/products/{product_id}/restock", response_model=ProductResponse)
    def restock_product(product_id: int, body: RestockInput, session: DBSession):
        # Increment inside the database so simultaneous deliveries cannot overwrite
        # each other. The same statement enforces the maximum at the write boundary.
        product = session.scalar(
            update(Product)
            .where(Product.id == product_id,
                   Product.quantity <= MAX_QUANTITY - body.quantity)
            .values(quantity=Product.quantity + body.quantity)
            .returning(Product)
        )
        if product is None:
            find_product(product_id, session)
            raise HTTPException(status_code=409, detail=f"Restock would exceed {MAX_QUANTITY:,} units")
        after = serialize_product(product)
        before = serialize_product(product, quantity=product.quantity - body.quantity)
        record_activity(
            session, product, "restocked",
            f"Received {body.quantity} units; stock: {before['quantity']} → {after['quantity']}",
            before=before, after=after,
        )
        session.commit()
        return after

    @api.get("/api/summary", response_model=SummaryResponse)
    def summary(session: DBSession):
        products = list(session.scalars(select(Product)))
        low_count = sum(p.quantity < p.min_threshold for p in products)
        return {
            "total_products": len(products), "total_units": sum(p.quantity for p in products),
            "low_stock_count": low_count, "healthy_count": len(products) - low_count,
            "inventory_value": sum(p.price_cents * p.quantity for p in products) / 100,
        }

    @api.get("/api/activity", response_model=list[ActivityResponse])
    def activity(session: DBSession, limit: int = Query(default=100, ge=1, le=200)):
        return list(session.scalars(select(Activity).order_by(Activity.id.desc()).limit(limit)))

    @api.post("/api/simulate", response_model=SimulationResponse)
    def simulate(body: SimulationInput, session: DBSession):
        products = list(session.scalars(select(Product).order_by(Product.id)))
        sales = {sale.product_id: sale.quantity for sale in body.sales}
        if len(sales) != len(body.sales):
            raise HTTPException(status_code=422, detail="Each product may appear only once in a simulation")
        unknown = sorted(set(sales) - {p.id for p in products})
        if unknown:
            raise HTTPException(status_code=404, detail=f"Unknown product IDs: {unknown}")
        projected = []
        for product in products:
            sold = sales.get(product.id, 0)
            remaining = max(0, product.quantity - sold)
            projected.append({
                **serialize_product(product),
                "projected_quantity": remaining,
                "projected_status": detect_low_stock(remaining, product.min_threshold),
                "projected_restock_quantity": max(0, product.min_threshold - remaining),
                "projected_severity": stock_severity(remaining, product.min_threshold),
                "sales_quantity": sold, "unmet_demand": max(0, sold - product.quantity),
            })
        # Deliberately no writes, commits, or activity entries: this is a what-if.
        return {
            "simulation": True, "products": projected,
            "low_stock_count": sum(p["projected_status"] == "LOW STOCK" for p in projected),
            "total_remaining_units": sum(p["projected_quantity"] for p in projected),
        }

    return api


app = create_app()
