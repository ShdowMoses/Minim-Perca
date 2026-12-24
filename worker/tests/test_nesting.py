import os
import shutil

import pytest
from pydantic import ValidationError

from nesting import NestingError, NestingRequest, run_nesting, verify

BIN = os.environ.get("SPARROW_BIN", "sparrow")
needs_sparrow = pytest.mark.skipif(not shutil.which(BIN), reason="binary sparrow tidak ada")
RECT = [(0, 0), (700, 0), (700, 500), (0, 500)]


def request(**kw):
    data = dict(job_id="uji-1", fabric_width_mm=1500, max_marker_length_mm=6000,
                time_limit_s=3, pieces=[{"piece_id": "M-depan", "points": RECT, "quantity": 4}])
    return NestingRequest(**{**data, **kw})


@needs_sparrow
def test_hasil_valid():
    out = run_nesting(request(), BIN)
    assert len(out["placements"]) == 4
    assert 0 < out["efficiency_pct"] <= 100


def test_salah_ketik_ditolak():
    with pytest.raises(ValidationError):
        request(spacing=5)


def test_nama_berbahaya_ditolak():
    with pytest.raises(ValidationError):
        request(job_id="../../x")


@needs_sparrow
@pytest.mark.parametrize("kw,code", [
    ({"max_marker_length_mm": 100}, "MARKER_TOO_LONG"),
    ({"fabric_width_mm": 500}, "SPARROW_FAILED"),
    ({"pieces": [{"piece_id": "x", "points": [(0, 0), (9, 9), (9, 0), (0, 9)], "quantity": 1}]}, "INVALID_PIECE"),
])
def test_kegagalan(kw, code):
    with pytest.raises(NestingError) as e:
        run_nesting(request(**kw), BIN)
    assert e.value.code == code


def test_hasil_bertumpuk_ditolak():
    req = request(pieces=[{"piece_id": "M-depan", "points": RECT, "quantity": 2}])
    at_origin = {"item_id": 0, "transformation": {"rotation": 0, "translation": [0, 0]}}
    fake = {"strip_width": 1000, "layout": {"placed_items": [at_origin, at_origin]}}
    with pytest.raises(NestingError) as e:
        verify(req, fake)
    assert e.value.code == "COLLISION"
