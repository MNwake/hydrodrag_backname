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
    ABANDONED = "abandoned"


TERMINAL_STATUSES = frozenset(
    {
        PaymentStatus.COMPLETED,
        PaymentStatus.FAILED,
        PaymentStatus.CANCELED,
        PaymentStatus.EXPIRED,
        PaymentStatus.ABANDONED,
    }
)

# Local statuses where PayPal may still be processing; never mark abandoned.
NON_ABANDONABLE_LOCAL_STATUSES = frozenset(
    {
        PaymentStatus.CAPTURE_PENDING,
        PaymentStatus.CAPTURED,
        PaymentStatus.APPROVED,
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
