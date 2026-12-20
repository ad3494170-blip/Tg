"""Thin async client for FamGateway (https://famgateway.in/docs.php).

POST /api/create-order            (X-Api-Key)  -> data.{order_id, qr_url, checkout_url, upi_intent, payable_amount, ...}
GET  /api/verify-order.php        (X-Api-Key)  -> status: success | pending | expired   (authoritative)
GET  /api/checkout-status.php     (public)     -> same statuses, used as fallback
"""
from __future__ import annotations

import httpx

import config

_client = httpx.AsyncClient(timeout=20, follow_redirects=True)


class FamGatewayError(Exception):
    pass


def _headers() -> dict:
    return {"X-Api-Key": config.FAMGATEWAY_API_KEY, "Content-Type": "application/json"}


async def create_order(amount: int, customer_name: str) -> dict:
    try:
        r = await _client.post(
            f"{config.FAMGATEWAY_BASE_URL}/api/create-order",
            json={"amount": float(amount), "customer_name": customer_name[:60]},
            headers=_headers(),
        )
        body = r.json()
    except Exception as e:
        raise FamGatewayError(f"Network/response error: {e}")
    if r.status_code != 200 or body.get("status") != "success" or "data" not in body:
        raise FamGatewayError(str(body.get("message") or f"HTTP {r.status_code}"))
    return body["data"]


async def get_status(order_id: str) -> dict:
    """Returns {'state': 'paid'|'pending'|'expired', 'utr':..., 'sender':...}."""
    for path, headers, params in (
        ("/api/verify-order.php", _headers(), {"order_id": order_id}),
        ("/api/checkout-status.php", {}, {"order_id": order_id}),
    ):
        try:
            r = await _client.get(config.FAMGATEWAY_BASE_URL + path, headers=headers, params=params)
            body = r.json()
        except Exception:
            continue
        st = str(body.get("status", "")).lower()
        data = body.get("data") if isinstance(body.get("data"), dict) else body
        if st == "success":
            return {"state": "paid", "utr": data.get("utr"), "sender": data.get("sender_name")}
        if st == "expired":
            return {"state": "expired", "utr": None, "sender": None}
        if st == "pending":
            return {"state": "pending", "utr": None, "sender": None}
    return {"state": "pending", "utr": None, "sender": None}


async def fetch_qr(url: str) -> bytes | None:
    try:
        r = await _client.get(url)
        if r.status_code == 200 and r.content:
            return r.content
    except Exception:
        pass
    return None
