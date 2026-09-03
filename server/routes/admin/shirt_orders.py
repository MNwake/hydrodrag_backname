import csv
import io

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core.models.event import Event
from core.models.paypal import PayPalCheckout
from core.models.racer import Racer
from core.models.shirt_order import SHIRT_SIZES, ShirtOrder
from core.services.paypal_checkout_reconciliation_service import (
    is_actionable_pending_checkout,
)
from core.services.shirt_checkout_service import ShirtCheckoutService
from core.services.shirt_order_service import summarize_shirt_orders
from utils.dependencies import require_admin_key, settings
from utils.paypal_service import PayPalService

router = APIRouter(
    prefix="/shirt-orders",
    tags=["Admin Shirt Orders"],
    dependencies=[Depends(require_admin_key)],
)


class ShirtOrderRead(BaseModel):
    id: str
    event_id: str | None = None
    event_name: str | None = None
    purchaser_name: str
    racer_id: str | None = None
    shirt_size: str
    quantity: int
    unit_price: float
    notes: str | None = None
    created_by: str | None = None
    created_at: str | None = None
    paypal_order_id: str | None = None


class ShirtPayPalCheckoutCreate(BaseModel):
    event_id: str | None = None
    purchaser_name: str = Field(min_length=1)
    shirt_size: str
    quantity: int = Field(default=1, ge=1, le=100)
    unit_price: float = Field(gt=0)
    notes: str | None = None
    racer_id: str | None = None


class ShirtPayPalCheckoutResponse(BaseModel):
    paypal_order_id: str
    approval_url: str
    amount: float


class ShirtPayPalCaptureRequest(BaseModel):
    paypal_order_id: str = Field(min_length=1)


class ShirtPayPalCaptureResponse(BaseModel):
    status: str
    paypal_order_id: str
    shirt_order_id: str | None = None


class ShirtPayPalPendingRead(BaseModel):
    paypal_order_id: str
    purchaser_name: str | None
    shirt_size: str | None
    quantity: int | None
    unit_price: float | None
    amount: float
    created_at: str | None


class ShirtOrderCreate(BaseModel):
    event_id: str | None = None
    purchaser_name: str = Field(min_length=1)
    racer_id: str | None = None
    shirt_size: str
    quantity: int = Field(default=1, ge=1, le=100)
    unit_price: float = Field(default=0.0, ge=0)
    notes: str | None = None
    created_by: str | None = None


class ShirtOrderUpdate(BaseModel):
    purchaser_name: str | None = None
    shirt_size: str | None = None
    quantity: int | None = Field(default=None, ge=1, le=100)
    unit_price: float | None = Field(default=None, ge=0)
    notes: str | None = None


def _resolve_event(event_id: str | None) -> Event | None:
    if not event_id:
        return None
    event = Event.objects(id=event_id).first()
    if not event:
        raise HTTPException(404, "Event not found")
    return event


def _to_read(order: ShirtOrder) -> ShirtOrderRead:
    payment = getattr(order, "payment", None)
    return ShirtOrderRead(
        id=str(order.id),
        event_id=str(order.event.id) if order.event else None,
        event_name=order.event.name if order.event else None,
        purchaser_name=order.purchaser_name,
        racer_id=str(order.racer.id) if order.racer else None,
        shirt_size=order.shirt_size,
        quantity=int(order.quantity or 1),
        unit_price=float(order.unit_price or 0),
        notes=order.notes,
        created_by=order.created_by,
        created_at=order.created_at.isoformat() if order.created_at else None,
        paypal_order_id=payment.paypal_order_id if payment else None,
    )


@router.get("", response_model=list[ShirtOrderRead])
async def list_shirt_orders(event_id: str | None = Query(None)):
    qs = ShirtOrder.objects
    if event_id:
        qs = qs.filter(event=event_id)
    return [_to_read(o) for o in qs.order_by("-created_at")]


@router.get("/summary")
async def shirt_orders_summary(event_id: str | None = Query(None)):
    qs = ShirtOrder.objects
    if event_id:
        qs = qs.filter(event=event_id)
    return summarize_shirt_orders(list(qs))


@router.get("/export.csv")
async def export_shirt_orders_csv(event_id: str | None = Query(None)):
    qs = ShirtOrder.objects
    if event_id:
        qs = qs.filter(event=event_id)
    orders = list(qs.order_by("-created_at"))

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "created_at",
            "event",
            "purchaser_name",
            "shirt_size",
            "quantity",
            "unit_price",
            "line_total",
            "notes",
            "created_by",
        ]
    )
    for o in orders:
        qty = int(o.quantity or 1)
        price = float(o.unit_price or 0)
        writer.writerow(
            [
                o.created_at.isoformat() if o.created_at else "",
                o.event.name if o.event else "",
                o.purchaser_name,
                o.shirt_size,
                qty,
                price,
                round(qty * price, 2),
                o.notes or "",
                o.created_by or "",
            ]
        )
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=shirt_orders.csv"},
    )


