import os
import json
import time
import threading
from typing import Optional, Dict
import httpx
import jwt
from cryptography.x509 import load_pem_x509_certificate
from fastapi import HTTPException, status

from app.config.settings import settings

GOOGLE_CERTS_URL = "https://www.googleapis.com/robot/v1/metadata/x509/securetoken@system.gserviceaccount.com"

_certs_cache: Dict[str, str] = {}
_certs_expiry: float = 0.0
_certs_lock = threading.Lock()


def _parse_max_age(headers: httpx.Headers, default: int = 3600) -> int:
    cache_control = headers.get("Cache-Control", "")
    if "max-age=" in cache_control:
        try:
            part = cache_control.split("max-age=")[1].split(",")[0].strip()
            return int(part)
        except Exception:
            return default
    return default


async def warmup_google_certs() -> Dict[str, str]:
    """
    Asynchronously pre-fetches and caches Google public x509 PKI certificates during application startup.
    Eliminates first-request authentication latency spikes.
    """
    global _certs_cache, _certs_expiry
    now = time.time()
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            res = await client.get(GOOGLE_CERTS_URL)
            if res.status_code == 200:
                certs = res.json()
                max_age = _parse_max_age(res.headers, default=3600)
                with _certs_lock:
                    _certs_cache = certs
                    _certs_expiry = now + max_age
                    return dict(_certs_cache)
    except Exception as exc:
        print(f"[Firebase Auth] Startup warmup for Google public certs warning: {exc}")
    with _certs_lock:
        return dict(_certs_cache)


def _fetch_google_public_certs(force_refresh: bool = False) -> Dict[str, str]:
    """
    Synchronous fallback accessor for Google public certificates.
    Uses cached certs if valid; falls back to an HTTPX client request if expired or forced.
    """
    global _certs_cache, _certs_expiry
    now = time.time()
    with _certs_lock:
        if not force_refresh and _certs_cache and now < _certs_expiry:
            return dict(_certs_cache)

    try:
        with httpx.Client(timeout=5.0) as client:
            res = client.get(GOOGLE_CERTS_URL)
            if res.status_code == 200:
                certs = res.json()
                max_age = _parse_max_age(res.headers, default=3600)
                with _certs_lock:
                    _certs_cache = certs
                    _certs_expiry = now + max_age
                    return dict(_certs_cache)
    except Exception as exc:
        print(f"[Firebase Auth] Failed to fetch Google public certs: {exc}")

    with _certs_lock:
        return dict(_certs_cache)


def verify_firebase_token(token: str) -> dict:
    """
    Verifies a Firebase ID token using Google's public x509 PKI certificates.
    Eliminates dependency on Google Application Default Credentials (ADC) or local service account JSON.
    """
    if not token or not token.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token is missing.",
            headers={"WWW-Authenticate": "Bearer"}
        )

    clean_token = token.strip()

    # 1. Support test/dev mock tokens strictly in non-production environments
    if settings.dev_auth_enabled and settings.environment in ("development", "test") and clean_token.startswith("mock_token_"):
        uid = clean_token.replace("mock_token_", "")
        return {
            "uid": uid,
            "user_id": uid,
            "email": f"{uid}@example.com",
            "name": f"Test User {uid}",
            "picture": "https://lh3.googleusercontent.com/a/default-user",
            "auth_time": int(time.time()),
            "firebase": {"sign_in_provider": "google.com"}
        }

    project_id = settings.firebase_project_id or "nexfolio-pid37"

    try:
        # 2. Extract token unverified header for key ID (kid)
        unverified_header = jwt.get_unverified_header(clean_token)
        kid = unverified_header.get("kid")

        certs = _fetch_google_public_certs()
        if not kid or kid not in certs:
            # Try force refreshing certs in case key was rotated
            certs = _fetch_google_public_certs(force_refresh=True)

        if kid and kid in certs:
            cert_pem = certs[kid]
            cert_obj = load_pem_x509_certificate(cert_pem.encode("utf-8"))
            public_key = cert_obj.public_key()

            decoded = jwt.decode(
                clean_token,
                public_key,
                algorithms=["RS256"],
                audience=project_id,
                issuer=f"https://securetoken.google.com/{project_id}",
                options={"verify_exp": True}
            )
            decoded["uid"] = decoded.get("user_id") or decoded.get("sub")
            return decoded

        # If kid is not found in verified Google certificates, reject token
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication signature verification failed: unrecognized key ID.",
            headers={"WWW-Authenticate": "Bearer"}
        )

    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"}
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid authentication token: {str(exc)}",
            headers={"WWW-Authenticate": "Bearer"}
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Authentication verification failed: {str(exc)}",
            headers={"WWW-Authenticate": "Bearer"}
        )
