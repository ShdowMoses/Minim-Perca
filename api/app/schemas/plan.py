from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.pattern import Size

class Lay(BaseModel):
    """Satu hamparan: satu marker (rasio ukuran) yang dipotong sebanyak `layers` lapis."""

    ratio: dict[Size, int]
    layers: int = Field(ge=1)
    est_marker_length_m: float = Field(description="Perkiraan dari luas, BUKAN hasil nesting")


class PlanOption(BaseModel):
    id: str
    title: str
    lays: list[Lay]


class LayResult(BaseModel):
    """Hasil nesting satu hamparan, masukan untuk perhitungan kain."""

    model_config = ConfigDict(extra="forbid")

    marker_length_mm: float = Field(gt=0)
    layers: int = Field(ge=1)


class FabricCost(BaseModel):
    fabric_m: Decimal
    cost_rp: int
    baseline_m: Decimal | None = None
    saved_m: Decimal | None = Field(default=None, description="Negatif = lebih boros dari manual")
    saved_rp: int | None = None