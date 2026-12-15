from datetime import datetime, timedelta, timezone
from uuid import uuid4
from jose import jwt, JWTError
from passlib.context import CryptContext
from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
def hash_password(password: str) -> str:
    return pwd_context.hash(password)
def verify_password(password: str, hashed: str | None) -> bool:
    return bool(hashed) and pwd_context.verify(password, hashed)
def create_token(subject: str, token_type: str, expires_delta: timedelta, jti: str | None = None) -> tuple[str, str]:
    token_id = jti or uuid4().hex
    now = datetime.now(timezone.utc)
    payload = {"sub": subject, "type": token_type, "jti": token_id, "iat": now, "exp": now + expires_delta}
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm), token_id
def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
    except JWTError as exc:
        raise ValueError("Invalid or expired token") from exc
