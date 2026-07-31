import pytest

from app.domain.stages import (
    ALLOWED_TRANSITIONS,
    InvalidTransitionError,
    Stage,
    allowed_targets,
    is_terminal,
    validate_transition,
)


def test_happy_path_through_pipeline():
    path = [Stage.WISHLIST, Stage.APPLIED, Stage.OA, Stage.PHONE, Stage.ONSITE, Stage.OFFER]
    for current, target in zip(path, path[1:]):
        assert validate_transition(current, target) is target


def test_skip_oa_is_allowed():
    assert validate_transition(Stage.APPLIED, Stage.PHONE) is Stage.PHONE


def test_phone_straight_to_offer_is_allowed():
    assert validate_transition(Stage.PHONE, Stage.OFFER) is Stage.OFFER


@pytest.mark.parametrize(
    "current,target",
    [
        (Stage.WISHLIST, Stage.OFFER),      # can't jump the whole pipeline
        (Stage.APPLIED, Stage.ONSITE),      # can't skip phone
        (Stage.OA, Stage.OA),               # no self-transitions
        (Stage.ONSITE, Stage.APPLIED),      # no going backwards
        (Stage.OFFER, Stage.REJECTED),      # terminal stages are final
        (Stage.REJECTED, Stage.APPLIED),
        (Stage.WITHDRAWN, Stage.WISHLIST),
    ],
)
def test_invalid_transitions_raise(current, target):
    with pytest.raises(InvalidTransitionError):
        validate_transition(current, target)


def test_error_message_lists_allowed_targets():
    with pytest.raises(InvalidTransitionError, match="applied"):
        validate_transition(Stage.WISHLIST, Stage.OFFER)


def test_every_stage_has_a_transition_entry():
    assert set(ALLOWED_TRANSITIONS) == set(Stage)


def test_terminal_stages_have_no_exits():
    for stage in Stage:
        if is_terminal(stage):
            assert allowed_targets(stage) == []
        else:
            assert allowed_targets(stage)


def test_any_active_stage_can_be_withdrawn():
    for stage in Stage:
        if not is_terminal(stage):
            assert Stage.WITHDRAWN in ALLOWED_TRANSITIONS[stage]
