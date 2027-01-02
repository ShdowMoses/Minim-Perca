"""Kontrak koreksi pemilik. Hasil ekstraksi tidak menentukan identitas atau status."""
from datetime import date, datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator, model_validator

from app.schemas.order import OrderDraft, PatternTemplateId, SizeQty
from app.schemas.workshop import Label, PositiveInt32, Width


class Quantities(SizeQty):
    model_config = ConfigDict(extra="forbid", strict=True)

    @model_validator(mode="after")
    def bounded(self) -> Self:
        if self.total() > 5000:
            raise ValueError("Maksimal 5.000 potong.")
        return self


Goal = Annotated[str, Field(min_length=1, max_length=1000, pattern=r"^[^\x00]+$")]
Version = Annotated[PositiveInt32, Field(strict=True)]


class OrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    customer_label: Label | None = None
    template_id: PatternTemplateId | None = None
    fabric_type: Label | None = None
    fabric_width_cm: Annotated[Width, Field(strict=True)] | None = None
    needed_by: date | None = None
    stated_total: StrictInt | None = Field(None, ge=0, le=2147483647)
    size_qty: Quantities = Field(default_factory=Quantities)
    goal: Goal | None = None
    confirm_total: StrictBool = False

    @field_validator("needed_by", mode="before")
    @classmethod
    def calendar_date(cls, value):
        if value is not None and not isinstance(value, date):
            if not isinstance(value, str) or len(value) != 10 or value[4] != "-" or value[7] != "-":
                raise ValueError("Tanggal harus YYYY-MM-DD.")
        return value

    @model_validator(mode="after")
    def require_input(self) -> Self:
        if not self.model_fields_set - {"expected_version"}:
            raise ValueError("Isi sedikitnya satu kolom.")
        return self


class OrderPatch(OrderInput):
    expected_version: Version


class Order(OrderDraft):
    order_id: UUID
    order_label: str
    goal: str | None
    version: int
    status: str
    total_qty: int
    total_mismatch: bool
    total_confirmed: bool
    active_run_id: UUID | None = None
    locked_option_id: UUID | None = None
    created_at: datetime
    updated_at: datetime


class OrderSummary(BaseModel):
    order_id: UUID
    order_label: str
    version: int
    status: str
    total_qty: int
    needed_by: date | None
    created_at: datetime


class OrderPage(BaseModel):
    items: list[OrderSummary]
    next_cursor: UUID | None


class StartRun(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    expected_version: Version
    goal: Goal | None = None
    supplier_id: UUID | None = None
    max_options: StrictInt = Field(3, ge=1, le=3)
    parent_run_id: UUID | None = None
    reason_code: Literal["other_supplier", "other_option", "retry"] | None = None

    @model_validator(mode="after")
    def require_parent(self) -> Self:
        if self.reason_code and not self.parent_run_id:
            raise ValueError("Alasan hanya untuk perencanaan ulang.")
        return self


class JobProgress(BaseModel):
    job_id: UUID
    status: str
    progress: int


class Run(BaseModel):
    run_id: UUID
    order_id: UUID
    order_version: int
    kind: Literal["production"] = "production"
    orchestrator: Literal["deterministic"] = "deterministic"
    status: str = "queued"
    current_step: str | None = None
    progress: int = 0
    jobs: list[JobProgress] = Field(default_factory=list)
    plan_available: bool = False
    error: str | None = None
    last_event_id: int = 1
