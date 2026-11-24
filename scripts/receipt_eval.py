"""Evaluate receipt verification against a local labeled corpus."""

import argparse
import asyncio
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter, ValidationError

from app.core.config import Settings
from app.core.money import MAX_RIAL
from app.payments.receipts import MAX_UPLOAD_BYTES, sanitize
from app.payments.verification.image import inspect
from app.payments.verification.ocr import OcrProvider, Tesseract
from app.payments.verification.parser import parse
from app.payments.verification.rules import IMAGE_SIGNALS, Expected, RiskPolicy, Signal, assess


class Case(BaseModel):
    file: str
    amount_rial: Annotated[int, Field(gt=0, le=MAX_RIAL)]
    destination: Annotated[str, Field(pattern=r"^[0-9]{16}$", repr=False)]
    window_start: AwareDatetime
    window_end: AwareDatetime
    should_accept: bool


def read_image(folder: Path, name: str) -> bytes:
    path = (folder / name).resolve()
    if not path.is_relative_to(folder):
        raise ValueError("Receipt path is outside the sample directory.")
    with path.open("rb") as receipt:
        return receipt.read(MAX_UPLOAD_BYTES + 1)


async def evaluate(
    folder: Path,
    cases: list[Case],
    ocr: OcrProvider,
    policy: RiskPolicy,
) -> dict[str, int | float | None]:
    counts: Counter[str] = Counter()
    hashes: set[str] = set()
    appearances: set[int] = set()
    tracks: set[str] = set()
    transfers: set[tuple[int, str]] = set()
    for case in cases:
        accepted = False
        try:
            encoded = await sanitize(await asyncio.to_thread(read_image, folder, case.file))
            hash_value, visual = await asyncio.to_thread(inspect, encoded.data)
            fields = parse(await ocr.read(encoded.data))
            numeric_hash = int(hash_value, 16)
            track = fields.tracking.value if fields.tracking else None
            transfer = None
            if fields.amount and fields.timestamp:
                minute = fields.timestamp.value.at.replace(second=0, microsecond=0)
                transfer = (fields.amount.value, minute.isoformat())
            flags = {flag for flag in IMAGE_SIGNALS if flag in (*encoded.source_signals, *visual)}
            if encoded.sha256 in hashes:
                flags.add(Signal.DUPLICATE_SHA)
            if any(
                (numeric_hash ^ previous).bit_count() <= policy.phash_distance
                for previous in appearances
            ):
                flags.add(Signal.DUPLICATE_IMAGE)
            if track in tracks:
                flags.add(Signal.DUPLICATE_TRACKING)
            if transfer in transfers:
                flags.add(Signal.DUPLICATE_AMOUNT_TIME)
            expected = Expected(
                case.amount_rial,
                case.destination,
                case.window_start,
                case.window_end,
                case.window_end,
                case.window_start - timedelta(days=policy.min_account_days + 1),
                policy.min_trust,
                policy.min_manual_approvals,
            )
            accepted = assess(fields, expected, policy, frozenset(flags)).eligible
            hashes.add(encoded.sha256)
            appearances.add(numeric_hash)
            if track is not None:
                tracks.add(track)
            if accepted and transfer is not None:
                transfers.add(transfer)
        except Exception:
            counts["analysis_failures"] += 1
        outcome = "accept" if accepted else "reject"
        prefix = "true" if accepted == case.should_accept else "false"
        counts[f"{prefix}_{outcome}"] += 1
    rejected_cases = counts["true_reject"] + counts["false_accept"]
    return {
        "samples": len(cases),
        "true_accept": counts["true_accept"],
        "true_reject": counts["true_reject"],
        "false_accept": counts["false_accept"],
        "false_reject": counts["false_reject"],
        "analysis_failures": counts["analysis_failures"],
        "accuracy": (counts["true_accept"] + counts["true_reject"]) / len(cases) if cases else None,
        "false_accept_rate": counts["false_accept"] / rejected_cases if rejected_cases else None,
    }


def main() -> None:
    arguments = argparse.ArgumentParser(description=__doc__)
    arguments.add_argument("folder", type=Path)
    arguments.add_argument(
        "--labels", type=Path, help="Defaults to labels.json in the sample directory."
    )
    arguments.add_argument("--tesseract", type=Path)
    arguments.add_argument("--policy", type=Path)
    args = arguments.parse_args()
    folder = args.folder.resolve()
    labels = args.labels or folder / "labels.json"
    try:
        cases = TypeAdapter(list[Case]).validate_json(labels.read_bytes())
        policy = (
            RiskPolicy.model_validate_json(args.policy.read_bytes())
            if args.policy
            else RiskPolicy(
                auto_max_rial=5_000_000,
            )
        )
        if not cases or any(case.window_end <= case.window_start for case in cases):
            raise ValueError("Invalid labels.")
    except (OSError, ValueError, ValidationError):
        arguments.error("Supply a labeled corpus with nonempty samples and valid payment windows.")
    provider = Tesseract(args.tesseract or Settings().tesseract_path)
    print(json.dumps(asyncio.run(evaluate(folder, cases, provider, policy)), indent=2))


if __name__ == "__main__":
    main()
