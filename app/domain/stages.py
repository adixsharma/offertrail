"""Application stage state machine.

Stages are an explicit enum with an allow-list of transitions rather than a
free-text status column. Invalid moves raise, so the pipeline can never end up
in a nonsensical state (e.g. offer -> oa).
"""

from __future__ import annotations

import enum


class Stage(str, enum.Enum):
    WISHLIST = "wishlist"
    APPLIED = "applied"
    OA = "oa"
    PHONE = "phone"
    ONSITE = "onsite"
    OFFER = "offer"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


# Terminal stages have no outgoing transitions.
TERMINAL_STAGES = frozenset({Stage.OFFER, Stage.REJECTED, Stage.WITHDRAWN})

# phone -> offer exists because small companies sometimes extend an offer
# straight after a phone round.
ALLOWED_TRANSITIONS: dict[Stage, frozenset[Stage]] = {
    Stage.WISHLIST: frozenset({Stage.APPLIED, Stage.WITHDRAWN}),
    Stage.APPLIED: frozenset({Stage.OA, Stage.PHONE, Stage.REJECTED, Stage.WITHDRAWN}),
    Stage.OA: frozenset({Stage.PHONE, Stage.REJECTED, Stage.WITHDRAWN}),
    Stage.PHONE: frozenset({Stage.ONSITE, Stage.OFFER, Stage.REJECTED, Stage.WITHDRAWN}),
    Stage.ONSITE: frozenset({Stage.OFFER, Stage.REJECTED, Stage.WITHDRAWN}),
    Stage.OFFER: frozenset(),
    Stage.REJECTED: frozenset(),
    Stage.WITHDRAWN: frozenset(),
}

STAGE_ORDER = [
    Stage.WISHLIST,
    Stage.APPLIED,
    Stage.OA,
    Stage.PHONE,
    Stage.ONSITE,
    Stage.OFFER,
    Stage.REJECTED,
    Stage.WITHDRAWN,
]


class InvalidTransitionError(ValueError):
    def __init__(self, current: Stage, target: Stage) -> None:
        self.current = current
        self.target = target
        allowed = sorted(s.value for s in ALLOWED_TRANSITIONS[current])
        super().__init__(
            f"Cannot move from '{current.value}' to '{target.value}'. "
            f"Allowed: {', '.join(allowed) if allowed else 'none (terminal stage)'}."
        )


def validate_transition(current: Stage, target: Stage) -> Stage:
    """Return the target stage if the move is legal, otherwise raise."""
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidTransitionError(current, target)
    return target


def allowed_targets(current: Stage) -> list[Stage]:
    """Legal next stages, in pipeline order (used by the UI stage buttons)."""
    targets = ALLOWED_TRANSITIONS[current]
    return [s for s in STAGE_ORDER if s in targets]


def is_terminal(stage: Stage) -> bool:
    return stage in TERMINAL_STAGES
