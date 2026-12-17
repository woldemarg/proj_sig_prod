"""The analytics profile (05 §3.1; PL-54): one JSON object, its keys the parameters, `lineage` nested. A key outside
the shape is refused, so a profile that sets sparsification (`min_edge_weight`, `max_edges_per_concept`) is refused
until a measured edge count asks for it. `max_share_l2` is the largest share of the memberships (its concepts'
member counts summed) one level-2 community may hold (PL-124); it may be left out, and level 2 is then one detection
at `resolution_l2`."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeFloat, PositiveFloat


class Lineage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    theta: float = Field(gt=0, le=1)
    containment: float | None = Field(default=None, gt=0, le=1)  # unset: no merge or split is recorded
    size_change: NonNegativeFloat | None = None  # unset: no expansion or contraction is recorded


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    lambda_sem: NonNegativeFloat
    lambda_ent: NonNegativeFloat
    method: Literal["leiden"]
    hierarchy: Literal["aggregate"]
    resolution_l1: PositiveFloat
    resolution_l2: PositiveFloat
    max_share_l2: float | None = Field(default=None, gt=0, le=1)  # unset: one detection at `resolution_l2`
    warm_start: bool
    seed: int = Field(ge=0, lt=2**63)  # the library takes a 64-bit seed
    lineage: Lineage
