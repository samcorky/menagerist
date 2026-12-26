from typing import Self

from app.shared_kernel.permission import PermissionEnum


class ViewPermission(PermissionEnum):
    """Permissions for a person's saved views."""

    VIEW_READ = "views:view:read"
    VIEW_WRITE = "views:view:write"
    VIEW_PURGE = "views:view:purge"

    def implied(self) -> frozenset[Self]:
        """Return what holding this permission also grants."""
        cls = type(self)
        if self is cls.VIEW_WRITE:
            return frozenset({cls.VIEW_READ})
        return frozenset()