@router.post("/paypal/checkout/create", response_model=ShirtPayPalCheckoutResponse)
async def create_shirt_paypal_checkout(payload: ShirtPayPalCheckoutCreate):
    if payload.shirt_size not in SHIRT_SIZES:
        raise HTTPException(400, f"shirt_size must be one of {SHIRT_SIZES}")
    try:
        result = await ShirtCheckoutService.create_checkout(
            event_id=payload.event_id,
            purchaser_name=payload.purchaser_name,
            shirt_size=payload.shirt_size,
            quantity=payload.quantity,
            unit_price=payload.unit_price,
            notes=payload.notes,
            racer_id=payload.racer_id,
            return_url=f"{settings.api_base_url}/paypal/shirt-success",
            cancel_url=f"{settings.api_base_url}/paypal/cancel",
            paypal_service=PayPalService(),
        )
    except ValueError as exc:
        msg = str(exc)
        if msg == "Event not found":
            raise HTTPException(404, msg) from exc
        raise HTTPException(400, msg) from exc
    return result


@router.get("/paypal/pending", response_model=list[ShirtPayPalPendingRead])
async def list_pending_shirt_checkouts(event_id: str | None = Query(None)):
    qs = PayPalCheckout.objects(checkout_type="shirt", is_captured=False)
    if event_id:
        qs = qs.filter(event=event_id)
    rows = []
    for c in qs.order_by("-created_at"):
        if not is_actionable_pending_checkout(c):
            continue
        rows.append(
            ShirtPayPalPendingRead(
                paypal_order_id=c.paypal_order_id,
                purchaser_name=c.purchaser_name,
                shirt_size=c.shirt_size,
                quantity=c.shirt_quantity,
                unit_price=c.shirt_unit_price,
                amount=float(c.total_amount or 0),
                created_at=c.created_at.isoformat() if c.created_at else None,
            )
        )
    return rows


@router.post("/paypal/checkout/capture", response_model=ShirtPayPalCaptureResponse)
async def capture_shirt_paypal_checkout(payload: ShirtPayPalCaptureRequest):
    try:
        result = await ShirtCheckoutService.capture_checkout(
            paypal_order_id=payload.paypal_order_id,
            created_by="admin_portal",
            paypal_service=PayPalService(),
        )
    except ValueError as exc:
        msg = str(exc)
        if msg == "Shirt checkout not found":
            raise HTTPException(404, msg) from exc
        if msg == "Checkout is currently being processed":
            raise HTTPException(409, msg) from exc
        raise HTTPException(400, msg) from exc
    return result


@router.post("", response_model=ShirtOrderRead)
async def create_shirt_order(payload: ShirtOrderCreate):
    if payload.shirt_size not in SHIRT_SIZES:
        raise HTTPException(400, f"shirt_size must be one of {SHIRT_SIZES}")
    event = _resolve_event(payload.event_id)
    racer = None
    if payload.racer_id:
        racer = Racer.objects(id=payload.racer_id).first()
    order = ShirtOrder(
        event=event,
        purchaser_name=payload.purchaser_name.strip(),
        racer=racer,
        shirt_size=payload.shirt_size,
        quantity=payload.quantity,
        unit_price=payload.unit_price,
        notes=payload.notes,
        created_by=payload.created_by,
    )
    order.save()
    return _to_read(order)


@router.patch("/{order_id}", response_model=ShirtOrderRead)
async def update_shirt_order(order_id: str, payload: ShirtOrderUpdate):
    order = ShirtOrder.objects(id=order_id).first()
    if not order:
        raise HTTPException(404, "Shirt order not found")
    if payload.purchaser_name is not None:
        order.purchaser_name = payload.purchaser_name.strip()
    if payload.shirt_size is not None:
        if payload.shirt_size not in SHIRT_SIZES:
            raise HTTPException(400, f"shirt_size must be one of {SHIRT_SIZES}")
        order.shirt_size = payload.shirt_size
    if payload.quantity is not None:
        order.quantity = payload.quantity
    if payload.unit_price is not None:
        order.unit_price = payload.unit_price
    if payload.notes is not None:
        order.notes = payload.notes
    order.save()
    return _to_read(order)


@router.delete("/{order_id}")
async def delete_shirt_order(order_id: str):
    order = ShirtOrder.objects(id=order_id).first()
    if not order:
        raise HTTPException(404, "Shirt order not found")
    order.delete()
    return {"ok": True}
