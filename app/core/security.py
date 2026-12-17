from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBasic, HTTPBasicCredentials, HTTPBearer
from jose import JWTError, jwt
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.settings import get_settings
from app.models import AuditLog

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
http_basic = HTTPBasic(auto_error=False)
http_bearer = HTTPBearer(auto_error=False)

ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_HOURS = 12


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def create_access_token(subject: str, extra: Optional[dict[str, Any]] = None) -> str:
    settings = get_settings()
    expire = datetime.now(timezone.utc) + timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS)
    payload: dict[str, Any] = {"sub": subject, "exp": expire, "instance": settings.instance_id}
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)


def decode_token(token: str) -> dict[str, Any]:
    settings = get_settings()
    return jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])


def authenticate_admin(username: str, password: str) -> bool:
    settings = get_settings()
    return username == settings.admin_username and password == settings.admin_password


def get_current_actor(
    basic: Optional[HTTPBasicCredentials] = Depends(http_basic),
    bearer: Optional[HTTPAuthorizationCredentials] = Depends(http_bearer),
) -> str:
    settings = get_settings()
    if bearer and bearer.credentials:
        try:
            data = decode_token(bearer.credentials)
            if data.get("instance") != settings.instance_id:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Wrong instance token")
            return str(data.get("sub") or "unknown")
        except JWTError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from exc
    if basic and authenticate_admin(basic.username, basic.password):
        return basic.username
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required",
        headers={"WWW-Authenticate": "Basic"},
    )


def write_audit(
    db: Session,
    *,
    actor: str,
    action: str,
    entity_type: Optional[str] = None,
    entity_id: Optional[str] = None,
    before: Any = None,
    after: Any = None,
    ip: Optional[str] = None,
) -> AuditLog:
    row = AuditLog(
        actor=actor,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        before=before,
        after=after,
        ip=ip,
    )
    db.add(row)
    db.flush()
    return row


def require_actor_db(
    actor: str = Depends(get_current_actor),
    db: Session = Depends(get_db),
) -> tuple[str, Session]:
    return actor, db
