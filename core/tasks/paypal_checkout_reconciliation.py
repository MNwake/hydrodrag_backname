"""Reconcile incomplete PayPal checkouts (run manually or on a schedule)."""

from __future__ import annotations

import asyncio
import logging

from core.services.paypal_checkout_reconciliation_service import reconcile_paypal_checkouts

logger = logging.getLogger(__name__)


def run_paypal_checkout_reconciliation() -> dict:
    """
    Synchronous entry point for app startup, cron, or systemd timers.

    Example:
        python -m core.tasks.paypal_checkout_reconciliation
    """
    try:
        return asyncio.run(reconcile_paypal_checkouts())
    except Exception:
        logger.exception("PayPal checkout reconciliation failed")
        raise


if __name__ == "__main__":
    from core.database import Database
    from utils.dependencies import settings

    Database(settings).connect()
    try:
        result = run_paypal_checkout_reconciliation()
        print(result)
    finally:
        Database(settings).disconnect()
