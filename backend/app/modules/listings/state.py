"""The listing lifecycle as data. Every status change goes through `transition`."""

from enum import StrEnum

from app.core.errors import Conflict


class Status(StrEnum):
    DRAFT = "draft"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    RENTED = "rented"
    SOLD = "sold"
    LEASED = "leased"
    SUSPENDED = "suspended"


class Action(StrEnum):
    SUBMIT = "submit"  # provider
    WITHDRAW = "withdraw"  # provider: take offline and return to draft
    REVISE = "revise"  # automatic when content changes
    CLOSE = "close"  # provider: rented, sold or leased
    APPROVE = "approve"  # administrator (Section 4)
    REJECT = "reject"  # administrator (Section 4)
    SUSPEND = "suspend"  # administrator (Section 4)
    REINSTATE = "reinstate"  # administrator (Section 4)
    EXPIRE = "expire"  # time


CLOSED = (Status.RENTED, Status.SOLD, Status.LEASED)
# At most one listing per property and transaction type may be in these.
OPEN = (Status.PENDING_REVIEW, Status.APPROVED, Status.SUSPENDED)
CLOSED_STATUS_FOR = {"rent": Status.RENTED, "sale": Status.SOLD, "lease": Status.LEASED}

_S, _A = Status, Action
TRANSITIONS: dict[tuple[Status, Action], Status] = {
    (_S.DRAFT, _A.SUBMIT): _S.PENDING_REVIEW,
    (_S.DRAFT, _A.REVISE): _S.DRAFT,
    (_S.DRAFT, _A.SUSPEND): _S.SUSPENDED,
    (_S.PENDING_REVIEW, _A.APPROVE): _S.APPROVED,
    (_S.PENDING_REVIEW, _A.REJECT): _S.REJECTED,
    (_S.PENDING_REVIEW, _A.WITHDRAW): _S.DRAFT,
    (_S.PENDING_REVIEW, _A.REVISE): _S.PENDING_REVIEW,
    (_S.PENDING_REVIEW, _A.SUSPEND): _S.SUSPENDED,
    (_S.APPROVED, _A.WITHDRAW): _S.DRAFT,
    (_S.APPROVED, _A.REVISE): _S.PENDING_REVIEW,
    (_S.APPROVED, _A.EXPIRE): _S.EXPIRED,
    (_S.APPROVED, _A.SUSPEND): _S.SUSPENDED,
    (_S.REJECTED, _A.REVISE): _S.DRAFT,
    (_S.REJECTED, _A.SUSPEND): _S.SUSPENDED,
    (_S.EXPIRED, _A.REVISE): _S.DRAFT,
    (_S.EXPIRED, _A.SUBMIT): _S.PENDING_REVIEW,
    (_S.EXPIRED, _A.SUSPEND): _S.SUSPENDED,
    (_S.SUSPENDED, _A.REINSTATE): _S.DRAFT,
}


def transition(current: str, action: Action, transaction_type: str) -> Status:
    status = Status(current)
    if action == Action.CLOSE:
        if status != Status.APPROVED:
            raise Conflict(f"Only an approved listing can be closed, not one that is {status}")
        return CLOSED_STATUS_FOR[transaction_type]
    try:
        return TRANSITIONS[(status, action)]
    except KeyError:
        raise Conflict(f"Cannot {action} a listing that is {status}") from None
