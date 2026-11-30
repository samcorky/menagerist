"""How a checked reply's problem becomes the release check's failure."""

import pytest

from app.modules.system.adapters.platform.release_failures import check_failure
from app.modules.system.domain.release import CheckFailure
from app.shared_kernel.outbound_http import OutboundFailure
from app.shared_kernel.outbound_reply import OutboundReplyError, ReplyProblem


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (OutboundFailure.TIMEOUT, CheckFailure.TIMEOUT),
        (OutboundFailure.TOO_LARGE, CheckFailure.BAD_RESPONSE),
        (OutboundFailure.INVALID_URL, CheckFailure.BAD_RESPONSE),
        (OutboundFailure.NETWORK, CheckFailure.NETWORK),
        (OutboundFailure.BLOCKED_ADDRESS, CheckFailure.NETWORK),
        (OutboundFailure.TOO_MANY_REDIRECTS, CheckFailure.NETWORK),
    ],
)
def test_a_transport_failure_maps_by_its_kind(
    failure: OutboundFailure, expected: CheckFailure
) -> None:
    """A timeout stays a timeout; an oversized or malformed reply is a bad one."""
    error = OutboundReplyError(ReplyProblem.FAILED, failure=failure)

    assert check_failure(error) is expected


@pytest.mark.parametrize(
    ("problem", "expected"),
    [
        (ReplyProblem.NOT_FOUND, CheckFailure.NOT_FOUND),
        (ReplyProblem.RATE_LIMITED, CheckFailure.RATE_LIMITED),
        (ReplyProblem.SERVER_ERROR, CheckFailure.NETWORK),
        (ReplyProblem.OFF_HOST, CheckFailure.BAD_RESPONSE),
        (ReplyProblem.REFUSED, CheckFailure.BAD_RESPONSE),
        (ReplyProblem.UNREADABLE, CheckFailure.BAD_RESPONSE),
    ],
)
def test_every_other_problem_has_its_failure(
    problem: ReplyProblem, expected: CheckFailure
) -> None:
    """Each way a reply can be unusable lands on one release-check failure."""
    assert check_failure(OutboundReplyError(problem)) is expected
