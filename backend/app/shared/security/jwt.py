from datetime import UTC, datetime, timedelta

import jwt  # PyJWT

from app.core.config import settings
from app.core.exceptions import UnauthorizedException



# ---------------------------------------------------------
# Algorithm
# ---------------------------------------------------------

def signing_algorithm() -> str:
    """
    The single configured algorithm (HS256). Used for both signing and as the
    only entry of the allow-list on decode, so a token whose header names any
    other algorithm is rejected. 'none' (unsigned tokens) is never accepted.
    """

    algorithm = (settings.ALGORITHM or "").strip()

    if not algorithm or algorithm.lower() == "none":

        raise RuntimeError(
            "ALGORITHM must be a signing algorithm, not 'none'.",
        )

    return algorithm



# ---------------------------------------------------------
# Create Token Helper
# ---------------------------------------------------------

def _create_token(
    payload: dict,
    expires_delta: timedelta,
) -> str:

    now = datetime.now(UTC)

    payload.update(
        {
            "iat": now,
            "exp": now + expires_delta,
        }
    )

    # PyJWT >= 2.10 requires "sub" to be a string (RFC 7519).
    if "sub" in payload:

        payload["sub"] = str(
            payload["sub"],
        )

    return jwt.encode(
        payload,
        settings.SECRET_KEY,
        algorithm=signing_algorithm(),
    )



# ---------------------------------------------------------
# Access Token
# ---------------------------------------------------------

def create_access_token(
    subject: str,
) -> str:

    return _create_token(
        payload={
            "sub": subject,
            "type": "access",
        },
        expires_delta=timedelta(
            minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        ),
    )



# ---------------------------------------------------------
# Refresh Token
# ---------------------------------------------------------

def create_refresh_token(
    subject: str,
) -> str:

    return _create_token(
        payload={
            "sub": subject,
            "type": "refresh",
        },
        expires_delta=timedelta(
            days=30,
        ),
    )



# ---------------------------------------------------------
# Decode Token
# ---------------------------------------------------------

def _decode_token(
    token: str,
) -> dict:

    try:

        return jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[
                signing_algorithm(),
            ],
            options={
                "require": ["exp"],
            },
        )

    except jwt.ExpiredSignatureError:

        raise UnauthorizedException(
            "Oturumunuzun süresi doldu, lütfen tekrar giriş yapın."
        ) from None

    except jwt.InvalidTokenError:

        raise UnauthorizedException(
            "Oturumunuzun süresi doldu, lütfen tekrar giriş yapın."
        ) from None



# ---------------------------------------------------------
# Verify Access Token
# ---------------------------------------------------------

def verify_access_token(
    token: str,
) -> dict:

    payload = _decode_token(
        token,
    )

    if payload.get("type") != "access":

        raise UnauthorizedException(
            "Oturumunuzun süresi doldu, lütfen tekrar giriş yapın."
        )

    return payload



# ---------------------------------------------------------
# Verify Refresh Token
# ---------------------------------------------------------

def verify_refresh_token(
    token: str,
) -> dict:

    payload = _decode_token(
        token,
    )

    if payload.get("type") != "refresh":

        raise UnauthorizedException(
            "Oturum yenilenemedi, lütfen tekrar giriş yapın."
        )

    return payload 