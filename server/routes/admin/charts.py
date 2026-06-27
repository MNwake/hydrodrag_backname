# server/routes/admin/charts.py

from fastapi import APIRouter, Depends, Query
from typing import Literal

from core.controllers.dashboard_controller import DashboardController
from server.base_models.dashboard import DashboardSummaryResponse
from utils.dependencies import require_admin_key

router = APIRouter(
    prefix="/dashboard",
    tags=["Admin Dashboard"],
    dependencies=[Depends(require_admin_key)],
)

ScopeQuery = Literal[
    "auto",
    "current_event",
    "upcoming_events",
    "last_30_days",
    "season",
    "all",
]


@router.get("/summary", response_model=DashboardSummaryResponse)
async def admin_dashboard_summary(
    event_id: str | None = Query(None, description="Scope metrics to a single event"),
    scope: ScopeQuery = Query(
        "upcoming_events",
        description="Date/event preset: current_event, upcoming_events, last_30_days, season, all, or auto",
    ),
):
    """
    Organizer dashboard: registrations, revenue, passes, payments, and charts
    for the selected scope. Revenue uses captured PayPal checkout decomposition
    (not raw registration list prices). Refunds are 0 until refund tracking exists.
    """
    return DashboardController.build_summary(scope=scope, event_id=event_id)
