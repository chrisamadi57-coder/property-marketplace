"""Lifecycle shared by identity, business and listing-authority verification.

The three are separate facts. None of them says that anyone inspected a property.
"""

from enum import StrEnum

from app.core.errors import Conflict
from app.modules.agents.models import VerificationStatus as V


class Kind(StrEnum):
    IDENTITY = "identity"
    BUSINESS = "business"
    LISTING_AUTHORITY = "listing_authority"


class Step(StrEnum):
    SUBMIT = "submit"  # provider
    WITHDRAW = "withdraw"  # provider
    VERIFY = "verify"  # administrator
    REJECT = "reject"  # administrator
    SUSPEND = "suspend"  # administrator
    REINSTATE = "reinstate"  # administrator
    RESET = "reset"  # automatic: what was checked has changed


_TRANSITIONS: dict[tuple[V, Step], V] = {
    (V.UNVERIFIED, Step.SUBMIT): V.PENDING,
    (V.REJECTED, Step.SUBMIT): V.PENDING,
    (V.PENDING, Step.WITHDRAW): V.UNVERIFIED,
    (V.PENDING, Step.VERIFY): V.VERIFIED,
    (V.PENDING, Step.REJECT): V.REJECTED,
    (V.UNVERIFIED, Step.SUSPEND): V.SUSPENDED,
    (V.PENDING, Step.SUSPEND): V.SUSPENDED,
    (V.VERIFIED, Step.SUSPEND): V.SUSPENDED,
    (V.REJECTED, Step.SUSPEND): V.SUSPENDED,
    (V.SUSPENDED, Step.REINSTATE): V.UNVERIFIED,
    (V.UNVERIFIED, Step.RESET): V.UNVERIFIED,
    (V.PENDING, Step.RESET): V.UNVERIFIED,
    (V.VERIFIED, Step.RESET): V.UNVERIFIED,
    (V.REJECTED, Step.RESET): V.UNVERIFIED,
    (V.SUSPENDED, Step.RESET): V.SUSPENDED,  # a change never lifts a suspension
}


def advance(current: str, step: Step) -> V:
    try:
        return _TRANSITIONS[(V(current), step)]
    except KeyError:
        raise Conflict(f"Cannot {step} a verification that is {current}") from None
