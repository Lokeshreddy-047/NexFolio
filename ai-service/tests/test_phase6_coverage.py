from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch
import jwt as pyjwt
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

from app.config.settings import settings
from app.middleware.rate_limit import SlidingWindowRateLimiter
from app.services import firebase_auth
from app.services.market_data.adapters.upstox_adapter import UpstoxBrokerAdapter
from app.services.market_data.adapters.yahoo_adapter import YahooFinanceAdapter


def test_rate_limiter_ml_route_matching_and_429(client: TestClient, user1_headers, sample_portfolio_payload):
    limiter = SlidingWindowRateLimiter(app=None)
    ml_routes = [
        "/api/v1/predict-risk",
        "/api/v1/risk",
        "/api/v1/explain-risk",
        "/api/v1/recommendations",
        "/api/v1/portfolios/p123/intelligence",
        "/api/v1/portfolios/p123/simulate",
        "/api/v1/portfolios/p123/analytics",
        "/api/v1/portfolios/p123/monte-carlo",
        "/api/v1/portfolios/p123/crisis-simulation",
    ]
    for route in ml_routes:
        assert limiter._is_ml_route(route) is True, f"Expected ML route limit for {route}"

    assert limiter._is_ml_route("/api/v1/markets/overview") is False

    # Exhaust 60/min ML limit on /api/v1/recommendations and assert 429
    headers = {"Authorization": "Bearer mock_token_ml_burst_user"}
    last_status = None
    for _ in range(61):
        res = client.post(
            "/api/v1/recommendations",
            json=sample_portfolio_payload["portfolio_data"],
            headers=headers,
        )
        last_status = res.status_code
        if last_status == 429:
            assert res.headers.get("X-RateLimit-Limit") == "60"
            assert res.headers.get("X-RateLimit-Remaining") == "0"
            assert int(res.headers.get("Retry-After", "0")) >= 1
            break
    assert last_status == 429


def test_overselling_rejected_and_holding_buy_price_updated(client: TestClient, user1_headers):
    port_res = client.post("/api/v1/portfolios", json={"name": "Ledger Integrity"}, headers=user1_headers)
    assert port_res.status_code == 201
    port_id = port_res.json()["id"]

    # Selling unheld symbol must be rejected with 400
    unheld_sell = client.post(
        "/api/v1/transactions",
        json={
            "portfolio_id": port_id,
            "symbol": "TCS",
            "transaction_type": "SELL",
            "quantity": 5,
            "price": 3500.0,
        },
        headers=user1_headers,
    )
    assert unheld_sell.status_code == 400

    # Buy 10 shares with promoter_category and stt_paid
    buy_res = client.post(
        "/api/v1/transactions",
        json={
            "portfolio_id": port_id,
            "symbol": "TCS",
            "transaction_type": "BUY",
            "quantity": 10,
            "price": 3200.0,
            "promoter_category": "NON_PROMOTER",
            "stt_paid": 32.0,
        },
        headers=user1_headers,
    )
    assert buy_res.status_code == 201
    buy_data = buy_res.json()
    assert buy_data["promoter_category"] == "NON_PROMOTER"
    assert buy_data["stt_paid"] == 32.0

    # Selling more than held (15 > 10) must be rejected with 400
    oversell_res = client.post(
        "/api/v1/transactions",
        json={
            "portfolio_id": port_id,
            "symbol": "TCS",
            "transaction_type": "SELL",
            "quantity": 15,
            "price": 3400.0,
        },
        headers=user1_headers,
    )
    assert oversell_res.status_code == 400

    # Update holding buy_price -> avg_buy_price via PUT /api/v1/holdings/{id}
    holdings = client.get(f"/api/v1/holdings?portfolio_id={port_id}", headers=user1_headers).json()
    assert len(holdings) == 1
    holding_id = holdings[0]["id"]

    put_res = client.put(
        f"/api/v1/holdings/{holding_id}",
        json={"buy_price": 3350.0, "quantity": 12},
        headers=user1_headers,
    )
    assert put_res.status_code == 200
    updated = put_res.json()
    assert updated["avg_buy_price"] == 3350.0
    assert updated["quantity"] == 12.0


