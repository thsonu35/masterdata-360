"""Approval state-machine tests: every action x every status."""

import pytest

from app.services.approval import (
    ALLOWED_FROM,
    PROCESSING_STATUSES,
    TARGET_STATUS,
    TERMINAL_STATUSES,
    InvalidTransitionError,
    can_transition,
    validate_transition,
)

# The full expected matrix, spelled out so a rule change has to be
# made here deliberately as well as in the service.
EXPECTED = {
    "submit": {"validated", "duplicate_review", "rejected"},
    "approve": {"validated", "duplicate_review", "pending_approval"},
    "reject": {"validated", "duplicate_review", "pending_approval"},
}


@pytest.mark.parametrize("action", sorted(EXPECTED))
@pytest.mark.parametrize("status", PROCESSING_STATUSES)
def test_transition_matrix(action, status):
    assert can_transition(action, status) is (status in EXPECTED[action])
    if status in EXPECTED[action]:
        assert validate_transition(action, status) == TARGET_STATUS[action]
    else:
        with pytest.raises(InvalidTransitionError) as excinfo:
            validate_transition(action, status)
        assert excinfo.value.action == action
        assert excinfo.value.current_status == status
        assert excinfo.value.allowed_from == sorted(EXPECTED[action])


def test_targets_are_known_statuses():
    assert set(TARGET_STATUS.values()) <= set(PROCESSING_STATUSES)
    for allowed in ALLOWED_FROM.values():
        assert allowed <= set(PROCESSING_STATUSES)


def test_approved_is_terminal():
    assert "approved" in TERMINAL_STATUSES
    for action in EXPECTED:
        assert not can_transition(action, "approved")


def test_ingestion_internal_statuses_take_no_approval_action():
    for status in ("received", "failed"):
        for action in EXPECTED:
            assert not can_transition(action, status)


def test_rejected_record_can_be_resubmitted_but_not_decided():
    assert can_transition("submit", "rejected")
    assert not can_transition("approve", "rejected")
    assert not can_transition("reject", "rejected")


def test_unknown_action_is_rejected():
    assert not can_transition("promote", "validated")
    with pytest.raises(InvalidTransitionError):
        validate_transition("promote", "validated")
