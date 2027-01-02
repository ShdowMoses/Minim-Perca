"""Input pengelolaan workshop dan penawaran harga per meter."""
from typing import Annotated, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator


Label = Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[^\x00]+$")]
PositiveInt32 = Annotated[int, Field(gt=0, le=2147483647)]
Price = Annotated[int, Field(gt=0, le=9223372036854775807)]
Width = Annotated[float, Field(ge=50, le=320)]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True,
                              allow_inf_nan=False)


class _Patch(_Input):
    expected_version: PositiveInt32

    @model_validator(mode="after")
    def check_changes(self) -> Self:
        fields = self.model_fields_set - {"expected_version"}
        if not fields:
            raise ValueError("Perlu sedikitnya satu perubahan.")
        if any(getattr(self, field) is None for field in fields - {"city"}):
            raise ValueError("Hanya kota yang boleh dikosongkan.")
        return self

    def changes(self) -> dict:
        return self.model_dump(exclude_unset=True, exclude={"expected_version"})


class WorkshopPatch(_Patch):
    name: Label | None = None
    city: Label | None = None
    end_allowance_cm: float | None = Field(default=None, ge=0)
    buffer_pct: float | None = Field(default=None, ge=0)
    max_layers: PositiveInt32 | None = None
    max_marker_len_m: float | None = Field(default=None, gt=0)
    time_limit_s: int | None = Field(default=None, ge=1, le=300)


class SupplierCreate(_Input):
    name: Label
    fabric_type: Label
    width_cm: Width
    price_per_m: Price
    is_regular: bool = False


class SupplierPatch(_Patch):
    name: Label | None = None
    fabric_type: Label | None = None
    width_cm: Width | None = None
    price_per_m: Price | None = None
    is_regular: bool | None = None
    active: bool | None = None


class Supplier(BaseModel):
    id: UUID
    name: str
    fabric_type: str
    width_cm: float
    price_per_m: int
    is_regular: bool
    active: bool
    version: int


class SupplierList(BaseModel):
    items: list[Supplier]
