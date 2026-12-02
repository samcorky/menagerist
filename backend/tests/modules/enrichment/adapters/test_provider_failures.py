import pytest

from app.modules.enrichment.adapters.providers._failures import failure_of
from app.modules.enrichment.domain.source_health import SourceFailure
from app.shared_kernel.outbound_http import OutboundFailure
from app.shared_kernel.outbound_reply import OutboundReplyError, ReplyProblem

TIMED_OUT = OutboundFailure.TIMEOUT
NETWORK = OutboundFailure.NETWORK


@pytest.mark.parametrize(
    ("problem", "failure", "status", "expected"),
    [
        (ReplyProblem.REFUSED, None, 401, SourceFailure.KEY_REJECTED),
        (ReplyProblem.REFUSED, None, 403, SourceFailure.KEY_REJECTED),
        (ReplyProblem.RATE_LIMITED, None, 429, SourceFailure.RATE_LIMITED),
        (ReplyProblem.FAILED, TIMED_OUT, None, SourceFailure.TIMEOUT),
        (ReplyProblem.FAILED, NETWORK, None, SourceFailure.UNREACHABLE),
        (ReplyProblem.SERVER_ERROR, None, 503, SourceFailure.UNREACHABLE),
        (ReplyProblem.UNREADABLE, None, None, SourceFailure.UNREADABLE),
        (ReplyProblem.OFF_HOST, None, None, SourceFailure.UNREADABLE),
    ],
)
def test_each_failed_reply_has_a_kind(
    problem: ReplyProblem,
    failure: OutboundFailure | None,
    status: int | None,
    expected: SourceFailure,
) -> None:
    """The kind says what went wrong, in terms the Status page shows."""
    error = OutboundReplyError(problem, failure=failure, status=status)

    assert failure_of(error) is expected
