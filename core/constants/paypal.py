"""PayPal checkout pending window (buyer must approve before order expires)."""

from datetime import timedelta

# PayPal checkout orders expire if the buyer does not approve within ~3 hours.
PAYPAL_PENDING_APPROVAL_WINDOW = timedelta(hours=3)
