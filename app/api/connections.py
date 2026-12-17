from fastapi import APIRouter, Depends

from app.core.security import get_current_actor
from app.tally.client import create_tally_connector
from app.woocommerce.client import create_woocommerce_client

router = APIRouter(prefix="/connections", tags=["connections"])


@router.get("/tally")
def tally_status(_: str = Depends(get_current_actor)):
    status = create_tally_connector().test_connection()
    return {
        "reachable": status.reachable,
        "message": status.message,
        "target": status.target,
        "company": status.company,
        "latency_ms": status.latency_ms,
        "code": status.code,
    }


@router.get("/woocommerce")
def woo_status(_: str = Depends(get_current_actor)):
    status = create_woocommerce_client().test_connection()
    return {
        "reachable": status.reachable,
        "message": status.message,
        "target": status.target,
        "code": status.code,
    }
