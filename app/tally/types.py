from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Generic, Optional, TypeVar, Union

T = TypeVar("T")


@dataclass
class TallyConnectionConfig:
    host: str = "localhost"
    port: int = 9000
    company: Optional[str] = None
    use_https: bool = False
    timeout_ms: int = 60_000
    # injectable for tests
    transport: Any = None


@dataclass
class TallyConnectionStatus:
    reachable: bool
    message: str
    target: str
    latency_ms: Optional[int] = None
    company: Optional[str] = None
    code: Optional[str] = None


@dataclass
class TallyOk(Generic[T]):
    ok: bool = True
    data: T = None  # type: ignore
    price_error: Optional[str] = None


@dataclass
class TallyErr:
    ok: bool = False
    reachable: bool = False
    error: str = ""
    code: Optional[str] = None


TallyResult = Union[TallyOk[T], TallyErr]


@dataclass
class TallyStockEntry:
    name: str
    qty: float
    price: Optional[float] = None
    parent: Optional[str] = None
    unit: Optional[str] = None


@dataclass
class TallyLedger:
    name: str
    parent: Optional[str] = None
    opening_balance: Optional[float] = None
    closing_balance: Optional[float] = None
    gstin: Optional[str] = None
    phone: Optional[str] = None
    email: Optional[str] = None


@dataclass
class TallyImportResult:
    created: int = 0
    altered: int = 0
    deleted: int = 0
    ignored: int = 0
    combined: int = 0
    errors: int = 0
    exceptions: int = 0
    last_voucher_id: Optional[str] = None
    messages: list[str] = field(default_factory=list)


@dataclass
class TallyVoucherLine:
    stock_item_name: str
    quantity: float
    rate: float
    amount: float
    unit: str = "pcs"


@dataclass
class TallyLedgerEntry:
    ledger_name: str
    amount: float  # positive = debit, negative = credit


@dataclass
class TallyVoucherInput:
    voucher_type: str
    date: str  # YYYYMMDD
    party_ledger_name: str
    lines: list[TallyVoucherLine]
    voucher_number: Optional[str] = None
    narration: Optional[str] = None
    reference: Optional[str] = None
    ledger_entries: list[TallyLedgerEntry] = field(default_factory=list)
