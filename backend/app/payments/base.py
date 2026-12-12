from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Payment, Receipt

REVIEW_JOB = "payments.review"
NOTICE_JOB = "payments.notice"
VERIFY_JOB = "payments.verify"


@dataclass(frozen=True, slots=True)
class Checkout:
    user_id: int
    amount: int
    key: str
    order_id: int | None = None
    deadline: datetime | None = None
    resume_order_id: int | None = None


@dataclass(frozen=True, slots=True)
class ReceiptImage:
    sha256: str
    data: bytes = field(repr=False)
    source_signals: tuple[str, ...] = ()


class PaymentProvider(Protocol):
    key: str

    async def create(self, session: AsyncSession, request: Checkout) -> Payment: ...

    async def handle_user_submission(
        self,
        session: AsyncSession,
        payment: Payment,
        image: ReceiptImage,
    ) -> Receipt: ...

    async def handle_callback(
        self,
        session: AsyncSession,
        headers: Mapping[str, str],
        body: bytes,
    ) -> None: ...
