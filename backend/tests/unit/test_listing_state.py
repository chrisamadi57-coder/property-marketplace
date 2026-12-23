import itertools

import pytest

from app.core.errors import Conflict
from app.modules.listings.state import CLOSED, Action, Status, transition

EXPECTED = {
    ("draft", "submit", "pending_review"),
    ("draft", "revise", "draft"),
    ("draft", "suspend", "suspended"),
    ("pending_review", "approve", "approved"),
    ("pending_review", "reject", "rejected"),
    ("pending_review", "withdraw", "draft"),
    ("pending_review", "revise", "pending_review"),
    ("pending_review", "suspend", "suspended"),
    ("approved", "withdraw", "draft"),
    ("approved", "revise", "pending_review"),
    ("approved", "expire", "expired"),
    ("approved", "suspend", "suspended"),
    ("approved", "close", "rented"),
    ("rejected", "revise", "draft"),
    ("rejected", "suspend", "suspended"),
    ("expired", "revise", "draft"),
    ("expired", "submit", "pending_review"),
    ("expired", "suspend", "suspended"),
    ("suspended", "reinstate", "draft"),
}


@pytest.mark.parametrize(("status", "action"), list(itertools.product(Status, Action)))
def test_every_status_and_action_pair(status: Status, action: Action) -> None:
    allowed = {(s, a): target for s, a, target in EXPECTED}
    if (status, action) in allowed:
        assert transition(status, action, "rent") == allowed[(status, action)]
    else:
        with pytest.raises(Conflict):
            transition(status, action, "rent")


@pytest.mark.parametrize(
    ("kind", "closed"), [("rent", "rented"), ("sale", "sold"), ("lease", "leased")]
)
def test_closing_depends_on_transaction_type(kind: str, closed: str) -> None:
    assert transition("approved", Action.CLOSE, kind) == closed


def test_closed_listings_are_final() -> None:
    for status, action in itertools.product(CLOSED, Action):
        with pytest.raises(Conflict):
            transition(status, action, "rent")


def test_only_administrator_approval_reaches_approved() -> None:
    sources = {(s, a) for s, a, target in EXPECTED if target == "approved"}
    assert sources == {("pending_review", "approve")}
