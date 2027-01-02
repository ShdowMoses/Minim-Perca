from typing import Literal
from uuid import UUID

from pydantic import BaseModel


class Workshop(BaseModel):
    id: UUID
    name: str
    city: str | None
    end_allowance_cm: float
    buffer_pct: float
    max_layers: int
    max_marker_len_m: float
    spacing_mm: float
    edge_margin_mm: float
    time_limit_s: int
    version: int


class Profile(BaseModel):
    user_id: UUID
    display_name: str
    role: Literal["owner", "cutter"]
    active: bool
    version: int
    workshop_id: UUID
    workshop: Workshop | None
