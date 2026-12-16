from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
import secrets
import httpx
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.core.security import verify_password, create_token, decode_token
from app.db.session import get_db
from app.models import User, Role, UserRole, Employee, ExternalIdentity, RefreshSession, AuditLog
from app.schemas.auth import LoginRequest, RefreshRequest, TokenResponse
from app.core.dependencies import current_user, role_names

router = APIRouter(prefix="/auth", tags=["Authentication"])


async def issue_tokens(user: User, db: AsyncSession) -> TokenResponse:
    access, _ = create_token(str(user.id), "access", timedelta(
        minutes=settings.access_token_expire_minutes))
    refresh, jti = create_token(str(user.id), "refresh", timedelta(
        days=settings.refresh_token_expire_days))
    expiry = datetime.now(timezone.utc) + \
        timedelta(days=settings.refresh_token_expire_days)
    db.add(RefreshSession(user_id=user.id, token_jti=jti, expires_at=expiry))
    user.last_login_at = datetime.now(timezone.utc)
    db.add(AuditLog(actor_user_id=user.id, action="LOGIN",
           entity_type="USER", entity_id=str(user.id)))
    await db.commit()
    return TokenResponse(access_token=access, refresh_token=refresh, expires_in=settings.access_token_expire_minutes * 60)


@router.post("/login", response_model=TokenResponse)
async def login(payload: LoginRequest, db: AsyncSession = Depends(get_db)):
    """Authenticate local credentials and issue short-lived access plus rotating refresh credentials."""
    user = (await db.execute(select(User).where(User.email == payload.email.lower()))).scalar_one_or_none()
    if not user or user.status != "ACTIVE" or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Invalid email or password")
    return await issue_tokens(user, db)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(payload: RefreshRequest, db: AsyncSession = Depends(get_db)):
    """Rotate refresh token; a previously used or revoked token cannot be reused."""
    try:
        claims = decode_token(payload.refresh_token)
        if claims.get("type") != "refresh":
            raise ValueError()
        jti, user_id = claims["jti"], int(claims["sub"])
    except Exception:
        raise HTTPException(401, "Invalid refresh token")
    session = (await db.execute(select(RefreshSession).where(RefreshSession.token_jti == jti).with_for_update())).scalar_one_or_none()
    if not session or session.revoked_at or session.expires_at <= datetime.now(timezone.utc):
        raise HTTPException(401, "Refresh token expired or revoked")
    session.revoked_at = datetime.now(timezone.utc)
    user = await db.get(User, user_id)
    if not user or user.status != "ACTIVE":
        raise HTTPException(401, "User is inactive")
    return await issue_tokens(user, db)


