"""Test tanpa jaringan: jawaban Gemini dipalsukan. Uji ke model asli: scripts/eval_parse_order.py."""
import json
from datetime import date
from types import SimpleNamespace

import httpx2
import pytest

from app.schemas.order import OrderDraft
from app.tools import parse_order as module
from app.tools.parse_order import ParseOrderError, parse_order
from scripts.eval_parse_order import DATA, differences, load

TODAY = date(2026, 12, 24)
JPG = b"\xff\xd8\xff\xe0isi"


def line(size, qty, action="isi", unit="pcs"):
    return {"size": size, "qty": qty, "unit": unit, "action": action}


def raw(**changes) -> dict:
    return {
        "customer_label": None, "template": "kaos", "fabric_type": "Combed 30s", "fabric_width_cm": 180,
        "needed_by": "2027-01-15", "size_lines": [line("M", 10)], "stated_total_qty": None,
        "needed_by_year_written": False,
        "stated_total_unit": None, "unsupported": [], **changes,
    }


class FakeClient:
    """Meniru client.models.generate_content dan mencatat permintaannya."""

    def __init__(self, answer):
        self.answer, self.request, self.models = answer, None, self

    def generate_content(self, **request):
        self.request = request
        if isinstance(self.answer, Exception):
            raise self.answer
        text = json.dumps(self.answer) if isinstance(self.answer, dict) else self.answer
        return SimpleNamespace(text=text)


def parse(**changes) -> OrderDraft:
    return parse_order("pesanan", today=TODAY, client=FakeClient(raw(**changes)))


def test_add_and_subtract_done_by_code():
    lines = [line("S", 30), line("M", 50), line("L", 40), line("XL", 10, "tambah"), line("M", 5, "kurang")]
    draft = parse(size_lines=lines, stated_total_qty=120, stated_total_unit="pcs")
    assert draft.size_qty.model_dump() == {"S": 30, "M": 45, "L": 40, "XL": 10, "XXL": 0}
    assert draft.stated_total == 120  # total tertulis tidak ikut diubah
    assert draft.missing_fields == [] and draft.warnings == []


def test_lusin_and_kodi():
    lines = [line("M", 4, unit="lusin"), line("L", 2, unit="kodi")]
    draft = parse(size_lines=lines, stated_total_qty=10, stated_total_unit="lusin")
    assert (draft.size_qty.M, draft.size_qty.L, draft.stated_total) == (48, 40, 120)


def test_later_amount_replaces_earlier():
    assert parse(size_lines=[line("M", 50), line("M", 40)]).size_qty.M == 40


def test_2xl_counts_as_xxl():
    draft = parse(size_lines=[line("2XL", 5), line("XXL", 3, "tambah")])
    assert draft.size_qty.XXL == 8 and draft.warnings == []


def test_empty_values_become_missing():
    draft = parse(template=None, fabric_type="  ", fabric_width_cm=None, needed_by=None, size_lines=[])
    assert draft.missing_fields == ["template_id", "fabric_type", "fabric_width_cm", "needed_by", "size_qty"]


@pytest.mark.parametrize(("changes", "field", "word"), [
    ({"fabric_width_cm": 20}, "fabric_width_cm", "20 cm"),
    ({"needed_by": "2020-01-01", "needed_by_year_written": True}, "needed_by", "sudah lewat"),
    ({"size_lines": [line("M", 5, "kurang")]}, "size_qty", "kurang dari nol"),
])
def test_impossible_values_are_dropped_with_warning(changes, field, word):
    draft = parse(**changes)
    assert field in draft.missing_fields
    assert word in draft.warnings[0]


def test_unsupported_items_are_not_lost():
    assert parse(unsupported=["3XL 5 pcs"]).warnings == ["Tidak bisa dicatat: 3XL 5 pcs"]


def test_request_has_photo_text_date_and_schema():
    client = FakeClient(raw())
    parse_order("tolong cepat", JPG, today=TODAY, client=client)
    photo, text = client.request["contents"].parts
    assert photo.inline_data.mime_type == "image/jpeg" and photo.inline_data.data == JPG
    assert "tolong cepat" in text.text
    config = client.request["config"]
    assert "Kamis, 2026-12-24" in config.system_instruction
    assert "size_lines" in config.response_json_schema["required"]


@pytest.mark.parametrize("args", [(), ("  ",), ("x" * 5001,), (None, b"GIF89a"), (None, JPG + b"0" * module.MAX_IMAGE_BYTES)])
def test_bad_input_rejected(args):
    with pytest.raises(ValueError):
        parse_order(*args, client=FakeClient(raw()))


@pytest.mark.parametrize("answer", ["", "bukan json", '{"template": "jaket"}', httpx2.ConnectTimeout("lama")])
def test_failures_become_parse_order_error(answer):
    with pytest.raises(ParseOrderError):
        parse_order("pesanan", client=FakeClient(answer))


def test_missing_api_key(monkeypatch):
    monkeypatch.setattr(module.settings, "gemini_api_key", "")
    with pytest.raises(ParseOrderError, match="GEMINI_API_KEY"):
        parse_order("pesanan")


def test_eval_data_has_five_texts_and_three_photos():
    _, cases = load()
    assert sum("text" in c for c in cases) == 5
    photos = [DATA / c["image"] for c in cases if "image" in c]
    assert len(photos) == 3 and all(p.read_bytes().startswith(b"\xff\xd8\xff") for p in photos)


def test_eval_notices_wrong_answer():
    _, cases = load()
    expect = cases[0]["expect"]
    good = OrderDraft(**{k: expect[k] for k in ("template_id", "fabric_width_cm", "needed_by", "size_qty", "stated_total")},
                      fabric_type="Combed 30s")
    assert differences(good, expect) == []
    assert differences(good.model_copy(update={"stated_total": 125}), expect)
    
def test_wrong_year_from_gemini_is_fixed():
    draft = parse(needed_by="2026-01-15")
    assert draft.needed_by == date(2027, 1, 15)
    assert draft.warnings == []
