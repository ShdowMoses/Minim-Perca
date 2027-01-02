from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.schemas.order import OrderDraft


class ProductionParams(BaseModel):
    """Parameter milik pemilik (FR-20). Nilai bawaan adalah contoh untuk demo."""

    price_per_m: int | None = Field(default=None, gt=0, le=10_000_000,
                                    description="Kosong = harga pemasok langganan untuk kain ini")
    end_allowance_cm: float = Field(default=2, ge=0, le=50)
    buffer_pct: float = Field(default=3, ge=0, le=50)
    max_layers: int = Field(default=20, ge=1, le=200)
    max_marker_len_m: float = Field(default=10, gt=0, le=30)
    consumption_m_per_piece: float | None = Field(
        default=None, gt=0, le=10, description="Pembanding cara manual (BR-06). Kosong = tanpa pembanding",
    )


class RunCreate(BaseModel):
    order: OrderDraft
    params: ProductionParams = Field(default_factory=ProductionParams)

    @model_validator(mode="after")
    def order_is_complete(self):
        if self.order.missing_fields:
            raise ValueError(f"Data pesanan belum lengkap: {', '.join(self.order.missing_fields)}")
        return self


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def reject_needs_reason(self):
        self.note = (self.note or "").strip() or None
        if self.decision == "reject" and not self.note:
            raise ValueError("Alasan penolakan wajib diisi supaya agen bisa menyusun ulang")
        return self
