from __future__ import annotations

from typing import Protocol

from app.core.settings import get_settings
from app.models import Order


class ConfirmationGate(Protocol):
    """Pluggable gate: v1 staff confirm; later retail can use DirectConfirmationGate."""

    mode: str

    def may_create_voucher(self, order: Order) -> bool:
        ...

    def requires_staff_action(self) -> bool:
        ...


class StaffConfirmationGate:
    mode = "staff"

    def may_create_voucher(self, order: Order) -> bool:
        return order.status in {"staff_confirmed", "voucher_pending", "voucher_posted"}

    def requires_staff_action(self) -> bool:
        return True


class DirectConfirmationGate:
    """Future retail path — treat inbound paid/confirmed WC orders as voucher-ready.

    Not used in v1. Swapping this gate leaves the voucher poster unchanged.
    """

    mode = "direct"

    def may_create_voucher(self, order: Order) -> bool:
        return order.status in {
            "enquiry",
            "staff_confirmed",
            "voucher_pending",
            "voucher_posted",
        }

    def requires_staff_action(self) -> bool:
        return False


def get_confirmation_gate(mode: str | None = None) -> ConfirmationGate:
    settings = get_settings()
    chosen = (mode or settings.confirmation_mode or "staff").lower()
    if chosen == "direct":
        return DirectConfirmationGate()
    return StaffConfirmationGate()
