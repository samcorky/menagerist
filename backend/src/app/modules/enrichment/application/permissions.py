from app.shared_kernel.permission import PermissionEnum


class EnrichmentPermission(PermissionEnum):
    """Permissions for enrichment from outside sources."""

    PROVIDER_READ = "enrichment:provider:read"
    SOURCE_READ = "enrichment:source:read"
    SOURCE_WRITE = "enrichment:source:write"
