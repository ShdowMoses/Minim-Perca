from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, computed_field


class PatternTemplateId(StrEnum):
    KAOS = "kaos"
    KEMEJA = "kemeja"
    ROK = "rok"


class SizeQty(BaseModel):
    S: int = Field(default=0, ge=0)
    M: int = Field(default=0, ge=0)
    L: int = Field(default=0, ge=0)
    XL: int = Field(default=0, ge=0)
    XXL: int = Field(default=0, ge=0)

    def total(self) -> int:
        return self.S + self.M + self.L + self.XL + self.XXL


class OrderDraft(BaseModel):
    """Hasil parse_order. Nilai yang tidak tertulis di pesanan = null, jangan ditebak."""

    model_config = ConfigDict(str_strip_whitespace=True)

    customer_label: str | None = None
    template_id: PatternTemplateId | None = None
    fabric_type: str | None = None
    fabric_width_cm: float | None = Field(default=None, ge=50, le=320)
    needed_by: date | None = None
    size_qty: SizeQty = Field(default_factory=SizeQty)
    stated_total: int | None = Field(
        default=None,
        ge=0,
        description="Total yang TERTULIS di pesanan. Jangan dihitung dari rincian ukuran.",
    )
    warnings: list[str] = Field(
        default_factory=list,
        description="Isi pesanan yang tidak bisa dicatat, misalnya ukuran 3XL. Tampilkan ke pemilik.",
    )

    @computed_field
    @property
    def missing_fields(self) -> list[str]:
        names = ("template_id", "fabric_type", "fabric_width_cm", "needed_by")
        missing = [n for n in names if not getattr(self, n)]
        if self.size_qty.total() == 0:
            missing.append("size_qty")
        return missing
