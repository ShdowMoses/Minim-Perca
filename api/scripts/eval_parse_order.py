"""Menguji parse_order ke Gemini sungguhan dengan 5 teks dan 3 foto nota sintetis.

Butuh GEMINI_API_KEY di api/.env. Jalankan dari folder api:
    python -m scripts.eval_parse_order
"""
import json
import sys
from datetime import date
from pathlib import Path

from app.schemas.order import OrderDraft
from app.tools.parse_order import ParseOrderError, parse_order

DATA = Path(__file__).resolve().parents[1] / "tests" / "data" / "orders"
EXACT = ("template_id", "fabric_width_cm", "needed_by", "size_qty", "stated_total")


def load() -> tuple[date, list[dict]]:
    data = json.loads((DATA / "cases.json").read_text(encoding="utf-8"))
    return date.fromisoformat(data["today"]), data["cases"]


def differences(draft: OrderDraft, expect: dict) -> list[str]:
    """Field pasti harus sama persis. Teks bebas cukup memuat kata kuncinya."""
    got = draft.model_dump(mode="json")
    diffs = [f"{k}: {got[k]}, seharusnya {expect[k]}" for k in EXACT if got[k] != expect[k]]
    for key, text in (
        ("fabric_words", got["fabric_type"] or ""),
        ("customer_words", got["customer_label"] or ""),
        ("warning_words", " ".join(got["warnings"])),
    ):
        diffs += [f"{key}: '{w}' tidak ada di '{text}'" for w in expect[key] if w not in text.lower()]
    if not expect["customer_words"] and got["customer_label"]:
        diffs.append(f"customer_label: '{got['customer_label']}', seharusnya kosong")
    if not expect["warning_words"] and got["warnings"]:
        diffs.append(f"warnings: {got['warnings']}, seharusnya kosong")
    return diffs


def main() -> int:
    today, cases = load()
    passed = 0
    for case in cases:
        image = (DATA / case["image"]).read_bytes() if "image" in case else None
        try:
            diffs = differences(parse_order(case.get("text"), image, today=today), case["expect"])
        except ParseOrderError as e:
            diffs = [f"{e} ({e.__cause__})" if e.__cause__ else str(e)]
        passed += not diffs
        print(f"{'LULUS' if not diffs else 'GAGAL'}  {case['id']}")
        for d in diffs:
            print(f"         {d}")
    print(f"\n{passed} dari {len(cases)} lulus")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    sys.exit(main())
