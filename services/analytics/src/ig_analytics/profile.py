"""The analytics profile (05 §3.1; PL-54): one JSON object, its keys the parameters, `lineage` nested. A key outside
the shape is refused, so a profile that sets sparsification (`min_edge_weight`, `max_edges_per_concept`) is refused
until a measured edge count asks for it. `max_share_l2` is the largest share of the memberships (its concepts'
member counts summed) one level-2 community may hold (PL-124); it may be left out, and level 2 is then one detection
at `resolution_l2`. `reference_concepts` is the width the resolutions are set for: a map of more concepts is detected
finer, level 2 at most `max_factor_l2` times, and its share bound narrows with it (PL-128). `entity_term` replaces
AN-2's sum over the bridging anchors by the kernel `lift` over every anchor of two chunks or more, kept in a frame
of `peers` mutual neighbours, at `lambda_ent` times a scale that follows the semantic term; at `lambda_ent` 0 a run
does not compute it (PL-129)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, NonNegativeFloat, PositiveFloat, PositiveInt


class Lineage(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    theta: float = Field(gt=0, le=1)
    containment: float | None = Field(default=None, gt=0, le=1)  # unset: no merge or split is recorded
    size_change: NonNegativeFloat | None = None  # unset: no expansion or contraction is recorded


class EntityTerm(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    kernel: Literal["lift"]
    peers: PositiveInt


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    lambda_sem: NonNegativeFloat
    lambda_ent: NonNegativeFloat
    method: Literal["leiden"]
    hierarchy: Literal["aggregate"]
    resolution_l1: PositiveFloat
    resolution_l2: PositiveFloat
    max_share_l2: float | None = Field(default=None, gt=0, le=1)  # unset: one detection at `resolution_l2`
    reference_concepts: PositiveInt | None = None  # unset: the resolutions whatever the map's width
    max_factor_l2: float | None = Field(default=None, ge=1)  # unset: level 2's factor is level 1's
    entity_term: EntityTerm | None = None  # unset: AN-2's sum over the bridging anchors
    warm_start: bool
    seed: int = Field(ge=0, lt=2**63)  # the library takes a 64-bit seed
    lineage: Lineage

    @property
    def weighted_term(self) -> EntityTerm | None:
        """The entity term a run computes: none at `lambda_ent` 0, where it would add no edge (PL-129)."""
        return self.entity_term if self.lambda_ent > 0 else None
