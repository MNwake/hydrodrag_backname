"""Pydantic models for admin dashboard summary API."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class DashboardEventRef(BaseModel):
    id: str
    name: str
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    event_status: Optional[str] = None


class DashboardScopeMeta(BaseModel):
    preset: str
    label: str
    event_id: Optional[str] = None
    event_name: Optional[str] = None
    date_from: Optional[datetime] = None
    date_to: Optional[datetime] = None


class DashboardEventOverview(BaseModel):
    total_events: int = 0
    upcoming_events: int = 0
    current_event: Optional[DashboardEventRef] = None
    next_event: Optional[DashboardEventRef] = None
    days_until_next_event: Optional[int] = None


class ClassCountItem(BaseModel):
    class_key: str
    class_name: str
    count: int


class PeriodCountItem(BaseModel):
    period: str
    count: int


class ClassFillItem(BaseModel):
    class_key: str
    class_name: str
    entries: int


class EventRegistrationCountItem(BaseModel):
    event_id: str
    event_name: str
    count: int


class CategoryCountItem(BaseModel):
    category: str
    count: int


class DashboardAttendeeCounts(BaseModel):
    unique_racers: int = 0
    racer_registration_entries: int = 0
    spectators: int = 0
    vendors: int = 0
    sponsors: int = 0
    vip: int = 0
    total_attendees: int = 0


class DashboardRegistrations(BaseModel):
    unique_racers: int = 0
    total_entries: int = 0
    classes_with_registrations: int = 0
    by_class: list[ClassCountItem] = Field(default_factory=list)
    over_time: list[PeriodCountItem] = Field(default_factory=list)
    class_fill: list[ClassFillItem] = Field(default_factory=list)
    per_event: list[EventRegistrationCountItem] = Field(default_factory=list)
    racer_vs_attendee: list[CategoryCountItem] = Field(default_factory=list)


class RevenueBySourceItem(BaseModel):
    source: Literal["event", "spectator", "membership", "day_pass", "weekend_pass"]
    amount: float


class DashboardRevenue(BaseModel):
    gross: float = 0.0
    net: float = 0.0
    refunds: float = 0.0
    pending: float = 0.0
    discounts_given: float = 0.0
    event: float = 0.0
    spectator: float = 0.0
    membership: float = 0.0
    day_pass_revenue: float = 0.0
    weekend_pass_revenue: float = 0.0
    by_source: list[RevenueBySourceItem] = Field(default_factory=list)
    avg_revenue_per_racer: Optional[float] = None
    pricing_config_warning: Optional[str] = None


class DashboardSpectators(BaseModel):
    day_passes_issued: int = 0
    weekend_passes_issued: int = 0
    day_passes_paid: int = 0
    weekend_passes_paid: int = 0


class DashboardShirts(BaseModel):
    total_orders: int = 0
    total_quantity: int = 0
    by_size: dict[str, int] = Field(default_factory=dict)


class PaymentStatusItem(BaseModel):
    status: str
    count: int


class DashboardPayments(BaseModel):
    captured_count: int = 0
    pending_count: int = 0
    status_breakdown: list[PaymentStatusItem] = Field(default_factory=list)


class DashboardRecentRegistration(BaseModel):
    id: str
    created_at: Optional[datetime] = None
    racer_name: str
    class_name: str
    event_name: str
    is_paid: bool
    payment_status: str = "pending"
    payment_status_label: str = "Pending"
    amount_collected: float = 0.0


class DashboardRecentPayment(BaseModel):
    id: str
    paypal_order_id: str
    created_at: Optional[datetime] = None
    captured_at: Optional[datetime] = None
    total_amount: float
    is_captured: bool
    event_name: Optional[str] = None
    racer_name: Optional[str] = None
    purchaser_name: Optional[str] = None


class DashboardSummaryResponse(BaseModel):
    generated_at: datetime
    scope: DashboardScopeMeta
    event_overview: DashboardEventOverview
    attendees: DashboardAttendeeCounts
    registrations: DashboardRegistrations
    revenue: DashboardRevenue
    spectators: DashboardSpectators
    shirts: DashboardShirts = Field(default_factory=DashboardShirts)
    payments: DashboardPayments
    recent_registrations: list[DashboardRecentRegistration] = Field(
        default_factory=list
    )
    recent_payments: list[DashboardRecentPayment] = Field(default_factory=list)
