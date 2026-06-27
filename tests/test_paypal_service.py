from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from utils.paypal_service import PayPalService


@pytest.mark.asyncio
async def test_capture_order_returns_completed_order_on_422_already_captured():
    service = PayPalService()
    completed_order = {
        "id": "ORDER123",
        "status": "COMPLETED",
        "purchase_units": [{"payments": {"captures": [{"amount": {"value": "25.00"}}]}}],
    }
    error_response = MagicMock()
    error_response.status_code = 422
    error_response.text = '{"name":"UNPROCESSABLE_ENTITY"}'
    http_error = httpx.HTTPStatusError(
        "422",
        request=MagicMock(),
        response=error_response,
    )

    with (
        patch.object(service, "_get_access_token", new_callable=AsyncMock, return_value="token"),
        patch.object(service, "_post_with_retry", new_callable=AsyncMock) as mock_post,
        patch.object(service, "get_order", new_callable=AsyncMock) as mock_get,
    ):
        mock_post.side_effect = http_error
        mock_get.return_value = completed_order

        result = await service.capture_order(order_id="ORDER123")

    assert result["status"] == "COMPLETED"
    mock_get.assert_awaited_once_with(order_id="ORDER123")


@pytest.mark.asyncio
async def test_capture_order_returns_completed_order_on_404_already_captured():
    service = PayPalService()
    completed_order = {
        "id": "ORDER404",
        "status": "COMPLETED",
    }
    error_response = MagicMock()
    error_response.status_code = 404
    error_response.text = '{"name":"RESOURCE_NOT_FOUND"}'
    http_error = httpx.HTTPStatusError(
        "404",
        request=MagicMock(),
        response=error_response,
    )

    with (
        patch.object(service, "_get_access_token", new_callable=AsyncMock, return_value="token"),
        patch.object(service, "_post_with_retry", new_callable=AsyncMock) as mock_post,
        patch.object(service, "get_order", new_callable=AsyncMock) as mock_get,
    ):
        mock_post.side_effect = http_error
        mock_get.return_value = completed_order

        result = await service.capture_order(order_id="ORDER404")

    assert result["status"] == "COMPLETED"
    mock_get.assert_awaited_once_with(order_id="ORDER404")


@pytest.mark.asyncio
async def test_capture_order_raises_value_error_on_404_not_found():
    service = PayPalService()
    error_response = MagicMock()
    error_response.status_code = 404
    error_response.text = '{"name":"RESOURCE_NOT_FOUND"}'
    http_error = httpx.HTTPStatusError(
        "404",
        request=MagicMock(),
        response=error_response,
    )

    with (
        patch.object(service, "_get_access_token", new_callable=AsyncMock, return_value="token"),
        patch.object(service, "_post_with_retry", new_callable=AsyncMock) as mock_post,
        patch.object(service, "get_order", new_callable=AsyncMock) as mock_get,
    ):
        mock_post.side_effect = http_error
        mock_get.side_effect = http_error

        with pytest.raises(ValueError, match="not found"):
            await service.capture_order(order_id="MISSING_ORDER")


@pytest.mark.asyncio
async def test_capture_order_reraises_422_when_order_not_completed():
    service = PayPalService()
    error_response = MagicMock()
    error_response.status_code = 422
    error_response.text = '{"name":"UNPROCESSABLE_ENTITY"}'
    http_error = httpx.HTTPStatusError(
        "422",
        request=MagicMock(),
        response=error_response,
    )

    with (
        patch.object(service, "_get_access_token", new_callable=AsyncMock, return_value="token"),
        patch.object(service, "_post_with_retry", new_callable=AsyncMock) as mock_post,
        patch.object(service, "get_order", new_callable=AsyncMock) as mock_get,
    ):
        mock_post.side_effect = http_error
        mock_get.return_value = {"id": "ORDER123", "status": "APPROVED"}

        with pytest.raises(httpx.HTTPStatusError):
            await service.capture_order(order_id="ORDER123")
