import logging

import httpx

from utils.dependencies import settings

logger = logging.getLogger(__name__)


class PayPalService:
    def __init__(self):
        self.base_url = settings.paypal_base_url
        self.client_id = settings.paypal_client_id
        self.secret = settings.paypal_secret
        self._timeout = httpx.Timeout(10.0, connect=5.0)

    async def _post_with_retry(self, *, url: str, headers: dict | None = None, auth=None, data=None, json=None) -> httpx.Response:
        # Keep retries short to reduce event-day latency while handling transient network failures.
        attempts = 2
        last_exc: Exception | None = None
        for _ in range(attempts):
            try:
                async with httpx.AsyncClient(timeout=self._timeout) as client:
                    response = await client.post(
                        url,
                        headers=headers,
                        auth=auth,
                        data=data,
                        json=json,
                    )
                response.raise_for_status()
                return response
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                last_exc = exc
                continue
        if last_exc:
            raise last_exc
        raise RuntimeError("PayPal request failed after retries")

    async def _get_access_token(self) -> str:
        r = await self._post_with_retry(
            url=f"{self.base_url}/v1/oauth2/token",
            auth=(self.client_id, self.secret),
            data={"grant_type": "client_credentials"},
        )
        return r.json()["access_token"]

    async def create_order(
        self,
        *,
        amount: float,
        return_url: str,
        cancel_url: str,
        metadata: dict | None = None,
    ) -> dict:
        token = await self._get_access_token()

        payload = {
            "intent": "CAPTURE",
            "purchase_units": [
                {
                    "amount": {
                        "currency_code": "USD",
                        "value": f"{amount:.2f}",
                    },
                    "custom_id": metadata.get("reference_id") if metadata else None,
                }
            ],
            "application_context": {
                "return_url": return_url,
                "cancel_url": cancel_url,
            },
        }

        r = await self._post_with_retry(
            url=f"{self.base_url}/v2/checkout/orders",
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            json=payload,
        )
        return r.json()

    async def get_order(self, *, order_id: str) -> dict:
        token = await self._get_access_token()
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            response = await client.get(
                f"{self.base_url}/v2/checkout/orders/{order_id}",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
            )
        response.raise_for_status()
        return response.json()

    async def capture_order(self, *, order_id: str) -> dict:
        token = await self._get_access_token()

        try:
            r = await self._post_with_retry(
                url=f"{self.base_url}/v2/checkout/orders/{order_id}/capture",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
            )
            return r.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in (404, 422):
                raise
            try:
                order = await self.get_order(order_id=order_id)
            except httpx.HTTPStatusError as get_exc:
                if get_exc.response.status_code == 404:
                    raise ValueError(
                        f"PayPal order {order_id} was not found. It may be expired, from a "
                        "different PayPal account/environment, or never completed. If staff "
                        "verified payment on the customer's device, approve with "
                        "staff-verified finalize instead."
                    ) from exc
                raise
            status = order.get("status")
            if status == "COMPLETED":
                logger.info(
                    "PayPal order %s already completed; continuing with order details",
                    order_id,
                )
                return order
            logger.warning(
                "PayPal capture rejected order=%s status=%s body=%s",
                order_id,
                status,
                exc.response.text[:500],
            )
            if exc.response.status_code == 404:
                raise ValueError(
                    f"PayPal order {order_id} cannot be captured (status={status}). "
                    "If payment was verified manually, use staff-verified finalize."
                ) from exc
            raise