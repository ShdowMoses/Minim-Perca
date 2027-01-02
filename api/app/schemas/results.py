"""Kontrak rencana untuk peninjauan pemilik sebelum gerbang persetujuan."""
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.schemas.order import PatternTemplateId, SizeQty
from app.schemas.pattern import Size


class MarkerSummary(BaseModel):
    marker_id: UUID
    length_mm: float
    efficiency_pct: float


class Placement(BaseModel):
    piece_id: str
    rotation: Literal[0, 180]
    points: list[tuple[float, float]]


class MarkerDetail(MarkerSummary):
    lay_id: UUID
    fabric_width_mm: float
    placements: list[Placement]
    locked_at: datetime | None


class PlannedLay(BaseModel):
    lay_id: UUID
    position: int
    ratio: dict[Size, int]
    layers: int
    est_marker_length_m: float
    marker: MarkerSummary


class CostSummary(BaseModel):
    fabric_m: str
    cost_rp: int
    baseline_m: str | None
    saved_m: str | None
    saved_rp: int | None
    saved_pct: float | None


class ReadyOption(BaseModel):
    id: Literal["A", "B", "C"]
    option_id: UUID
    title: str
    version: int
    status: Literal["ready"]
    efficiency_pct: float
    cost: CostSummary
    lays: list[PlannedLay]
    approval: None = None


class OptionError(BaseModel):
    id: str
    option_id: UUID
    code: str


class ProductionPlan(BaseModel):
    run_id: UUID
    order_id: UUID
    order_label: str
    order_version: int
    template_id: PatternTemplateId
    template_label: str
    fabric_type: str
    fabric_width_cm: float
    size_qty: SizeQty
    price_per_m: int
    end_allowance_cm: float
    buffer_pct: float
    consumption_m_per_piece: float | None
    options: list[ReadyOption]
    option_errors: list[OptionError]
