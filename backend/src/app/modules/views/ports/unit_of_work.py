from dataclasses import dataclass

from app.modules.views.ports.view_repository import ViewRepository
from app.shared_kernel.unit_of_work import UnitOfWork


@dataclass(kw_only=True)
class ViewsRepos:
    """The views module's repository bundle."""

    views: ViewRepository


ViewsUnitOfWork = UnitOfWork[ViewsRepos]
