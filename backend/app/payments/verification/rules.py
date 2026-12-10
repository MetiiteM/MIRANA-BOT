from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.money import MAX_RIAL
from app.payments.verification.parser import ReceiptFields


class Signal(StrEnum):
    AMOUNT_MISSING = "amount_missing"
    AMOUNT_MISMATCH = "amount_mismatch"
    CARD_MISSING = "card_missing"
    CARD_PARTIAL = "card_partial"
    CARD_MISMATCH = "card_mismatch"
    TIME_MISSING = "time_missing"
    TIME_MISMATCH = "time_mismatch"
    STATUS_UNCONFIRMED = "status_unconfirmed"
    TRACKING_MISSING = "tracking_missing"
    DUPLICATE_SHA = "duplicate_sha"
    DUPLICATE_IMAGE = "duplicate_image"
    DUPLICATE_TRACKING = "duplicate_tracking"
    DUPLICATE_AMOUNT_TIME = "duplicate_amount_time"
    LOW_CONFIDENCE = "low_confidence"
    PIPELINE_FAILED = "pipeline_failed"
    RESTRICTION = "active_restriction"
    EDITING_SOFTWARE = "editing_software"
    METADATA_UNREADABLE = "metadata_unreadable"
    UNUSUAL_ASPECT = "unusual_aspect"
    LOW_VISUAL_DETAIL = "low_visual_detail"
    COMPRESSION_VARIATION = "compression_variation"
    NEW_USER = "new_user"
    LIMITED_HISTORY = "limited_history"
    LOW_TRUST = "low_trust"
    HIGH_VALUE = "high_value"


_WEIGHTS = {
    Signal.AMOUNT_MISSING: 30,
    Signal.AMOUNT_MISMATCH: 45,
    Signal.CARD_MISSING: 25,
    Signal.CARD_PARTIAL: 15,
    Signal.CARD_MISMATCH: 45,
    Signal.TIME_MISSING: 20,
    Signal.TIME_MISMATCH: 40,
    Signal.STATUS_UNCONFIRMED: 35,
    Signal.TRACKING_MISSING: 20,
    Signal.DUPLICATE_SHA: 100,
    Signal.DUPLICATE_IMAGE: 60,
    Signal.DUPLICATE_TRACKING: 70,
    Signal.DUPLICATE_AMOUNT_TIME: 60,
    Signal.LOW_CONFIDENCE: 25,
    Signal.PIPELINE_FAILED: 100,
    Signal.RESTRICTION: 45,
    Signal.EDITING_SOFTWARE: 16,
    Signal.METADATA_UNREADABLE: 8,
    Signal.UNUSUAL_ASPECT: 6,
    Signal.LOW_VISUAL_DETAIL: 16,
    Signal.COMPRESSION_VARIATION: 10,
    Signal.NEW_USER: 10,
    Signal.LIMITED_HISTORY: 12,
    Signal.LOW_TRUST: 12,
    Signal.HIGH_VALUE: 16,
}


def default_weight(signal: Signal) -> int:
    return _WEIGHTS[signal]


IMAGE_SIGNALS = frozenset(
    {
        Signal.EDITING_SOFTWARE,
        Signal.METADATA_UNREADABLE,
        Signal.UNUSUAL_ASPECT,
        Signal.LOW_VISUAL_DETAIL,
        Signal.COMPRESSION_VARIATION,
    }
)
DUPLICATES = frozenset(
    {
        Signal.DUPLICATE_SHA,
        Signal.DUPLICATE_IMAGE,
        Signal.DUPLICATE_TRACKING,
        Signal.DUPLICATE_AMOUNT_TIME,
    }
)
_HARD = frozenset(Signal) - IMAGE_SIGNALS
type Score = Annotated[int, Field(ge=0, le=100)]
type Amount = Annotated[int, Field(ge=0, le=MAX_RIAL)]


class RiskPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)
    min_confidence: Annotated[int, Field(ge=80, le=100)] = 90
    auto_max_rial: Amount = 0
    auto_score_limit: Annotated[int, Field(ge=0, le=30)] = 8
    high_value_rial: Amount = 5_000_000
    min_account_days: Annotated[int, Field(ge=1, le=365)] = 7
    min_manual_approvals: Annotated[int, Field(ge=1, le=1000)] = 3
    min_trust: Annotated[int, Field(ge=0, le=1000)] = 0
    phash_distance: Annotated[int, Field(ge=0, le=12)] = 5
    strike_limit: Annotated[int, Field(ge=1, le=100)] = 3
    restriction_hours: Annotated[int, Field(ge=1, le=720)] = 24
    weights: dict[str, Score] = Field(default_factory=dict)

    @field_validator("weights")
    @classmethod
    def known_signals(cls, value: dict[str, int]) -> dict[str, int]:
        if value.keys() - {signal.value for signal in Signal}:
            raise ValueError("Unknown receipt risk flag.")
        return value


@dataclass(frozen=True, slots=True)
class Expected:
    amount: int
    card: str = field(repr=False)
    opens: datetime
    expires: datetime
    submitted: datetime
    account_since: datetime
    trust: int
    manual_approvals: int
    restricted: bool = False


@dataclass(frozen=True, slots=True)
class Assessment:
    flags: tuple[Signal, ...]
    score: int
    eligible: bool


def assess(
    fields: ReceiptFields,
    expected: Expected,
    policy: RiskPolicy,
    signals: frozenset[Signal] = frozenset(),
) -> Assessment:
    flags = set(signals)
    if fields.amount is None:
        flags.add(Signal.AMOUNT_MISSING)
    elif fields.amount.value != expected.amount:
        flags.add(Signal.AMOUNT_MISMATCH)
    if fields.destination is None:
        flags.add(Signal.CARD_MISSING)
    elif fields.destination.value == expected.card[-4:]:
        flags.add(Signal.CARD_PARTIAL)
    elif fields.destination.value != expected.card:
        flags.add(Signal.CARD_MISMATCH)
    if fields.timestamp is None:
        flags.add(Signal.TIME_MISSING)
    else:
        stamp = fields.timestamp.value
        if stamp.at < expected.opens or stamp.at + timedelta(seconds=stamp.precision_seconds) > min(
            expected.expires,
            expected.submitted,
        ):
            flags.add(Signal.TIME_MISMATCH)
    if fields.successful is None or not fields.successful.value:
        flags.add(Signal.STATUS_UNCONFIRMED)
    if fields.tracking is None:
        flags.add(Signal.TRACKING_MISSING)
    required = (
        fields.amount,
        fields.destination,
        fields.timestamp,
        fields.successful,
        fields.tracking,
    )
    if any(
        reading is not None and reading.confidence < policy.min_confidence for reading in required
    ):
        flags.add(Signal.LOW_CONFIDENCE)
    if expected.submitted - expected.account_since < timedelta(days=policy.min_account_days):
        flags.add(Signal.NEW_USER)
    if expected.manual_approvals < policy.min_manual_approvals:
        flags.add(Signal.LIMITED_HISTORY)
    if expected.trust < policy.min_trust:
        flags.add(Signal.LOW_TRUST)
    if expected.restricted:
        flags.add(Signal.RESTRICTION)
    if policy.high_value_rial and expected.amount >= policy.high_value_rial:
        flags.add(Signal.HIGH_VALUE)
    score = min(100, sum(policy.weights.get(flag, _WEIGHTS[flag]) for flag in flags))
    eligible = (
        not (flags & _HARD)
        and 0 < expected.amount <= policy.auto_max_rial
        and score <= policy.auto_score_limit
    )
    return Assessment(tuple(sorted(flags)), score, eligible)
