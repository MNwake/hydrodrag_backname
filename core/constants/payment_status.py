"""PayPal checkout lifecycle statuses for mobile payments."""

from __future__ import annotations

import enum
import sys

if sys.version_info >= (3, 11):
    from enum import StrEnum
else:

    class StrEnum(str, enum.Enum):
        pass


class PaymentStatus(StrEnum):
    CREATED = "created"
    PENDING = "pending"
    APPROVAL_PENDING = "approval_pending"
    APPROVED = "approved"
    CAPTURE_PENDING = "capture_pending"
    CAPTURED = "captured"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELED = "canceled"
    EXPIRED = "expired"


TERMINAL_STATUSES = frozenset(
    {
        PaymentStatus.COMPLETED,
        PaymentStatus.FAILED,
        PaymentStatus.CANCELED,
        PaymentStatus.EXPIRED,
    }
)

ACTIVE_MOBILE_STATUSES = frozenset(
    {
        PaymentStatus.CREATED,
        PaymentStatus.PENDING,
        PaymentStatus.APPROVAL_PENDING,
        PaymentStatus.APPROVED,
        PaymentStatus.CAPTURE_PENDING,
        PaymentStatus.CAPTURED,
    }
)