@router.post("/logout")
async def logout(payload: RefreshRequest, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Revoke the supplied refresh session for the authenticated user."""
    try:
        jti = decode_token(payload.refresh_token).get("jti")
    except Exception:
        raise HTTPException(400, "Invalid refresh token")
    row = (await db.execute(select(RefreshSession).where(RefreshSession.token_jti == jti, RefreshSession.user_id == user.id))).scalar_one_or_none()
    if row and not row.revoked_at:
        row.revoked_at = datetime.now(timezone.utc)
    await db.commit()
    return {"success": True, "message": "Session terminated"}


@router.get("/me")
async def me(user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    roles = sorted(await role_names(user, db))
    employee = (await db.execute(select(Employee).where(Employee.user_id == user.id))).scalar_one_or_none()
    return {"id": user.id, "email": user.email, "roles": roles, "employee_id": employee.id if employee else None}


@router.get("/sso/google/authorize")
async def google_authorize():
    """Start server-side Google OIDC authorization; state and nonce are signed and short-lived."""
    if not settings.google_client_id or not settings.google_redirect_uri:
        raise HTTPException(503, "Google SSO is not configured")
    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    state_token, _ = create_token(
        state + ":" + nonce, "oauth_state", timedelta(minutes=10))
    params = {"client_id": settings.google_client_id, "redirect_uri": settings.google_redirect_uri, "response_type": "code",
              "scope": "openid email profile", "state": state_token, "nonce": nonce, "prompt": "select_account"}
    return RedirectResponse("https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params))


@router.get("/sso/google/callback")
async def google_callback(code: str = Query(...), state: str = Query(...), db: AsyncSession = Depends(get_db)):
    """Exchange Google authorization code, validate signed OIDC identity, and resolve a pre-provisioned account."""
    from google.oauth2 import id_token
    from google.auth.transport import requests as google_requests
    try:
        state_claims = decode_token(state)
        if state_claims.get("type") != "oauth_state":
            raise ValueError()
        expected_state, nonce = state_claims["sub"].split(":", 1)
        # state token contains a random state and nonce; Google must return the exact signed state.
        async with httpx.AsyncClient(timeout=15) as client:
            token_response = await client.post("https://oauth2.googleapis.com/token", data={"code": code, "client_id": settings.google_client_id, "client_secret": settings.google_client_secret, "redirect_uri": settings.google_redirect_uri, "grant_type": "authorization_code"})
            token_response.raise_for_status()
            tokens = token_response.json()
        claims = id_token.verify_oauth2_token(
            tokens["id_token"], google_requests.Request(), settings.google_client_id)
        if claims.get("nonce") != nonce or claims.get("iss") not in ("accounts.google.com", "https://accounts.google.com") or not claims.get("email_verified"):
            raise ValueError("OIDC claims validation failed")
        domain = claims.get("hd", "").lower()
        if settings.allowed_domains and domain not in settings.allowed_domains:
            raise ValueError("Workspace domain is not allowed")
        identity = (await db.execute(select(ExternalIdentity).where(ExternalIdentity.provider == "GOOGLE", ExternalIdentity.provider_subject == claims["sub"]))).scalar_one_or_none()
        if not identity:
            raise ValueError(
                "Google identity is not linked. Ask an administrator to provision/link your account.")
        user = await db.get(User, identity.user_id)
        if not user or user.status != "ACTIVE":
            raise ValueError("Local EMS account is inactive")
        tokens_out = await issue_tokens(user, db)
        return RedirectResponse(settings.frontend_url + "/sso/callback?" + urlencode({"access_token": tokens_out.access_token, "refresh_token": tokens_out.refresh_token}))
    except Exception as exc:
        raise HTTPException(401, f"Google sign-in failed: {str(exc)}")


@router.post("/link-identity")
async def link_identity(id_token_value: str, user: User = Depends(current_user), db: AsyncSession = Depends(get_db)):
    """Link a verified Google subject only to an already authenticated local user; never auto-link by email."""
    from google.oauth2 import id_token
    from google.auth.transport import requests as google_requests
    try:
        claims = id_token.verify_oauth2_token(
            id_token_value, google_requests.Request(), settings.google_client_id)
        if not claims.get("email_verified"):
            raise ValueError()
        domain = claims.get("hd", "").lower()
        if settings.allowed_domains and domain not in settings.allowed_domains:
            raise ValueError()
    except Exception:
        raise HTTPException(
            400, "Google identity token is invalid or outside the allowed domain")
    existing = (await db.execute(select(ExternalIdentity).where(ExternalIdentity.provider == "GOOGLE", ExternalIdentity.provider_subject == claims["sub"]))).scalar_one_or_none()
    if existing and existing.user_id != user.id:
        raise HTTPException(409, "Google identity is already linked")
    if not existing:
        db.add(ExternalIdentity(user_id=user.id, provider="GOOGLE",
               provider_subject=claims["sub"], email_at_provider=claims["email"].lower()))
    db.add(AuditLog(actor_user_id=user.id, action="GOOGLE_IDENTITY_LINKED",
           entity_type="USER", entity_id=str(user.id)))
    await db.commit()
    return {"success": True, "message": "Google identity linked"}


# @app.get("/version")
# async def get_version():
#     return {
#         "version": "1.0.1",
#         "message": "Updated application"
#     }
