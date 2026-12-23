from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.order import PatternTemplateId

Size = Literal["S", "M", "L", "XL", "XXL"]


class PatternPiece(BaseModel):
    """Satu potongan pola, kampuh sudah termasuk."""

    name: str
    size: Size
    qty_per_set: int = Field(ge=1, description="Jumlah potongan ini untuk satu baju")
    polygon_mm: list[tuple[float, float]] = Field(description="Titik luar, sumbu y ke bawah")
    grain_angle_deg: int = Field(description="Arah serat: 90 = vertikal pada gambar pola")
    area_cm2: float = Field(description="Luas satu potongan")


class PatternSet(BaseModel):
    style: PatternTemplateId
    seam_allowance_cm: float
    pieces: list[PatternPiece]