def test_mocked_rs256_jwks_verification():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = datetime.now(timezone.utc)
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-firebase")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(hours=1))
        .sign(private_key, hashes.SHA256())
    )
    cert_pem = cert.public_bytes(serialization.Encoding.PEM).decode("utf-8")

    project_id = settings.firebase_project_id or "nexfolio-pid37"
    token = pyjwt.encode(
        {
            "sub": "rs256_user_001",
            "user_id": "rs256_user_001",
            "email": "rs256@nexfolio.test",
            "iss": f"https://securetoken.google.com/{project_id}",
            "aud": project_id,
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=30)).timestamp()),
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-kid-1"},
    )

    with patch.object(firebase_auth, "_fetch_google_public_certs", return_value={"test-kid-1": cert_pem}):
        decoded = firebase_auth.verify_firebase_token(token)
        assert decoded["sub"] == "rs256_user_001"
        assert decoded["email"] == "rs256@nexfolio.test"


@pytest.mark.asyncio
async def test_mocked_upstox_and_yahoo_http_transport():
    # 1. Upstox REST transport
    upstox = UpstoxBrokerAdapter(access_token="dummy_access_token")
    assert upstox.has_credentials is True
    assert upstox.connection_state == "LIVE"

    mock_upstox_resp = MagicMock()
    mock_upstox_resp.status_code = 200
    mock_upstox_resp.json.return_value = {
        "data": {
            "NSE_EQ:INE002A01018": {
                "instrument_token": "NSE_EQ|INE002A01018",
                "last_price": 2950.5,
                "net_change": 25.0,
                "volume": 1200000,
            }
        }
    }
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.get.return_value = mock_upstox_resp

    with patch("httpx.AsyncClient", return_value=mock_client):
        quotes = await upstox.fetch_rest_quotes(["RELIANCE.NS"])
        assert "RELIANCE.NS" in quotes
        assert quotes["RELIANCE.NS"]["price"] == 2950.5

    # 2. Yahoo Finance HTTP transport
    yahoo = YahooFinanceAdapter()
    mock_yahoo_resp = MagicMock()
    mock_yahoo_resp.status_code = 200
    mock_yahoo_resp.json.return_value = {
        "chart": {
            "result": [
                {
                    "meta": {
                        "regularMarketPrice": 1525.0,
                        "chartPreviousClose": 1500.0,
                        "regularMarketVolume": 900000,
                        "regularMarketTime": int(datetime.now(timezone.utc).timestamp()),
                    }
                }
            ]
        }
    }
    mock_yahoo_client = AsyncMock()
    mock_yahoo_client.get.return_value = mock_yahoo_resp
    yahoo._get_client = AsyncMock(return_value=mock_yahoo_client)

    q = await yahoo.fetch_single_quote("INFY.NS")
    assert q is not None
    assert q["price"] == 1525.0
    assert q["day_change"] == 25.0


def test_stress_testing_and_reports_cross_user_isolation(client: TestClient, user1_headers, user2_headers):
    port_res = client.post("/api/v1/portfolios", json={"name": "Alpha Stress Portfolio"}, headers=user1_headers)
    assert port_res.status_code == 201
    port_id = port_res.json()["id"]

    client.post(
        "/api/v1/holdings",
        json={"portfolio_id": port_id, "symbol": "RELIANCE", "quantity": 10, "buy_price": 2500.0},
        headers=user1_headers,
    )

    # Monte Carlo & Crisis Simulation succeed for owner (user1)
    mc_res = client.post(
        f"/api/v1/portfolios/{port_id}/monte-carlo",
        json={"horizon_days": 30, "num_simulations": 200},
        headers=user1_headers,
    )
    assert mc_res.status_code == 200

    crisis_res = client.post(
        f"/api/v1/portfolios/{port_id}/crisis-simulation",
        json={"scenario_id": "covid_2020"},
        headers=user1_headers,
    )
    assert crisis_res.status_code == 200

    # Cross-user isolation on stress endpoints, reports, and tax-report
    for method, path, body in [
        ("POST", f"/api/v1/portfolios/{port_id}/monte-carlo", {"horizon_days": 30, "num_simulations": 200}),
        ("POST", f"/api/v1/portfolios/{port_id}/crisis-simulation", {"scenario_id": "covid_2020"}),
        ("GET", f"/api/v1/portfolios/{port_id}/report", None),
        ("GET", f"/api/v1/portfolios/{port_id}/tax-report", None),
    ]:
        if method == "POST":
            res = client.post(path, json=body, headers=user2_headers)
        else:
            res = client.get(path, headers=user2_headers)
        assert res.status_code == 404, f"Expected 404 for cross-user {method} {path}, got {res.status_code}"
