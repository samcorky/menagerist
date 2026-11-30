"""The one mapping from a checked reply's problem to a release check's failure.

The GitHub and GHCR callers read replies the same way, so they answer the same way.
"""

from typing import Final

from app.modules.system.domain.release import CheckFailure
from app.shared_kernel.outbound_http import OutboundFailure
from app.shared_kernel.outbound_reply import OutboundReplyError, ReplyProblem

_TRANSPORT: Final = {
    OutboundFailure.TIMEOUT: CheckFailure.TIMEOUT,
    OutboundFailure.TOO_LARGE: CheckFailure.BAD_RESPONSE,
    OutboundFailure.INVALID_URL: CheckFailure.BAD_RESPONSE,
}
_PROBLEMS: Final = {
    ReplyProblem.NOT_FOUND: CheckFailure.NOT_FOUND,
    ReplyProblem.RATE_LIMITED: CheckFailure.RATE_LIMITED,
    ReplyProblem.SERVER_ERROR: CheckFailure.NETWORK,
    ReplyProblem.OFF_HOST: CheckFailure.BAD_RESPONSE,
    ReplyProblem.REFUSED: CheckFailure.BAD_RESPONSE,
    ReplyProblem.UNREADABLE: CheckFailure.BAD_RESPONSE,
}


def check_failure(error: OutboundReplyError) -> CheckFailure:
    """The release-check failure an unusable reply stands for."""
    if error.failure is not None:
        return _TRANSPORT.get(error.failure, CheckFailure.NETWORK)
    return _PROBLEMS[error.problem]
