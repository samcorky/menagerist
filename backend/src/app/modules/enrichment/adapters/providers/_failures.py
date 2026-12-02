"""Sorting a failed reply into the kind of failure a source's health records."""

from http import HTTPStatus

from app.modules.enrichment.domain.source_health import SourceFailure
from app.shared_kernel.outbound_http import OutboundFailure
from app.shared_kernel.outbound_reply import OutboundReplyError, ReplyProblem


def failure_of(exc: OutboundReplyError) -> SourceFailure:
    """The kind of failure behind `exc`, never what was asked."""
    if exc.status in (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN):
        return SourceFailure.KEY_REJECTED
    if exc.problem is ReplyProblem.RATE_LIMITED:
        return SourceFailure.RATE_LIMITED
    if exc.problem is ReplyProblem.FAILED:
        if exc.failure is OutboundFailure.TIMEOUT:
            return SourceFailure.TIMEOUT
        return SourceFailure.UNREACHABLE
    if exc.problem is ReplyProblem.SERVER_ERROR:
        return SourceFailure.UNREACHABLE
    return SourceFailure.UNREADABLE
