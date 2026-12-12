import logging
import os

from fastapi import HTTPException, status

SIGNUP_LOGIN_BLOCKED = "This is a demo. Click Try the demo, or clone the repo to run the full app."
DEFAULT_JWT_SECRET = "CHANGE_ME_IN_PRODUCTION"
CSV_UPLOAD_BLOCKED = "CSV upload is only available in the full app. Clone the repo to use it."


def demo_mode_enabled() -> bool:
    """DEMO_MODE=true (or 1) turns the hosted-demo behavior on. Read on every call."""
    return os.getenv("DEMO_MODE", "false").strip().lower() in ("true", "1")


def block_in_demo(message: str):
    """Route dependency: does nothing normally, answers 403 with `message` in demo mode.

    Use it as `dependencies=[Depends(block_in_demo(MESSAGE))]` on the route decorator.
    """

    async def guard() -> None:
        if demo_mode_enabled():
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=message)

    return guard


def check_jwt_secret() -> None:
    """Call at startup. Demo mode refuses to start with a missing or default JWT secret, since
    anyone could then forge a token for any user. Otherwise it only logs a warning."""
    from auth import SECRET_KEY  # the secret the app actually signs with

    if SECRET_KEY and SECRET_KEY != DEFAULT_JWT_SECRET:
        return
    if demo_mode_enabled():
        raise RuntimeError(
            "DEMO_MODE is on but JWT_SECRET is missing or still the default "
            f"('{DEFAULT_JWT_SECRET}'). Set JWT_SECRET in backend/.env to a long random value, e.g. "
            "`python -c \"import secrets; print(secrets.token_urlsafe(48))\"`."
        )
    logging.getLogger("uvicorn.error").warning(
        "JWT_SECRET is missing or the default value; anyone can forge login tokens. "
        "Set JWT_SECRET in backend/.env before exposing this app."
    )
