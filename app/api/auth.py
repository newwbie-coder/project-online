from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.core.security import authenticate_admin, create_access_token, get_current_actor
from app.core.settings import get_settings

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login")
def login(body: LoginRequest):
    if not authenticate_admin(body.username, body.password):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = create_access_token(body.username)
    settings = get_settings()
    return {
        "access_token": token,
        "token_type": "bearer",
        "instance_id": settings.instance_id,
        "business_name": settings.business_name,
    }


@router.get("/me")
def me(actor: str = Depends(get_current_actor)):
    settings = get_settings()
    return {"actor": actor, "instance_id": settings.instance_id}
