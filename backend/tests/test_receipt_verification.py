from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO

import pytest
from PIL import Image, PngImagePlugin

from app.payments.receipts import sanitize
from app.payments.verification.ocr import Line, parse_tsv
from app.payments.verification.parser import Reading, Stamp, normalize, parse
from app.payments.verification.rules import DUPLICATES, Expected, RiskPolicy, Signal, assess

CARD = "9999999999990001"
INSTANT = datetime(2026, 11, 24, 10, 52, 5, tzinfo=UTC)
LINES = [
    Line("مبلغ ۵۰٬۰۰۰٫۱ تومان", 98),
    Line("کارت مقصد ۹۹۹۹-۹۹۹۹-۹۹۹۹-۰۰۰۱", 96),
    Line("کارت مبدأ **** ٠٠٢٣", 92),
    Line("تاریخ ۱۴۰۵/۰۹/۰۳", 97),
    Line("ساعت ١٤:٢٢:٠٥", 98),
    Line("وضعیت موفق", 99),
    Line("شماره پیگیری ٨٤٠٢٥٢١٣١٧٠٩", 97),
]


def test_persian_arabic_digits_and_jalali_timestamp() -> None:
    assert normalize("١٢۳۴\u200c كارت") == "1234 کارت"
    fields = parse(LINES)
    assert fields.amount == Reading(500001, 98)
    assert fields.destination == Reading(CARD, 96)
    assert fields.source_last4 == Reading("0023", 92)
    assert fields.timestamp == Reading(Stamp(INSTANT, 1), 97)
    assert fields.successful == Reading(True, 99)
    assert fields.tracking == Reading("840252131709", 97)


def test_fields_handle_ambiguity_bad_units_and_negative_status() -> None:
    fields = parse(
        [
            Line("Amount 12,34 IRR", 96),
            Line("Amount 100", 96),
            Line("Date 2026/13/08 Time 15:29", 99),
            Line("Transfer not successful", 98),
            Line("Destination 9999-9999-9999-0001", 99),
            Line("Destination 9999-9999-9999-0002", 99),
        ]
    )
    assert fields.amount is None and fields.timestamp is None and fields.destination is None
    assert fields.successful == Reading(False, 98)
    assert parse([Line("Date 2026/11/24 14:22", 90)]).timestamp == Reading(
        Stamp(INSTANT.replace(second=0), 60),
        90,
    )
    assert parse([*LINES, Line("Amount 100,002 rial", 92)]).amount is None
    assert parse([Line("ریال ۵۰۰٬۰۰۱ مبلغ", 96)]).amount == Reading(500001, 96)
    assert parse([Line("Amount -500001 IRR", 98)]).amount is None


def test_tesseract_word_rows_preserve_minimum_relevant_confidence() -> None:
    raw = (
        "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
        "5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t98.5\tAmount\n"
        "5\t1\t1\t1\t1\t2\t10\t0\t10\t10\t89.3\t500001\n"
        "5\t1\t1\t1\t1\t3\t20\t0\t10\t10\t95.2\tIRR\n"
    )
    assert parse(parse_tsv(raw.encode())).amount == Reading(500001, 89)


def expected() -> Expected:
    return Expected(
        500001,
        CARD,
        INSTANT - timedelta(seconds=10),
        INSTANT + timedelta(minutes=5),
        INSTANT + timedelta(minutes=2),
        INSTANT - timedelta(days=30),
        2,
        6,
    )


def test_hard_checks_hold_even_if_their_configured_weight_is_zero() -> None:
    clean = parse(LINES)
    gate = RiskPolicy(
        auto_max_rial=1_000_000, weights={key.value: 0 for key in Signal}, min_trust=1
    )
    assert assess(clean, expected(), gate).eligible
    assert not assess(clean, expected(), RiskPolicy()).eligible
    cases = (
        (replace(clean, amount=None), Signal.AMOUNT_MISSING),
        (replace(clean, amount=Reading(1, 99)), Signal.AMOUNT_MISMATCH),
        (replace(clean, destination=None), Signal.CARD_MISSING),
        (replace(clean, destination=Reading("0001", 99)), Signal.CARD_PARTIAL),
        (replace(clean, destination=Reading("9999999999990002", 99)), Signal.CARD_MISMATCH),
        (replace(clean, timestamp=None), Signal.TIME_MISSING),
        (
            replace(clean, timestamp=Reading(Stamp(INSTANT - timedelta(minutes=1), 1), 99)),
            Signal.TIME_MISMATCH,
        ),
        (
            replace(clean, timestamp=Reading(Stamp(INSTANT + timedelta(seconds=115), 60), 99)),
            Signal.TIME_MISMATCH,
        ),
        (replace(clean, successful=Reading(False, 99)), Signal.STATUS_UNCONFIRMED),
        (replace(clean, tracking=None), Signal.TRACKING_MISSING),
        (replace(clean, amount=Reading(500001, 79)), Signal.LOW_CONFIDENCE),
    )
    for fields, flag in cases:
        result = assess(fields, expected(), gate)
        assert not result.eligible and result.score == 0 and flag in result.flags
    for flag in (*DUPLICATES, Signal.PIPELINE_FAILED):
        result = assess(clean, expected(), gate, frozenset({flag}))
        assert not result.eligible and flag in result.flags
    for profile, flag in (
        (replace(expected(), manual_approvals=0), Signal.LIMITED_HISTORY),
        (replace(expected(), trust=0), Signal.LOW_TRUST),
        (replace(expected(), restricted=True), Signal.RESTRICTION),
        (replace(expected(), account_since=INSTANT), Signal.NEW_USER),
    ):
        result = assess(clean, profile, gate)
        assert not result.eligible and flag in result.flags
    high_value = assess(clean, expected(), gate.model_copy(update={"high_value_rial": 500001}))
    assert not high_value.eligible and Signal.HIGH_VALUE in high_value.flags


@pytest.mark.asyncio
async def test_editor_metadata_contributes_risk_and_is_stripped() -> None:
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("Software", "Adobe Photoshop")
    metadata.add_text("Comment", "synthetic comment")
    with BytesIO() as file, Image.new("RGB", (128, 128), "white") as image:
        image.save(file, "PNG", pnginfo=metadata)
        normalized = await sanitize(file.getvalue())
    assert normalized.source_signals == ("editing_software",)
    assert b"Photoshop" not in normalized.data and b"synthetic comment" not in normalized.data
    outcome = assess(
        parse(LINES),
        expected(),
        RiskPolicy(auto_max_rial=1_000_000),
        frozenset({Signal.EDITING_SOFTWARE}),
    )
    assert outcome.score == 16 and not outcome.eligible
