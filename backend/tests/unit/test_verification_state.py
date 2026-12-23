import itertools

import pytest

from app.core.errors import Conflict
from app.modules.agents.models import VerificationStatus
from app.modules.agents.verification import Step, advance

ALLOWED = {
    ("unverified", "submit"): "pending",
    ("rejected", "submit"): "pending",
    ("pending", "withdraw"): "unverified",
    ("pending", "verify"): "verified",
    ("pending", "reject"): "rejected",
    ("unverified", "suspend"): "suspended",
    ("pending", "suspend"): "suspended",
    ("verified", "suspend"): "suspended",
    ("rejected", "suspend"): "suspended",
    ("suspended", "reinstate"): "unverified",
    ("unverified", "reset"): "unverified",
    ("pending", "reset"): "unverified",
    ("verified", "reset"): "unverified",
    ("rejected", "reset"): "unverified",
    ("suspended", "reset"): "suspended",
}


@pytest.mark.parametrize(("status", "step"), list(itertools.product(VerificationStatus, Step)))
def test_every_status_and_step(status: VerificationStatus, step: Step) -> None:
    if (status, step) in ALLOWED:
        assert advance(status, step) == ALLOWED[(status, step)]
    else:
        with pytest.raises(Conflict):
            advance(status, step)
