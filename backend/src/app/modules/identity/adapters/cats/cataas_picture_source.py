import secrets
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

import structlog

from app.modules.identity.domain.avatar import MAX_AVATAR_BYTES
from app.modules.identity.domain.errors import CatServiceUnavailableError
from app.shared_kernel.outbound_http import OutboundService
from app.shared_kernel.outbound_reply import OutboundReplyError, checked_get

if TYPE_CHECKING:
    from collections.abc import Callable

    from app.shared_kernel.outbound_http import OutboundHttp

logger = structlog.get_logger()

_UNAVAILABLE = "The cat service is not available."


class CataasPictureSource:
    """`CatPictureSource` backed by a cataas-compatible service, read server-side.

    Only the reply's bytes are returned; they are decoded and re-encoded by the
    avatar pipeline like any upload, so nothing the service sends is served as is.
    """

    def __init__(
        self,
        http: OutboundHttp,
        base_url: str,
        *,
        seed: Callable[[], str] = lambda: secrets.token_hex(8),
    ) -> None:
        self._http = http.for_service(OutboundService.CATAAS)
        # A fresh random seed per press gives a new cat each time and sends nothing
        # that identifies the account.
        self._seed = seed
        self._base_url = base_url.rstrip("/")
        self._host = urlsplit(self._base_url).hostname

    async def fetch(self) -> bytes:
        """Ask the service's `/avatar/:seed` for one square cat.

        Raises:
            CatServiceUnavailableError: If the request fails, is redirected to
                another host, or the reply is not a non-empty image.
        """
        try:
            response = await checked_get(
                self._http,
                f"{self._base_url}/avatar/{self._seed()}",
                host=self._host,
                headers={"Accept": "image/*"},
                max_bytes=MAX_AVATAR_BYTES,
                admin_configured=True,
            )
        except OutboundReplyError as error:
            # The problem and status only, never the address.
            logger.info(
                "cat service reply unusable",
                problem=error.problem.value,
                status=error.status,
            )
            raise CatServiceUnavailableError(_UNAVAILABLE) from error
        content_type = response.headers.get("content-type", "")
        if not (content_type.lower().startswith("image/") and response.body):
            logger.info(
                "cat service reply unusable",
                status=response.status,
                content_type=response.headers.get("content-type"),
            )
            raise CatServiceUnavailableError(_UNAVAILABLE)
        return response.body
