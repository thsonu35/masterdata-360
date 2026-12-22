"""Approval workflow state machine for staged customer records.

A record arrives as ``received``, is ``validated`` at ingestion (or
flagged ``duplicate_review`` when it probably duplicates an existing
customer), and then needs a steward decision before it can be
promoted to a golden record::

    validated ──────────────┐
    duplicate_review ───────┼─► pending_approval ─► approved
    rejected ───────────────┘          │
                                       └──────────► rejected

A steward may also decide directly from ``validated`` or
``duplicate_review`` without the explicit submit step, and a
``rejected`` record can be resubmitted once the source data is fixed.
``approved`` is terminal: an approved record is never silently
un-approved, it has to be superseded by a new ingestion. ``received``
and ``failed`` are ingestion-internal states, so no approval action
is allowed from them.

This module is pure logic -- no database, no HTTP -- so the rules can
be unit-tested directly and reused by both the API layer (to answer
409) and the repository layer (to guard the UPDATE).
"""

# Every processing_status value the database check constraint allows.
PROCESSING_STATUSES = (
    "received",
    "validated",
    "duplicate_review",
    "pending_approval",
    "approved",
    "rejected",
    "failed",
)

# Statuses from which each approval action may be taken.
ALLOWED_FROM: dict[str, frozenset[str]] = {
    "submit": frozenset({"validated", "duplicate_review", "rejected"}),
    "approve": frozenset(
        {"validated", "duplicate_review", "pending_approval"}
    ),
    "reject": frozenset(
        {"validated", "duplicate_review", "pending_approval"}
    ),
}

# The status each action moves a record to.
TARGET_STATUS: dict[str, str] = {
    "submit": "pending_approval",
    "approve": "approved",
    "reject": "rejected",
}

# Statuses no approval action can leave.
TERMINAL_STATUSES = frozenset({"approved"})


class InvalidTransitionError(ValueError):
    """Raised when an approval action is not allowed from a status."""

    def __init__(self, action: str, current_status: str) -> None:
        self.action = action
        self.current_status = current_status
        self.allowed_from = sorted(ALLOWED_FROM.get(action, ()))
        super().__init__(
            f"cannot {action} a record in status "
            f"'{current_status}'"
            + (
                f"; allowed from: {', '.join(self.allowed_from)}"
                if self.allowed_from
                else ""
            )
        )


def can_transition(action: str, current_status: str) -> bool:
    """True when ``action`` may be taken from ``current_status``."""
    return current_status in ALLOWED_FROM.get(action, frozenset())


def validate_transition(action: str, current_status: str) -> str:
    """Return the target status, or raise InvalidTransitionError."""
    if action not in TARGET_STATUS:
        raise InvalidTransitionError(action, current_status)
    if not can_transition(action, current_status):
        raise InvalidTransitionError(action, current_status)
    return TARGET_STATUS[action]
