from typing import Literal

from pydantic import BaseModel, Field

# Sama dengan MATERIALS dan SIZE_CLASSES di web/src/lib/offcut.ts
Material = Literal["Combed 30s", "Katun drill", "Katun poplin"]
SizeClass = Literal["kecil", "sedang", "besar"]


class OffcutDraft(BaseModel):
    """Usulan classify_offcut. null = tidak yakin, pemilik yang mengisi (FR-13)."""

    material: Material | None
    color: str | None
    size_class: SizeClass | None
    weight_kg: float | None = Field(description="Dari timbangan pemilik, bukan dari foto")
    ai_confidence: float = Field(ge=0, le=1)
