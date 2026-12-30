"""Generated cross-user check: user B cannot reach user A's content on any route.

The real app is built over in-memory repositories for every module, user A is
seeded through the API with one of every kind of content, and then EVERY route in
the app's route table is called as user B with A's ids filled in by parameter
name. A route is either on the small explicit allow-list below (with a reason)
or it is generated here; one that is in neither fails the test, so a new route
cannot ship without isolation coverage. An allow-list entry for a route that no
longer exists fails too.
"""

import asyncio
import hashlib
import re
import uuid
from contextlib import ExitStack, asynccontextmanager, nullcontext
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Any

import pytest
from fastapi import Depends
from starlette.testclient import TestClient

from app.entrypoints.api import create_app
from app.entrypoints.api.shared.access_guard import get_access_guard
from app.entrypoints.api.shared.authorisation import ADMIN_ONLY_ACTIONS
from app.entrypoints.api.shared.bridges.attach_target_access import (
    GraphAttachTargetAccess,
    get_attach_target_access,
)
from app.entrypoints.api.shared.bridges.choice_list_source import (
    PresetChoiceListSource,
    get_choice_list_source,
)
from app.entrypoints.api.shared.bridges.collection_conditions import (
    CollectionsDefinitions,
)
from app.entrypoints.api.shared.bridges.collection_definitions import (
    GraphDefinitionChecker,
    get_definition_checker,
)
from app.entrypoints.api.shared.bridges.collection_items import (
    GraphItemLookup,
    get_item_lookup,
)
from app.entrypoints.api.shared.bridges.collection_members import (
    CollectionsMembers,
    get_collection_members,
)
from app.entrypoints.api.shared.bridges.enrichment_item_fields import (
    GraphItemFields,
    get_enrichment_item_fields,
)
from app.entrypoints.api.shared.bridges.enrichment_item_types import (
    GraphItemTypes,
    get_enrichment_item_types,
)
from app.entrypoints.api.shared.bridges.example_targets import (
    CoverPackTarget,
    get_cover_pack_target,
    in_memory_cover_stores,
)
from app.entrypoints.api.shared.bridges.item_companions import (
    ItemCompanionCopier,
    get_item_companions,
)
from app.entrypoints.api.shared.bridges.job_queue import get_job_queue
from app.entrypoints.api.shared.bridges.media_item_links import (
    GraphItemLinks,
    get_media_item_links,
)
from app.entrypoints.api.shared.bridges.transfer_media import (
    MediaPackSource,
    get_media_pack_source,
)
from app.entrypoints.api.shared.bridges.transfer_targets import (
    CollectionPackTarget,
    GraphPackTarget,
    PresetPackTarget,
    build_in_memory_collections_repos,
    get_collection_pack_target,
    get_graph_pack_target,
    get_preset_pack_target,
    in_memory_collection_stores,
    in_memory_graph_stores,
    in_memory_preset_stores,
)
from app.entrypoints.api.shared.bridges.view_filters import (
    GraphFilterChecker,
    get_filter_checker,
)
from app.entrypoints.api.shared.dependencies import get_current_actor
from app.modules.collections.adapters.api.dependencies import (
    get_collections_repos,
    get_collections_uow,
)
from app.modules.collections.adapters.persistence.unit_of_work import (
    create_in_memory_collections_uow,
)
from app.modules.enrichment.adapters.api.dependencies import (
    get_enrichment_repos,
    get_enrichment_uow,
    get_provider_registry,
    get_provider_settings,
)
from app.modules.enrichment.adapters.persistence.in_memory_collection_finding_repository import (  # noqa: E501
    InMemoryCollectionFindingRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_link_repository import (  # noqa: E501
    InMemoryEnrichmentLinkRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_enrichment_run_repository import (  # noqa: E501
    InMemoryEnrichmentRunRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_rejected_match_repository import (  # noqa: E501
    InMemoryRejectedMatchRepository,
)
from app.modules.enrichment.adapters.persistence.in_memory_type_source_repository import (  # noqa: E501
    InMemoryTypeSourceRepository,
)
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    create_in_memory_enrichment_uow,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.collection_finding import (
    CollectionFinding,
    MissingRecord,
)
from app.modules.enrichment.domain.enrichment_run import (
    EnrichmentRun,
    ItemResult,
    RunKind,
)
from app.modules.enrichment.domain.provider import (
    ProviderImage,
    ProviderInfo,
    RecordKind,
)
from app.modules.enrichment.ports.unit_of_work import EnrichmentRepos
from app.modules.examples.adapters.api.dependencies import (
    get_example_repos,
    get_example_uow,
    get_pack_catalogue,
)
from app.modules.examples.adapters.covers.in_memory_cover_renderer import (
    InMemoryCoverRenderer,
)
from app.modules.examples.adapters.platform.in_memory_pack_catalogue import (
    InMemoryPackCatalogue,
)
from app.modules.examples.domain.pack import ExamplePack
from app.modules.examples.ports.unit_of_work import ExampleRepos
from app.modules.graph.adapters.api.dependencies import get_graph_repos, get_graph_uow
from app.modules.graph.adapters.persistence.unit_of_work import (
    build_in_memory_graph_repos,
    create_in_memory_graph_uow,
)
from app.modules.graph.application.update_node import UpdateNode
from app.modules.identity.adapters.api.dependencies import (
    get_active_identity_actor,
    get_decoy_hash,
    get_identity_actor,
    get_identity_repos,
    get_identity_uow,
    get_password_hasher,
    get_signed_in_user,
)
from app.modules.identity.adapters.persistence.in_memory_api_token_repository import (
    InMemoryApiTokenRepository,
)
from app.modules.identity.adapters.persistence.in_memory_device_repository import (
    InMemoryDeviceRepository,
)
from app.modules.identity.adapters.persistence.in_memory_session_repository import (
    InMemorySessionRepository,
)
from app.modules.identity.adapters.persistence.in_memory_sign_in_attempt_repository import (  # noqa: E501
    InMemorySignInAttemptRepository,
)
from app.modules.identity.adapters.persistence.in_memory_user_repository import (
    InMemoryUserRepository,
)
from app.modules.identity.adapters.persistence.unit_of_work import (
    create_in_memory_identity_uow,
)
from app.modules.identity.adapters.security.in_memory_password_hasher import (
    InMemoryPasswordHasher,
)
from app.modules.identity.domain.api_token import ApiToken
from app.modules.identity.domain.user import User
from app.modules.identity.ports.unit_of_work import IdentityRepos
from app.modules.media.adapters.api.dependencies import (
    get_image_processor,
    get_link_fetcher,
    get_media_repos,
    get_media_storage,
    get_media_uow,
)
from app.modules.media.adapters.imaging.in_memory_image_processor import (
    InMemoryImageProcessor,
)
from app.modules.media.adapters.persistence.unit_of_work import (
    create_in_memory_media_uow,
    make_in_memory_repos,
)
from app.modules.media.adapters.policy.content_type_attachment_policy import (
    ContentTypeAttachmentPolicy,
)
from app.modules.media.adapters.storage.in_memory_media_storage import (
    InMemoryMediaStorage,
)
from app.modules.presets.adapters.api.dependencies import (
    get_preset_repos,
    get_preset_uow,
)
from app.modules.presets.adapters.persistence.in_memory_preset_history import (
    InMemoryPresetHistory,
)
from app.modules.presets.adapters.persistence.in_memory_preset_repository import (
    InMemoryPresetRepository,
)
from app.modules.presets.adapters.persistence.unit_of_work import (
    create_in_memory_preset_uow,
)
from app.modules.presets.ports.unit_of_work import PresetRepos
from app.modules.settings.adapters.api.dependencies import get_setting_values
from app.modules.settings.adapters.persistence.in_memory_setting_value_repository import (  # noqa: E501
    InMemorySettingValueRepository,
)
from app.modules.system.adapters.api.dependencies import (
    get_get_health_ready_detail_use_case,
    get_get_health_ready_use_case,
)
from app.modules.system.adapters.platform.in_memory_health_check_adapter import (
    InMemoryHealthCheckAdapter,
)
from app.modules.system.application.get_health_ready import GetHealthReady
from app.modules.system.application.get_health_ready_detail import GetHealthReadyDetail
from app.modules.system.domain.readiness import (
    CheckObservation,
    CheckStatus,
    ReadinessReport,
)
from app.modules.transfer.adapters.persistence.in_memory_run_repository import (
    InMemoryRunRepository,
)
from app.modules.transfer.domain.bundle import (
    BundleConnection,
    BundleItem,
    BundleItemType,
    BundleRelationshipType,
)
from app.modules.views.adapters.api.dependencies import get_views_repos, get_views_uow
from app.modules.views.adapters.persistence.in_memory_view_repository import (
    InMemoryViewRepository,
)
from app.modules.views.adapters.persistence.unit_of_work import (
    create_in_memory_views_uow,
)
from app.modules.views.ports.unit_of_work import ViewsRepos
from app.shared_kernel.actor import Actor
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.job_queue import InMemoryJobQueue
from app.shared_kernel.outbound_http import InMemoryOutboundHttp, OutboundResponse
from app.shared_kernel.paging import Cursor, SortOrder
from app.shared_kernel.unit_of_work import InMemoryUnitOfWork

if TYPE_CHECKING:
    from collections.abc import AsyncIterator, Callable, Iterator, Sequence

    from fastapi import FastAPI
    from httpx2 import Response

    from app.modules.collections.ports.unit_of_work import CollectionsRepos
    from app.modules.graph.ports.unit_of_work import GraphRepos
    from app.modules.media.ports.unit_of_work import MediaRepos

Route = tuple[str, str]

ADMIN = uuid.UUID(int=100)
ALICE = uuid.UUID(int=101)
BOB = uuid.UUID(int=102)
PACK_ID = "demo"
LINKED_FILE = "https://example.com/manual.pdf"
PASSWORD = "a-long-enough-password"
TINY_JPEG = bytes.fromhex(
    "ffd8ffe000104a46494600010101004800480000ffdb004300080606070605080707070909080a0c140d0c0b0b0c1912130f141d1a1f1e1d1a1c1c20242e2720222c231c1c28372930313434341f27393d38323c2e333432ffc0000b080001000101011100ffc4001f0000010501010101010100000000000000000102030405060708090a0bffda0008010100003f00bf00ffd9"
)
# Strings only A's content contains: none may ever appear in a response to B.
CANARIES = (
    "Xenomorph Alpha",
    "Ripley Beta",
    "Alpha Collection",
    "Alpha Smart",
    "Alpha View",
    "poster-alpha.jpg",
    "Alpha script",
    "Alpha genres",
    "Rock",
)


# ---- the explicit allow-list: routes that are not per-person content ----

_IMPORT_FILES = "private owner namespace; router test checks foreign files return 404"
_MAPPINGS = "private owner namespace; router test checks foreign mappings return 404"
PUBLIC = "public: no content, no session"
OWN_SESSION = "acts on the caller's own session or account"
VOCABULARY = "shared vocabulary: every member reads and edits item/relationship types"
EXPORT_BY_IDS = "needs preset_ids in the body; checked in the export test below"
EXPORT_OPTIONS = "a collection that is not the caller's is a 404; bundle router tests"
CREATES_OWN = "references no existing content; creates content owned by the caller"

RECENTLY_DELETED = "own deleted rows only, empty in the seed; two-user router tests"
SETTINGS = "administrator-only instance settings, not owned content; router tests"
OWN_SETTINGS = (
    "the caller's own preferences, keyed by the actor; two-person router tests"
)
OWN_MEMORY = "the caller's own remembered lists, keyed by the actor; two-person tests"
SCHEDULING = "administrator-only scheduler views and run-now, no content; router tests"
DIAGNOSTICS = (
    "administrator-only build and update status, not owned content; router tests"
)

METRICS = (
    "administrator-only instance totals and request counts, not owned content; "
    + "router tests"
)

ALLOWED: dict[Route, str] = {
    (
        "DELETE",
        "/api/v1/enrichment/items/{item_id}/sources/{provider}/fields/{target}",
    ): (
        "needs a match that an apply has filled; another person is refused in the use "
        + "case and router tests"
    ),
    ("GET", "/api/v1/enrichment/sources/{provider}/images/{ref}"): (
        "holds no one's content: the picture comes from the source and is the same for "
        + "everyone; an unknown source or reference is refused the same way for any "
        + "caller (router tests)"
    ),
    ("POST", "/api/v1/enrichment/lookup"): (
        "reads only the caller's own type sources and links, through the content "
        + "scope, and asks outside sources for public records; an `item_id` in the "
        + "body is checked in the foreign-item test below"
    ),
    ("POST", "/api/v1/enrichment/sources/{provider}/kinds/{kind}/search"): (
        "reads only the caller's own links, through the content scope, and asks an "
        + "outside source for public records; an `item_id` in the body is checked in "
        + "the foreign-item test below"
    ),
    (
        "POST",
        "/api/v1/enrichment/sources/{provider}/kinds/{kind}/records/{external_id}/lookup",
    ): (
        "reads only the caller's own type sources and links, through the content "
        + "scope, and asks outside sources for public records; two-person use case "
        + "tests"
    ),
    (
        "POST",
        "/api/v1/enrichment/sources/{provider}/kinds/{kind}/records/{external_id}/elsewhere",
    ): (
        "reads only the caller's own type sources and links, through the content "
        + "scope, and asks outside sources for public records; two-person use case "
        + "tests"
    ),
    ("POST", "/api/v1/enrichment/runs"): (
        "creates a run of the caller's own; every item in it is worked in the "
        + "caller's scope, so another person's is reported as not there (use case "
        + "and router tests)"
    ),
    ("POST", "/api/v1/enrichment/findings/scan"): (
        "creates a run of the caller's own over the caller's own matched items "
        + "(use case and router tests)"
    ),
    ("GET", "/api/v1/system/about"): (
        "the same for everyone who is signed in: version and where the source "
        + "lives, no content (router tests)"
    ),
    ("GET", "/api/v1/system/map"): (
        "the same for everyone who is signed in: the instance's map tile source, "
        + "no content (router tests)"
    ),
    ("POST", "/api/v1/places/search"): (
        "asks the instance's lookup service about words the caller typed, reading "
        + "and keeping no owned content (use case and router tests)"
    ),
    ("POST", "/api/v1/places/outlines"): (
        "asks the instance's area service about words the caller typed, reading "
        + "and keeping no owned content (use case and router tests)"
    ),
    ("POST", "/api/v1/places/address"): (
        "asks the instance's lookup service about a position the caller gave, "
        + "reading and keeping no owned content (use case and router tests)"
    ),
    ("GET", "/api/v1/system/metrics"): METRICS,
    ("GET", "/api/v1/system/version/detail"): DIAGNOSTICS,
    ("POST", "/api/v1/system/version/check"): DIAGNOSTICS,
    ("DELETE", "/api/v1/enrichment/cache"): (
        "administrator-only: clears every source's cached lookups, which are shared by "
        + "everyone and hold no owned content; router tests"
    ),
    ("DELETE", "/api/v1/enrichment/sources/{provider}/cache"): (
        "administrator-only: clears one source's cached lookups, which are shared by "
        + "everyone and hold no owned content; router tests"
    ),
    ("GET", "/api/v1/scheduling/preview"): SCHEDULING,
    ("GET", "/api/v1/scheduling/jobs"): SCHEDULING,
    ("GET", "/api/v1/scheduling/jobs/{job_key}/runs"): SCHEDULING,
    ("POST", "/api/v1/scheduling/jobs/{job_key}/run"): SCHEDULING,
    ("GET", "/api/v1/settings/instance/schema"): SETTINGS,
    ("GET", "/api/v1/settings/instance"): SETTINGS,
    ("GET", "/api/v1/settings/instance/history"): SETTINGS,
    ("PATCH", "/api/v1/settings/instance"): SETTINGS,
    ("DELETE", "/api/v1/settings/instance/{key}"): SETTINGS,
    ("GET", "/api/v1/me/settings/schema"): OWN_SETTINGS,
    ("GET", "/api/v1/me/settings"): OWN_SETTINGS,
    ("GET", "/api/v1/me/settings/history"): OWN_SETTINGS,
    ("PATCH", "/api/v1/me/settings"): OWN_SETTINGS,
    ("DELETE", "/api/v1/me/settings/{key}"): OWN_SETTINGS,
    ("GET", "/api/v1/me/memory"): OWN_MEMORY,
    ("POST", "/api/v1/me/memory/{list_key}/sync"): OWN_MEMORY,
    ("GET", "/api/v1/edges/deleted"): RECENTLY_DELETED,
    ("POST", "/api/v1/edges/{edge_id}/restore"): RECENTLY_DELETED,
    ("DELETE", "/api/v1/edges/{edge_id}/purge"): RECENTLY_DELETED,
    ("GET", "/api/v1/nodes/deleted"): RECENTLY_DELETED,
    ("POST", "/api/v1/nodes/{node_id}/restore"): RECENTLY_DELETED,
    ("DELETE", "/api/v1/nodes/{node_id}/purge"): RECENTLY_DELETED,
    ("GET", "/api/v1/views/deleted"): RECENTLY_DELETED,
    ("POST", "/api/v1/views/{view_id}/restore"): RECENTLY_DELETED,
    ("DELETE", "/api/v1/views/{view_id}/purge"): RECENTLY_DELETED,
    ("GET", "/api/v1/collections/deleted"): RECENTLY_DELETED,
    ("POST", "/api/v1/collections/{collection_id}/restore"): RECENTLY_DELETED,
    ("DELETE", "/api/v1/collections/{collection_id}/purge"): RECENTLY_DELETED,
    (
        "POST",
        "/api/v1/backups",
    ): "administrator-only instance archive; tested by backup router permission tests",
    (
        "GET",
        "/api/v1/backups",
    ): "administrator-only instance archive; tested by backup router permission tests",
    ("POST", "/api/v1/backups/upload"): "administrator-only verified instance upload",
    ("POST", "/api/v1/backups/prune"): "administrator-only instance retention",
    (
        "POST",
        "/api/v1/backups/{backup_id}/verify",
    ): "administrator-only instance verification",
    (
        "GET",
        "/api/v1/backups/{backup_id}/download",
    ): "administrator-only instance download",
    ("DELETE", "/api/v1/backups/{backup_id}"): "administrator-only instance deletion",
    (
        "POST",
        "/api/v1/backups/restore",
    ): "public only before setup; shared-lock and rate-limit integration tests",
    (
        "GET",
        "/api/v1/backups/restore/progress",
    ): "public and unowned: phase counts only, 404 unless a restore reported recently",
    (
        "POST",
        "/api/v1/me/exports",
    ): "personal snapshots and dedicated two-user export API tests",
    ("GET", "/api/v1/me/import"): (
        "own account only: says whether the caller's account is empty; the "
        + "application test checks another person's content does not count"
    ),
    (
        "GET",
        "/api/v1/me/exports/{export_id}/download",
    ): "private owner namespace; API test checks foreign exports return 404",
    (
        "GET",
        "/api/v1/me/exports",
    ): "private owner namespace; API test checks each account lists only its own",
    (
        "DELETE",
        "/api/v1/me/exports/{export_id}",
    ): "private owner namespace; API test checks foreign exports return 404",
    (
        "POST",
        "/api/v1/me/import",
    ): "two-user API and Postgres tests cover owner stamping and isolation",
    (
        "POST",
        "/api/v1/imports/items",
    ): _IMPORT_FILES,
    (
        "GET",
        "/api/v1/imports/items",
    ): _IMPORT_FILES,
    (
        "GET",
        "/api/v1/imports/items/{file_id}",
    ): _IMPORT_FILES,
    (
        "DELETE",
        "/api/v1/imports/items/{file_id}",
    ): _IMPORT_FILES,
    (
        "POST",
        "/api/v1/imports/items/{file_id}/inspect",
    ): _IMPORT_FILES,
    (
        "POST",
        "/api/v1/imports/items/{file_id}/plan",
    ): _IMPORT_FILES,
    (
        "GET",
        "/api/v1/imports/items/{file_id}/mappings",
    ): _IMPORT_FILES,
    (
        "POST",
        "/api/v1/imports/items/{file_id}/run",
    ): _IMPORT_FILES,
    (
        "POST",
        "/api/v1/imports/items/{file_id}/bundle/plan",
    ): _IMPORT_FILES,
    (
        "POST",
        "/api/v1/imports/items/{file_id}/undo",
    ): _IMPORT_FILES,
    (
        "POST",
        "/api/v1/imports/items/{file_id}/bundle/run",
    ): _IMPORT_FILES,
    ("POST", "/api/v1/imports/mappings"): CREATES_OWN,
    ("GET", "/api/v1/imports/mappings"): _MAPPINGS,
    ("GET", "/api/v1/imports/mappings/{mapping_id}"): _MAPPINGS,
    ("PATCH", "/api/v1/imports/mappings/{mapping_id}"): _MAPPINGS,
    ("DELETE", "/api/v1/imports/mappings/{mapping_id}"): _MAPPINGS,
    ("GET", "/api/health"): PUBLIC,
    ("GET", "/api/health/ready"): PUBLIC,
    ("GET", "/api/v1/system/version"): PUBLIC,
    ("GET", "/manifest.webmanifest"): PUBLIC,
    ("GET", "/api/favicon.ico"): PUBLIC,
    ("GET", "/api/docs/favicon.svg"): PUBLIC,
    ("GET", "/api/docs/logo.svg"): PUBLIC,
    ("GET", "/api/docs/swagger-init.js"): PUBLIC,
    ("GET", "/api/openapi.json"): PUBLIC,
    ("GET", "/api/docs"): PUBLIC,
    ("GET", "/api/docs/oauth2-redirect"): PUBLIC,
    ("GET", "/api/redoc"): PUBLIC,
    ("GET", "/api/v1/auth/status"): PUBLIC,
    ("POST", "/api/v1/auth/setup"): PUBLIC,
    ("POST", "/api/v1/auth/login"): PUBLIC,
    ("POST", "/api/v1/auth/logout"): OWN_SESSION,
    ("GET", "/api/v1/me"): OWN_SESSION,
    ("PATCH", "/api/v1/me"): OWN_SESSION,
    ("POST", "/api/v1/me/password"): OWN_SESSION,
    ("PUT", "/api/v1/me/avatar"): OWN_SESSION,
    ("POST", "/api/v1/me/avatar/cat"): OWN_SESSION,
    ("DELETE", "/api/v1/me/avatar"): OWN_SESSION,
    (
        "GET",
        "/api/v1/users/{user_id}/avatar/{size}",
    ): "pictures show who people are, so every signed-in person may load them",
    ("GET", "/api/v1/me/permissions"): OWN_SESSION,
    ("GET", "/api/v1/me/devices"): OWN_SESSION,
    ("DELETE", "/api/v1/me/devices/{device_id}"): OWN_SESSION,
    ("PATCH", "/api/v1/me/devices/{device_id}"): OWN_SESSION,
    ("GET", "/api/v1/me/devices/suggestions"): OWN_SESSION,
    ("POST", "/api/v1/me/devices/{device_id}/adopt"): OWN_SESSION,
    (
        "PATCH",
        "/api/v1/devices/{device_id}",
    ): "permission-gated: administrators rename devices",
    ("GET", "/api/v1/me/sessions"): OWN_SESSION,
    ("DELETE", "/api/v1/me/sessions/{session_id}"): OWN_SESSION,
    ("DELETE", "/api/v1/me/sessions"): OWN_SESSION,
    (
        "GET",
        "/api/v1/sessions",
    ): "permission-gated: administrators list active sessions",
    (
        "DELETE",
        "/api/v1/sessions/{session_id}",
    ): "permission-gated: administrators revoke sessions",
    ("GET", "/api/v1/node-types"): VOCABULARY,
    ("GET", "/api/v1/node-types/{node_type_id}"): VOCABULARY,
    ("POST", "/api/v1/node-types"): VOCABULARY,
    ("PATCH", "/api/v1/node-types/{node_type_id}"): VOCABULARY,
    ("POST", "/api/v1/node-types/{node_type_id}/parent/plan"): VOCABULARY,
    ("GET", "/api/v1/node-types/{node_type_id}/subtypes/fields"): VOCABULARY,
    ("POST", "/api/v1/node-types/{node_type_id}/subtypes/fields/{key}/promote"): (
        VOCABULARY
    ),
    ("GET", "/api/v1/edge-types"): VOCABULARY,
    ("GET", "/api/v1/edge-types/{edge_type_id}"): VOCABULARY,
    ("POST", "/api/v1/edge-types"): VOCABULARY,
    ("PATCH", "/api/v1/edge-types/{edge_type_id}"): VOCABULARY,
    ("POST", "/api/v1/presets"): CREATES_OWN,
    ("POST", "/api/v1/areas"): CREATES_OWN,
    ("POST", "/api/v1/bundles/import"): CREATES_OWN,
    ("POST", "/api/v1/bundles/import/plan"): CREATES_OWN,
    ("POST", "/api/v1/bundles/export"): EXPORT_BY_IDS,
    ("POST", "/api/v1/bundles/export/archive"): EXPORT_BY_IDS,
    ("POST", "/api/v1/bundles/export/archive/plan"): EXPORT_BY_IDS,
    ("GET", "/api/v1/bundles/export/collections/{collection_id}/options"): (
        EXPORT_OPTIONS
    ),
    ("POST", "/api/v1/nodes"): CREATES_OWN,
    ("POST", "/api/v1/collections"): CREATES_OWN,
    ("POST", "/api/v1/views"): CREATES_OWN,
    ("POST", "/api/v1/me/tokens"): CREATES_OWN,
    ("GET", "/api/v1/me/tokens/grants"): OWN_SESSION,
    ("POST", "/api/v1/media"): CREATES_OWN,
}


# ---- seeded ids and the parameter-name tables ----


@dataclass(frozen=True)
class Seed:
    """The ids of everything user A owns."""

    item: str
    item_version: str
    item2: str
    edge: str
    film: str
    edge_type: str
    collection: str
    view: str
    collection_slug: str
    smart: str
    smart_slug: str
    asset: str
    staged: str
    preset: str
    area: str
    user: str
    token: str
    run: str
    paused_run: str
    ended_run: str
    fill_run: str
    finding: str
    history_entry: str
    bulk_run: str
    film_entry: str
    edge_type_entry: str
    collection_entry: str
    preset_entry: str


PATH_PARAMS: dict[str, Callable[[Seed], str]] = {
    "node_id": lambda s: s.item,
    "run_id": lambda s: s.run,
    "finding_id": lambda s: s.finding,
    "item_id": lambda s: s.item,
    "edge_id": lambda s: s.edge,
    "history_entry_id": lambda s: s.history_entry,
    "bulk_run_id": lambda s: s.bulk_run,
    "node_type_id": lambda s: s.film,
    "edge_type_id": lambda s: s.edge_type,
    "collection_id": lambda s: s.collection,
    "view_id": lambda s: s.view,
    "asset_id": lambda s: s.asset,
    "user_id": lambda s: s.user,
    "token_id": lambda s: s.token,
    "preset_id": lambda s: s.preset,
    "area_id": lambda s: s.area,
    "pack_id": lambda _: PACK_ID,
    "entry_id": lambda _: "condition-grades",
    "key": lambda _: "rating",
    "provider": lambda _: "films",
    "rejection_id": lambda _: "0197c9a0-4b6e-7a53-8d1f-2c4e6a8b0d13",
    "size": lambda _: "64",
}
QUERY_PARAMS: dict[str, Callable[[Seed], str]] = {
    "q": lambda _: "xenomorph",
    "since": lambda _: "2000-01-01T00:00:00Z",
    "size": lambda _: "640",
    "type": lambda _: "film",
    "favourite": lambda _: "true",
    "connections": lambda _: "true",
    "kind": lambda _: "manual",
    "counts": lambda _: "false",
    "dismissed": lambda _: "true",
    "locked": lambda _: "false",  # nobody is locked out in the seed
    "collection": lambda s: s.collection,
    "node_id": lambda s: s.item,
    "item_id": lambda s: s.item,
    "id": lambda s: s.item,
    "after": lambda s: s.item,
    # Every list that sorts can sort by when it was created.
    "sort": lambda _: "created_at",
    "order": lambda _: "desc",
    "relationship": lambda _: "owns",
    "depth": lambda _: "1",
    "limit": lambda _: "50",
    "value": lambda _: "R",
    "sub_key": lambda _: "x",
    # The media DELETE routes name their attachment in the query.
    "target_type": lambda _: "node",
    "target_id": lambda s: s.item,
    "source_id": lambda s: s.item,
    "attribute_key": lambda _: "cover",
}
# Request-body recipes by OpenAPI schema name: kwargs for `client.request`.
_CSV_IMPORT: dict[str, Any] = {
    "files": {"file": ("c.csv", b"title\nAlien\n", "text/csv")},
    "data": {
        "item_type": "film",
        "mapping": '[{"column": "title", "target": "name"}]',
    },
}
BODIES: dict[str, Callable[[Seed], dict[str, Any]]] = {
    "UpdateNodeRequest": lambda s: {"json": {"name": "Stolen"}},
    "RefreshItemLinksRequest": lambda s: {"json": {"fresh": True}},
    "UpdateViewRequest": lambda s: {"json": {"name": "Stolen"}},
    "UndoRequest": lambda s: {"json": {"fields": ["tags"]}},
    "CollectionUndoRequest": lambda s: {"json": {"fields": ["description"]}},
    "PresetUndoRequest": lambda s: {"json": {"fields": ["description"]}},
    "CreateAreaRequest": lambda s: {
        "json": {"name": "Mine", "outline": [[[[0, 0], [1, 0], [1, 1], [0, 0]]]]}
    },
    "DuplicateNodeRequest": lambda s: {"json": {"name": "Stolen copy"}},
    "PromoteExtraSchemaFieldRequest": lambda s: {"json": {"node_type_id": s.film}},
    "ParentChangeRequest": lambda s: {"json": {"parent": None}},
    "SetTypeSourcesRequest": lambda s: {"json": {"sources": []}},
    "LinkItemRequest": lambda s: {"json": {"external_id": "m1"}},
    "RejectMatchRequest": lambda s: {
        "json": {"provider": "films", "external_id": "m2", "title": "Reloaded"}
    },
    "SaveSourcePictureRequest": lambda s: {
        "json": {"provider": "films", "ref": "poster", "as_cover": False}
    },
    "ApplyRunFillsRequest": lambda s: {"json": {"item_ids": None}},
    "StartRunRequest": lambda s: {"json": {"kind": "link", "item_ids": [s.item]}},
    "CombinedReviewRequest": lambda s: {"json": {"records": {"films": "m1"}}},
    "ApplyComparisonRequest": lambda s: {
        "json": {
            "version": s.item_version,
            "records": {"films": "m1"},
            "fields": [{"target": "name", "provider": "films"}],
        }
    },
    "NodeSearchRequest": lambda s: {
        "json": {
            "query": {
                "v": 1,
                "where": {
                    "op": "or",
                    "children": [
                        {"kind": "text", "q": "xenomorph"},
                        {"kind": "collection", "mode": "any", "in": [s.collection]},
                        {"kind": "collection", "mode": "none", "in": [s.smart]},
                        {"kind": "media", "mode": "has"},
                    ],
                },
            }
        }
    },
    "NodeAggregateRequest": lambda s: {
        "json": {
            "query": {"v": 1},
            "measures": [{"fn": "count"}, {"fn": "sum", "type": "film", "key": "x"}],
            "group_by": {"by": "tag"},
        }
    },
    "NodeSearchCountsRequest": lambda s: {
        "json": {
            "queries": {
                "everything": {"v": 1, "where": None, "sort": []},
                "mine": {
                    "v": 1,
                    "where": {
                        "op": "or",
                        "children": [
                            {"kind": "text", "q": "xenomorph"},
                            {"kind": "collection", "mode": "any", "in": [s.collection]},
                            {"kind": "collection", "mode": "none", "in": [s.smart]},
                            {"kind": "media", "mode": "has"},
                        ],
                    },
                },
            }
        }
    },
    "EdgeSearchRequest": lambda s: {
        "json": {"query": {"v": 1, "where": None, "sort": [{"by": "created"}]}}
    },
    "CreateEdgeRequest": lambda s: {
        "json": {"source_id": s.item, "target_id": s.item2, "type": "owns"}
    },
    "CreateEdgesRequest": lambda s: {
        "json": {"source_id": s.item, "target_ids": [s.item2], "type": "owns"}
    },
    "UpdateEdgeRequest": lambda s: {"json": {"attributes": {"k": "v"}}},
    "UpdatePresetRequest": lambda s: {"json": {"label": "Stolen"}},
    "UpdateMediaRequest": lambda s: {"json": {"filename": "mine.jpg"}},
    "FetchAndAttachMediaRequest": lambda s: {
        "json": {"target_id": s.item2, "field": "manual"}
    },
    "AttachMediaRequest": lambda s: {
        "json": {"target_type": "node", "target_id": s.item2}
    },
    "CoverRequest": lambda s: {"json": {"target_type": "node", "target_id": s.item}},
    "SetRequest": lambda s: {
        "json": {"target_type": "node", "target_id": s.item, "field_key": "box-photos"}
    },
    "UploadAndAttachMediaBody": lambda s: {
        "files": {"file": ("c.jpg", TINY_JPEG, "image/jpeg")},
        "data": {"target_type": "node", "target_id": s.item},
    },
    "InspectItemImportBody": lambda s: _CSV_IMPORT,
    "PlanItemImportBody": lambda s: _CSV_IMPORT,
    "ImportItemsBody": lambda s: _CSV_IMPORT,
    "UpdateCollectionRequest": lambda s: {"json": {"name": "Mine"}},
    "AddItemsRequest": lambda s: {"json": {"item_ids": [s.item2]}},
    "RemoveItemsRequest": lambda s: {"json": {"item_ids": [s.item2]}},
    "NodeMapRequest": lambda _: {
        "json": {
            "query": {"v": 1},
            "area": {"south": -90, "west": -180, "north": 90, "east": 180},
        }
    },
    "TimelineRequest": lambda s: {"json": {"about": s.item}},
    "TimelineConnectionsRequest": lambda s: {"json": {"about": s.item}},
    "TimelineSummaryRequest": lambda s: {"json": {"about": s.item}},
    "TimelineLanesRequest": lambda s: {
        "json": {"about": s.item, "lanes": {"by": "type"}}
    },
    "TimelineBandsRequest": lambda s: {
        "json": {"about": s.item, "lanes": {"by": "type"}, "bands": [{"only": [None]}]}
    },
    "UndatedRequest": lambda s: {"json": {"about": s.item}},
    "ConnectionsMapRequest": lambda s: {"json": {"start": s.item, "steps": 2}},
    "DeleteNodesRequest": lambda s: {"json": {"ids": [s.item2]}},
    "UpdateAreaRequest": lambda _: {"json": {"name": "Stolen"}},
    "TagNodesRequest": lambda s: {"json": {"ids": [s.item2], "add": ["stolen"]}},
    "CreateUserRequest": lambda s: {
        "json": {"username": "mallory", "display_name": "M", "password": PASSWORD}
    },
    "UpdateUserRequest": lambda s: {"json": {"display_name": "Renamed"}},
    "ResetPasswordRequest": lambda s: {"json": {"password": PASSWORD}},
    "RotateApiTokenRequest": lambda s: {"json": {"password": PASSWORD}},
}
# Routes whose B-side answer is legitimately a success (B acts on B's own data).
# Each check returns an error message or None; A's data is checked unchanged too.
SPECIAL: dict[Route, Callable[[Response], str | None]] = {}


def _unknown_items(response: Response) -> str | None:
    """A batch naming A's items fails like one naming items that never existed."""
    if response.status_code == 400 and "Unknown or deleted items" in response.text:
        return None
    return f"expected 400 Unknown or deleted items, got {response.status_code}"


def _aggregates_nothing(response: Response) -> str | None:
    """B's aggregate covers none of A's items: no sums, no groups."""
    if response.status_code != 200:
        return f"expected 200, got {response.status_code}"
    body = response.json()
    nothing = all(
        m["value"] in (0, None) and not m["currencies"] for m in body["measures"]
    )
    ungrouped = body["groups"] == [] and body["other"] is None
    if body["items"] == 0 and nothing and ungrouped:
        return None
    return f"read A's items: {body}"


def _maps_nothing(response: Response) -> str | None:
    """B's map has none of A's places, and counts none of A's items."""
    if response.status_code != 200:
        return f"expected 200, got {response.status_code}"
    body = response.json()
    if body["groups"] == [] and body["unplaced"] == 0:
        return None
    return f"read A's items: {body}"


SPECIAL[("POST", "/api/v1/nodes/aggregate")] = _aggregates_nothing
SPECIAL[("POST", "/api/v1/nodes/map")] = _maps_nothing
SPECIAL[("POST", "/api/v1/nodes/delete")] = _unknown_items
SPECIAL[("POST", "/api/v1/nodes/tags")] = _unknown_items


def _installed_for_b(response: Response) -> str | None:
    if response.status_code != 200:
        return f"B installing the pack for B should work, got {response.status_code}"
    return None


def _no_installation(response: Response) -> str | None:
    if response.status_code != 200:
        return f"expected 200, got {response.status_code}"
    shown = [p["id"] for p in response.json() if p["installation"] is not None]
    return f"B sees installations of {shown}" if shown else None


SPECIAL[("PUT", "/api/v1/examples/{pack_id}/installation")] = _installed_for_b


def _plan_ignores_a(response: Response) -> str | None:
    """A's installed copy neither blocks B nor clashes with B's types."""
    if response.status_code != 200:
        return f"B planning the pack for B should work, got {response.status_code}"
    body = response.json()
    if not body["ready"] or any(e["action"] != "create" for e in body["entities"]):
        return f"B's plan sees A's installation: {body}"
    return None


SPECIAL[("GET", "/api/v1/examples/{pack_id}/installation/plan")] = _plan_ignores_a


def _catalogue_installed_for_b(response: Response) -> str | None:
    if response.status_code != 200:
        return f"B installing an entry for B should work, got {response.status_code}"
    return None


def _catalogue_shows_b_nothing(response: Response) -> str | None:
    if response.status_code != 200:
        return f"expected 200, got {response.status_code}"
    shown = [e["id"] for e in response.json() if e["present"] > 0]
    return f"B sees A's installs of {shown}" if shown else None


SPECIAL[("PUT", "/api/v1/catalogue/{entry_id}/installation")] = (
    _catalogue_installed_for_b
)
SPECIAL[("GET", "/api/v1/catalogue")] = _catalogue_shows_b_nothing


def _catalogue_plan_ignores_a(response: Response) -> str | None:
    """What A already has is not counted as B's."""
    if response.status_code != 200:
        return f"B planning an entry for B should work, got {response.status_code}"
    body = response.json()
    if any(e["action"] != "create" for e in body["entities"]):
        return f"B's plan sees A's installs: {body}"
    return None


SPECIAL[("GET", "/api/v1/catalogue/{entry_id}/installation/plan")] = (
    _catalogue_plan_ignores_a
)


def _not_installed_for_b(response: Response) -> str | None:
    if (
        response.status_code == 409
        and response.json()["title"] == "PackNotInstalledError"
    ):
        return None
    return f"expected 409 PackNotInstalledError, got {response.status_code}"


SPECIAL[("GET", "/api/v1/examples")] = _no_installation
SPECIAL[("DELETE", "/api/v1/examples/{pack_id}/installation")] = _not_installed_for_b
ADMIN_PREFIXES = ("/api/v1/users", "/api/v1/sessions", "/api/v1/devices")
# Setup the positive control needs because the seed already did the thing.
POSITIVE_PREP: dict[Route, Callable[[World], None]] = {
    ("PUT", "/api/v1/examples/{pack_id}/installation"): lambda w: w.uninstall_pack(),
    ("DELETE", "/api/v1/node-types/{node_type_id}"): lambda w: w.remove_subtype(),
    ("POST", "/api/v1/node-types/{node_type_id}/restore"): lambda w: w.delete_film(),
    ("POST", "/api/v1/edge-types/{edge_type_id}/restore"): lambda w: w.delete_spare(),
    **{
        route: lambda w: w.turn_on_films()
        for route in (
            ("PUT", "/api/v1/enrichment/items/{item_id}/links/{provider}"),
            ("POST", "/api/v1/enrichment/items/{item_id}/rejections"),
            ("POST", "/api/v1/enrichment/items/{item_id}/pictures"),
            ("POST", "/api/v1/enrichment/items/{item_id}/links/refresh"),
            ("POST", "/api/v1/enrichment/items/{item_id}/comparison"),
            ("POST", "/api/v1/enrichment/items/{item_id}/comparison/apply"),
            ("POST", "/api/v1/enrichment/items/{item_id}/enrich"),
        )
    },
}


# ---- the world ----


def _pack() -> ExamplePack:
    return ExamplePack(
        id=PACK_ID,
        relationship_types=(
            BundleRelationshipType(ref="by", slug="demo-by", label="By"),
        ),
        item_types=(BundleItemType(ref="thing", slug="demo-thing", label="Thing"),),
        items=(
            BundleItem(ref="a", type_ref="thing", name="Pack A"),
            BundleItem(ref="b", type_ref="thing", name="Pack B"),
        ),
        connections=(BundleConnection(source_ref="a", target_ref="b", type_ref="by"),),
    )


_PASSING_READINESS = ReadinessReport(
    status=CheckStatus.PASS,
    checks={
        "database:responseTime": [
            CheckObservation(
                component_type="datastore",
                observed_value=1,
                observed_unit="ms",
                status=CheckStatus.PASS,
                time=datetime.now(UTC),
            )
        ]
    },
)


class WorldExternalConditions:
    """Media and collection facts read from the world's in-memory repositories."""

    def __init__(self, collections: CollectionsRepos, media: MediaRepos) -> None:
        self._collections = collections
        self._media = media

    def media_predicate(self, *_args: object) -> object:
        """Not used by the in-memory evaluator."""
        raise NotImplementedError

    def collection_predicate(self, *_args: object) -> object:
        """Not used by the in-memory evaluator."""
        raise NotImplementedError

    async def enabled_sources(self) -> frozenset[str] | None:
        """No source is checked in this world."""
        return None

    def source_link_predicate(self, *_args: object) -> object:
        """Not used by the in-memory evaluator."""
        raise NotImplementedError

    def source_link_matches(self, _node_id: uuid.UUID, mode: str, *_: object) -> bool:
        """No item in this world is linked to a source."""
        return mode == "none"

    async def sources_of_types(self, *_args: object) -> dict[str, frozenset[str]]:
        """No type in this world uses a source."""
        return {}

    def source_picture_predicate(self, *_args: object) -> object:
        """Not used by the in-memory evaluator."""
        raise NotImplementedError

    def source_picture_matches(self, *_args: object) -> bool:
        """No match in this world offers a picture."""
        return False

    def media_matches(
        self,
        node_id: uuid.UUID,
        mode: str,
        type: str | None,
        scope: ContentFilter,
        field: str | None = None,
        cover: bool | None = None,
    ) -> bool:
        """Whether the item has ready media owned inside `scope`."""
        assets = self._media.assets._assets  # type: ignore[attr-defined]
        found = False
        for attachment in self._media.attachments._store.values():  # type: ignore[attr-defined]
            asset = assets.get(attachment.asset_id)
            found = found or (
                attachment.target_id == node_id
                and asset is not None
                and asset.status == "attached"
                and scope.covers(asset.owner_id)
                and (field is None or attachment.field_key == field)
                and (cover is None or (attachment.attribute_key == "cover") == cover)
                and (
                    type is None
                    or asset.content_type.startswith("image/") == (type == "image")
                )
            )
        return found == (mode == "has")

    def collection_matches(
        self,
        node_id: uuid.UUID,
        collection_ids: Sequence[uuid.UUID] | None,
        scope: ContentFilter,
    ) -> bool:
        """Whether the item is on a live manual collection inside `scope`."""
        stored = self._collections.collections._collections  # type: ignore[attr-defined]
        members = self._collections.memberships._memberships  # type: ignore[attr-defined]
        for collection_id in stored if collection_ids is None else collection_ids:
            collection = stored.get(collection_id)
            if (
                collection is not None
                and not collection.is_deleted
                and scope.covers(collection.owner_id)
                and (collection_id, node_id) in members
            ):
                return True
        return False


def _media_source(
    media: MediaRepos, graph: GraphRepos, storage: InMemoryMediaStorage
) -> Callable[..., MediaPackSource]:
    """What an export reads its files from, for whoever is asking."""

    def source(actor: Annotated[Actor, Depends(get_current_actor)]) -> MediaPackSource:
        return MediaPackSource(
            in_memory_cover_stores(media, graph), actor, storage=storage
        )

    return source


class World:
    """The real app over in-memory repositories for every module."""

    def __init__(self, as_user: Callable[..., None]) -> None:
        self._as_user = as_user
        self.app: FastAPI = create_app()
        presets = PresetRepos(
            presets=InMemoryPresetRepository(), history=InMemoryPresetHistory()
        )
        collections = build_in_memory_collections_repos()
        media = make_in_memory_repos()
        external = WorldExternalConditions(collections, media)
        graph = build_in_memory_graph_repos(
            external=external, definitions=CollectionsDefinitions(collections)
        )
        installations = InMemoryRunRepository()
        examples = ExampleRepos(runs=installations)
        catalogue = InMemoryPackCatalogue()
        catalogue.add(_pack(), name="Demo", description="Demo examples")
        self.hasher = InMemoryPasswordHasher()
        self.identity = IdentityRepos(
            users=InMemoryUserRepository(),
            sessions=InMemorySessionRepository(),
            attempts=InMemorySignInAttemptRepository(),
            tokens=InMemoryApiTokenRepository(),
            devices=InMemoryDeviceRepository(),
        )
        storage = InMemoryMediaStorage()
        processor = InMemoryImageProcessor(longest_side=1000)

        def graph_target(
            actor: Annotated[Actor, Depends(get_current_actor)],
        ) -> GraphPackTarget:
            return GraphPackTarget(
                in_memory_graph_stores(graph, media, presets, collections), actor
            )

        def collection_target(
            actor: Annotated[Actor, Depends(get_current_actor)],
        ) -> CollectionPackTarget:
            return CollectionPackTarget(
                in_memory_collection_stores(collections, graph), actor
            )

        def cover_target(
            actor: Annotated[Actor, Depends(get_current_actor)],
        ) -> CoverPackTarget:
            return CoverPackTarget(
                in_memory_cover_stores(media, graph),
                actor,
                renderer=InMemoryCoverRenderer(),
                storage=storage,
                policy=ContentTypeAttachmentPolicy(),
                image_processor=processor,
            )

        def choice_source(
            actor: Annotated[Actor, Depends(get_current_actor)],
        ) -> PresetChoiceListSource:
            return PresetChoiceListSource(presets, ContentFilter.of(actor.id))

        def preset_target(
            actor: Annotated[Actor, Depends(get_current_actor)],
        ) -> PresetPackTarget:
            return PresetPackTarget(in_memory_preset_stores(presets, graph), actor)

        enrichment = EnrichmentRepos(
            links=InMemoryEnrichmentLinkRepository(),
            type_sources=InMemoryTypeSourceRepository(),
            runs=InMemoryEnrichmentRunRepository(),
            rejections=InMemoryRejectedMatchRepository(),
            findings=InMemoryCollectionFindingRepository(),
        )
        self.enrichment = enrichment
        o = self.app.dependency_overrides
        jobs = InMemoryJobQueue()
        o[get_job_queue] = lambda: jobs
        o[get_enrichment_uow] = lambda: create_in_memory_enrichment_uow(enrichment)
        o[get_enrichment_repos] = lambda: enrichment
        o[get_enrichment_item_types] = lambda: GraphItemTypes(graph)
        o[get_enrichment_item_fields] = lambda: GraphItemFields(
            graph, UpdateNode(create_in_memory_graph_uow(graph), get_access_guard())
        )
        o[get_graph_uow] = lambda: create_in_memory_graph_uow(graph)
        o[get_graph_repos] = lambda: graph
        o[get_collections_uow] = lambda: create_in_memory_collections_uow(collections)
        o[get_collections_repos] = lambda: collections
        views = ViewsRepos(views=InMemoryViewRepository())
        o[get_views_uow] = lambda: create_in_memory_views_uow(views)
        o[get_views_repos] = lambda: views
        o[get_filter_checker] = lambda: GraphFilterChecker(graph)
        o[get_media_uow] = lambda: create_in_memory_media_uow(media)
        o[get_media_repos] = lambda: media
        o[get_media_storage] = lambda: storage
        o[get_image_processor] = lambda: processor
        o[get_preset_uow] = lambda: create_in_memory_preset_uow(presets)
        o[get_preset_repos] = lambda: presets
        o[get_example_uow] = lambda: InMemoryUnitOfWork(examples)
        o[get_example_repos] = lambda: examples
        o[get_pack_catalogue] = lambda: catalogue
        o[get_identity_uow] = lambda: create_in_memory_identity_uow(self.identity)
        o[get_identity_repos] = lambda: self.identity
        o[get_password_hasher] = lambda: self.hasher
        o[get_decoy_hash] = lambda: self.hasher.hash("decoy")
        # The bridges run over the same in-memory repositories.
        o[get_attach_target_access] = lambda: GraphAttachTargetAccess(graph)
        o[get_media_item_links] = lambda: GraphItemLinks(graph)
        linked = InMemoryOutboundHttp()
        linked.reply(
            LINKED_FILE,
            OutboundResponse(
                url=LINKED_FILE, status=200, headers={}, body=b"%PDF-1.7\n%%EOF\n"
            ),
        )
        o[get_link_fetcher] = lambda: linked
        o[get_choice_list_source] = choice_source
        o[get_item_lookup] = lambda: GraphItemLookup(graph)
        o[get_collection_members] = lambda: CollectionsMembers(collections)

        @asynccontextmanager
        async def companion_items() -> AsyncIterator[GraphItemLookup]:
            yield GraphItemLookup(graph)

        @asynccontextmanager
        async def companion_targets() -> AsyncIterator[GraphAttachTargetAccess]:
            yield GraphAttachTargetAccess(graph)

        o[get_item_companions] = lambda: ItemCompanionCopier(
            guard=get_access_guard(),
            storage=storage,
            collections_uow=lambda: create_in_memory_collections_uow(collections),
            media_uow=lambda: create_in_memory_media_uow(media),
            items=companion_items,
            targets=companion_targets,
        )
        o[get_definition_checker] = lambda: GraphDefinitionChecker(graph)
        # Settings and preferences (searched for everyone) read an in-memory store too.
        setting_values = InMemorySettingValueRepository()
        o[get_setting_values] = lambda: setting_values
        # Readiness would otherwise open a real database connection.
        ready = InMemoryHealthCheckAdapter(_PASSING_READINESS)
        o[get_get_health_ready_use_case] = lambda: GetHealthReady(
            ready, get_access_guard()
        )
        o[get_get_health_ready_detail_use_case] = lambda: GetHealthReadyDetail(
            ready, get_access_guard()
        )
        o[get_preset_pack_target] = preset_target
        o[get_graph_pack_target] = graph_target
        o[get_collection_pack_target] = collection_target
        o[get_cover_pack_target] = cover_target
        o[get_media_pack_source] = _media_source(media, graph, storage)
        self.client = TestClient(self.app)

    def act_as(self, user_id: uuid.UUID, role: str = "member") -> TestClient:
        """Make every following request run as `user_id`."""
        self._as_user(self.app, user_id, role)
        actor = Actor(id=user_id, roles=frozenset({role}))
        self.app.dependency_overrides[get_identity_actor] = lambda: actor
        self.app.dependency_overrides[get_active_identity_actor] = lambda: actor
        self.app.dependency_overrides[get_signed_in_user] = lambda: pytest.fail(
            "identity routes must use get_identity_actor"
        )
        return self.client

    def seed(self) -> Seed:
        """Give A one of every kind of content, through the API."""
        user = User.create(
            username="alice",
            display_name="Alice",
            password_hash="not-a-real-hash",
            now=datetime.now(UTC),
        )
        assert self.client.portal is not None
        self.client.portal.call(self.identity.users.add, user)
        token = self._seed_token_owners()
        a = self.act_as(ALICE)
        film = _created(
            a.post("/api/v1/node-types", json={"slug": "film", "label": "F"})
        )
        # A subtype, so the parent's subtypes are not an empty answer for its owner.
        _created(
            a.post(
                "/api/v1/node-types",
                json={"slug": "short", "label": "Short", "parent": "film"},
            )
        )
        item = _created(
            a.post(
                "/api/v1/nodes",
                json={
                    "name": "Xenomorph Alpha",
                    "type": "film",
                    "description": "xenomorph",
                    "attributes": {"rating": "R"},
                    "extra_schema": {
                        "type": "object",
                        "properties": {
                            "rating": {
                                "type": "string",
                                "x-menagerist": {"kind": "text"},
                            }
                        },
                    },
                    "favourite": True,
                },
            )
        )
        # One change of A's, to be undone; the item's version is read after it.
        patched = a.patch(f"/api/v1/nodes/{item['id']}", json={"tags": ["seeded"]})
        assert patched.status_code == 200, patched.text
        item = patched.json()
        history_entry = a.get(f"/api/v1/nodes/{item['id']}/history").json()[0]["id"]
        # With a link field, so a copy of the file it points to can be kept.
        item2 = _created(
            a.post(
                "/api/v1/nodes",
                json={
                    "name": "Ripley Beta",
                    "attributes": {"manual": LINKED_FILE},
                    "extra_schema": {
                        "type": "object",
                        "properties": {
                            "manual": {
                                "type": "string",
                                "x-menagerist": {"kind": "url"},
                            }
                        },
                    },
                },
            )
        )
        # A bulk action of A's, to be undone.
        bulk = a.post(
            "/api/v1/nodes/tags", json={"ids": [item2["id"]], "add": ["bulk"]}
        )
        assert bulk.status_code == 200, bulk.text
        bulk_run = a.get(f"/api/v1/nodes/{item2['id']}/history").json()[0]["run_id"]
        edge = _created(
            a.post(
                "/api/v1/edges",
                json={
                    "source_id": item["id"],
                    "target_id": item2["id"],
                    "type": "owns",
                },
            )
        )
        # "owns" holds what it points at, so contents and path have an answer.
        owns = next(
            t for t in a.get("/api/v1/edge-types").json() if t["slug"] == "owns"
        )
        assert (
            a.patch(
                f"/api/v1/edge-types/{owns['id']}", json={"holder": "source"}
            ).status_code
            == 200
        )
        # Unused, so the admin-only delete has something it may remove.
        edge_type = _created(
            a.post("/api/v1/edge-types", json={"slug": "spare", "label": "Spare"})
        )
        # One change to each kind of type, to be undone.
        for kind, ident in (
            ("node-types", film["id"]),
            ("edge-types", edge_type["id"]),
        ):
            changed = a.patch(f"/api/v1/{kind}/{ident}", json={"description": "Seeded"})
            assert changed.status_code == 200, changed.text
        film_entry = a.get(f"/api/v1/node-types/{film['id']}/history").json()[0]["id"]
        edge_type_entry = a.get(f"/api/v1/edge-types/{edge_type['id']}/history").json()[
            0
        ]["id"]
        collection = _created(
            a.post("/api/v1/collections", json={"name": "Alpha Collection"})
        )
        favoured = a.patch(
            f"/api/v1/collections/{collection['id']}", json={"favourite": True}
        )
        assert favoured.status_code == 200, favoured.text
        assert (
            a.put(
                f"/api/v1/collections/{collection['id']}/items",
                json={"item_ids": [item["id"]]},
            ).status_code
            == 200
        )
        smart = _created(
            a.post(
                "/api/v1/collections",
                json={"name": "Alpha Smart", "definition": SMART_DEFINITION},
            )
        )
        assert smart["item_count"] == 1, smart
        asset = _created(
            a.post(
                "/api/v1/media/attachments",
                # The marker the in-memory processor reads as a location, so that
                # asking where A's picture was taken has something to leak.
                files={"file": ("poster-alpha.jpg", TINY_JPEG + b"GPS", "image/jpeg")},
                data={"target_type": "node", "target_id": item["id"]},
            )
        )
        # So that asking for the files on A's connection has something to leak.
        _created(
            a.post(
                "/api/v1/media/attachments",
                files={"file": ("receipt-alpha.jpg", TINY_JPEG, "image/jpeg")},
                data={"target_type": "edge", "target_id": edge["id"]},
            )
        )
        cover = a.post(
            f"/api/v1/media/{asset['asset_id']}/attachments/cover",
            json={"target_type": "node", "target_id": item["id"]},
        )
        assert cover.status_code == 200, cover.text
        staged = _created(
            a.post(
                "/api/v1/media", files={"file": ("staged.jpg", TINY_JPEG, "image/jpeg")}
            )
        )
        preset = _created(
            a.post(
                "/api/v1/presets",
                json={
                    "kind": "choice_list",
                    "label": "Alpha genres",
                    "definition": {"options": ["Rock"]},
                },
            )
        )
        # One change to the preset and the collection, to be undone.
        for kind, ident in (
            ("presets", preset["id"]),
            ("collections", collection["id"]),
        ):
            changed = a.patch(f"/api/v1/{kind}/{ident}", json={"description": "Seeded"})
            assert changed.status_code == 200, changed.text
        preset_entry = a.get(f"/api/v1/presets/{preset['id']}/history").json()[0]["id"]
        collection_entry = a.get(
            f"/api/v1/collections/{collection['id']}/history"
        ).json()[0]["id"]
        area = _created(
            a.post(
                "/api/v1/areas",
                json={
                    "name": "Alpha wood",
                    "outline": [[[[0, 0], [1, 0], [1, 1], [0, 0]]]],
                },
            )
        )
        installed = a.put(f"/api/v1/examples/{PACK_ID}/installation")
        assert installed.status_code == 200, installed.text
        runs = self._seed_runs(ALICE, uuid.UUID(item["id"]), uuid.UUID(item2["id"]))
        return Seed(
            run=runs[0],
            paused_run=runs[1],
            ended_run=runs[2],
            fill_run=runs[3],
            finding=self._seed_finding(ALICE),
            history_entry=history_entry,
            bulk_run=bulk_run,
            film_entry=film_entry,
            edge_type_entry=edge_type_entry,
            collection_entry=collection_entry,
            preset_entry=preset_entry,
            item=item["id"],
            item_version=item["updated_at"],
            item2=item2["id"],
            edge=edge["id"],
            film=film["id"],
            edge_type=edge_type["id"],
            collection=collection["id"],
            view=_created(
                a.post(
                    "/api/v1/views",
                    json={
                        "name": "Alpha View",
                        "setup": {"kind": "map", "q": "Xenomorph Alpha"},
                    },
                )
            )["id"],
            collection_slug=collection["slug"],
            smart=smart["id"],
            smart_slug=smart["slug"],
            asset=asset["asset_id"],
            staged=staged["id"],
            preset=preset["id"],
            area=area["id"],
            user=str(user.id),
            token=str(token),
        )

    def _seed_finding(self, owner: uuid.UUID) -> str:
        """A gap that a scan found for the person."""
        assert self.client.portal is not None
        finding = CollectionFinding.create(
            owner,
            provider="tmdb",
            hub_kind="collection",
            hub_id="c1",
            hub_title="Alpha collection",
            group_label="Films",
            work_kind="movie",
            have=2,
            total=3,
            at_least=False,
            missing=(MissingRecord(external_id="m3", title="Alpha three"),),
            owned_item_ids=(),
        )
        self.client.portal.call(self.enrichment.findings.add, finding)
        return str(finding.id)

    def _seed_runs(
        self, owner: uuid.UUID, item: uuid.UUID, item2: uuid.UUID
    ) -> list[str]:
        """A run waiting with one item done, a paused, an ended and a fill one."""
        assert self.client.portal is not None
        made = []
        for end in ("waiting", "paused", "ended", "fill"):
            kind = RunKind.FILL if end == "fill" else RunKind.LINK
            run = EnrichmentRun.create(owner, kind, (item, item2), grants=None)
            run.start(run.created_at)
            run.record(ItemResult(item_id=item, choose=("films",)))
            if end == "waiting":
                run.yield_turn()
            elif end == "paused":
                run.pause()
            else:
                run.cancel(run.created_at)
            self.client.portal.call(self.enrichment.runs.add, run)
            made.append(str(run.id))
        return made

    def _seed_token_owners(self) -> uuid.UUID:
        """Give the acting A and B account rows and A one token; return its id.

        Rotation checks the actor's password, so the actors need real accounts.
        """
        assert self.client.portal is not None
        now = datetime.now(UTC)
        for actor_id, name in ((ALICE, "alice-actor"), (BOB, "bob-actor")):
            account = User.create(
                username=name,
                display_name=name,
                password_hash=self.hasher.hash(PASSWORD),
                now=now,
            )
            account.id = actor_id
            self.client.portal.call(self.identity.users.add, account)
        token = ApiToken.create(
            token_id=uuid.uuid7(),
            user_id=ALICE,
            name="Alpha script",
            secret_hash="not-a-real-hash",
            grants={"graph:item:read"},
            now=now,
            expires_at=now + timedelta(days=30),
        )
        self.client.portal.call(self.identity.tokens.add, token)
        return token.id

    def uninstall_pack(self) -> None:
        """Let A install the pack again."""
        removed = self.act_as(ALICE).delete(f"/api/v1/examples/{PACK_ID}/installation")
        assert removed.status_code == 200, removed.text

    def turn_on_films(self) -> None:
        """Turn on a film source and set A's `film` type to use it."""
        films = InMemoryEnrichmentProvider(
            ProviderInfo(
                key="films",
                label="Films",
                kinds=(RecordKind(key="movie", label="Movies"),),
                pictures_saveable=True,
            ),
            {"movie": {"m1": ("Xenomorph", {"title": "Xenomorph"})}},
        )
        films.large_images["poster"] = ProviderImage(
            content_type="image/jpeg", data=TINY_JPEG
        )
        o = self.app.dependency_overrides
        o[get_provider_registry] = lambda: ProviderRegistry([films])
        o[get_provider_settings] = lambda: InMemoryProviderSettings(["films"])
        a = self.act_as(ALICE)
        film = next(
            t for t in a.get("/api/v1/node-types").json() if t["slug"] == "film"
        )
        saved = a.put(
            f"/api/v1/enrichment/types/{film['id']}/sources",
            json={"sources": [{"provider": "films", "kind": "movie"}]},
        )
        assert saved.status_code == 200, saved.text

    def remove_subtype(self) -> None:
        """Let A delete `film`, which cannot go while it has a subtype."""
        a = self.act_as(ALICE)
        types = a.get("/api/v1/node-types").json()
        short = next(t for t in types if t["slug"] == "short")
        removed = a.delete(f"/api/v1/node-types/{short['id']}")
        assert removed.status_code == 204, removed.text

    def delete_film(self) -> None:
        """Let A delete `film` (after its subtype), so it can be restored."""
        self.remove_subtype()
        a = self.act_as(ALICE)
        film = next(
            t for t in a.get("/api/v1/node-types").json() if t["slug"] == "film"
        )
        removed = a.delete(f"/api/v1/node-types/{film['id']}")
        assert removed.status_code == 204, removed.text

    def delete_spare(self) -> None:
        """Delete A's unused connection type, as an admin, so it can be restored."""
        admin = self.act_as(ADMIN, "admin")
        spare = next(
            t
            for t in self.act_as(ALICE).get("/api/v1/edge-types").json()
            if t["slug"] == "spare"
        )
        removed = admin.delete(f"/api/v1/edge-types/{spare['id']}")
        assert removed.status_code == 204, removed.text

    def snapshot(self, seed: Seed) -> dict[str, object]:
        """A's own view of all its content, to prove B's call changed nothing."""
        a = self.act_as(ALICE)
        urls = [
            "/api/v1/nodes",
            f"/api/v1/nodes/{seed.item}",
            "/api/v1/edges",
            f"/api/v1/edges/{seed.edge}",
            "/api/v1/views",
            f"/api/v1/views/{seed.view}",
            "/api/v1/collections",
            f"/api/v1/collections/{seed.collection}",
            f"/api/v1/collections/{seed.smart}",
            f"/api/v1/nodes?collection={seed.smart}",
            f"/api/v1/nodes/{seed.item}/media",
            f"/api/v1/edges/{seed.edge}/media",
            f"/api/v1/media/{seed.asset}",
            f"/api/v1/media/{seed.staged}",
            "/api/v1/examples/entities",
        ]
        view: dict[str, object] = {}
        for url in urls:
            response = a.get(url)
            view[url] = (response.status_code, response.text)
        content = a.get(f"/api/v1/media/{seed.asset}/content")
        view["content"] = hashlib.sha256(content.content).hexdigest()
        return view


@pytest.fixture
def world(as_user: Callable[..., None]) -> Iterator[World]:
    """Own the isolation world's client for the duration of one test."""
    instance = World(as_user)
    # This in-memory world does not run startup probes against real infrastructure.
    instance.app.router.lifespan_context = lambda _: nullcontext()
    with ExitStack() as stack:
        stack.callback(instance.client.close)
        stack.enter_context(instance.client)
        yield instance


def test_world_reuses_event_loop_between_requests(world: World) -> None:
    """Requests must share a live loop instead of opening sockets per request."""
    loops: list[asyncio.AbstractEventLoop] = []

    @world.app.get("/test-event-loop")
    async def event_loop() -> None:
        loops.append(asyncio.get_running_loop())

    for _ in range(2):
        assert world.client.get("/test-event-loop").status_code == 200
    assert loops[0] is loops[1]
    assert not loops[0].is_closed()


def _created(response: Response) -> dict[str, Any]:
    assert response.status_code in (200, 201), response.text
    body: dict[str, Any] = response.json()
    return body


# ---- route table and case generation ----


def route_table(app: FastAPI) -> set[Route]:
    """Every (method, path) the app serves, mounted routers and mounts included."""
    found: set[Route] = set()

    def visit(routes: Any) -> None:  # noqa: ANN401
        for route in routes:
            if hasattr(route, "effective_candidates"):
                visit(route.effective_candidates())
                continue
            path = getattr(route, "path_format", None) or getattr(route, "path", None)
            assert path is not None, f"unreadable route {route!r}"
            methods = getattr(route, "methods", None)
            if methods is None:
                if getattr(route, "name", None) != "spa":
                    found.add(("MOUNT", path))
                continue
            found.update((m, path) for m in methods if m not in {"HEAD", "OPTIONS"})

    visit(app.routes)
    return found


@dataclass(frozen=True)
class Case:
    """One call to make as B (and, as a positive control, as A)."""

    method: str
    template: str
    variant: str

    @property
    def id(self) -> str:
        """The test id: method, route template and variant."""
        return f"{self.method} {self.template} [{self.variant}]"


def _operations(app: FastAPI) -> dict[Route, dict[str, Any]]:
    paths: dict[str, dict[str, Any]] = app.openapi()["paths"]
    return {(m.upper(), p): op for p, item in paths.items() for m, op in item.items()}


# Routes that also run against a staged (unattached) asset.
STAGED_TOO: set[Route] = {
    ("GET", "/api/v1/media/{asset_id}"),
    ("GET", "/api/v1/media/{asset_id}/content"),
    ("GET", "/api/v1/media/{asset_id}/thumbnail"),
    ("PATCH", "/api/v1/media/{asset_id}"),
    ("DELETE", "/api/v1/media/{asset_id}"),
}
STREAMS = ("/content", "/thumbnail")  # file streams send an ETag too
# Routes that also run against A's smart collection (its `collection_id` or the
# `collection` query). Its membership routes are a 409 even for A, so they are
# checked in `test_user_b_cannot_edit_a_smart_collections_membership`.
SMART_TOO: set[Route] = {
    ("GET", "/api/v1/collections/{collection_id}"),
    ("GET", "/api/v1/collections/{collection_id}/items/count"),
    ("PATCH", "/api/v1/collections/{collection_id}"),
    ("DELETE", "/api/v1/collections/{collection_id}"),
    ("GET", "/api/v1/nodes"),
}
# Routes whose `collection_id` also accepts A's slug. Smart ones also run against
# A's smart collection by slug (its membership routes are covered separately).
SLUG_TOO: set[Route] = {
    ("GET", "/api/v1/collections/{collection_id}"),
    ("GET", "/api/v1/collections/{collection_id}/items/count"),
    ("PATCH", "/api/v1/collections/{collection_id}"),
    ("DELETE", "/api/v1/collections/{collection_id}"),
    ("PUT", "/api/v1/collections/{collection_id}/items"),
}
SMART_DEFINITION: dict[str, Any] = {
    "v": 1,
    "where": {"op": "and", "children": [{"kind": "text", "q": "xenomorph"}]},
}
# Steps that only make sense for a run in another state than the waiting one.
RUN_FOR: dict[Route, Callable[[Seed], str]] = {
    ("POST", "/api/v1/enrichment/runs/{run_id}/resume"): lambda s: s.paused_run,
    ("POST", "/api/v1/enrichment/runs/{run_id}/undo"): lambda s: s.ended_run,
    ("POST", "/api/v1/enrichment/runs/{run_id}/apply"): lambda s: s.fill_run,
}


def _sends_etag(op: dict[str, Any]) -> bool:
    return "ETag" in op.get("responses", {}).get("200", {}).get("headers", {})


def _collection_variants(method: str, template: str) -> list[Case]:
    """The smart and by-slug variants of a collection route."""
    route = (method, template)
    variants = ["smart"] if route in SMART_TOO else []
    if route in SLUG_TOO:
        variants += ["slug", "smart-slug"] if route in SMART_TOO else ["slug"]
    return [Case(method, template, v) for v in variants]


def generate_cases(app: FastAPI) -> list[Case]:
    """The calls for every route that is not on the allow-list."""
    table = route_table(app)
    operations = _operations(app)
    cases: list[Case] = []
    for method, template in sorted(table - ALLOWED.keys()):
        op = operations.get((method, template), {})
        queries = [p["name"] for p in op.get("parameters", []) if p["in"] == "query"]
        cases.append(Case(method, template, "bare"))
        cases.extend(Case(method, template, f"query:{name}") for name in queries)
        if len(queries) > 1:
            cases.append(Case(method, template, "query:all"))
        if (method, template) in STAGED_TOO:
            cases.append(Case(method, template, "staged"))
        prefixes = ("", "smart-") if (method, template) in SMART_TOO else ("",)
        cases.extend(_collection_variants(method, template))
        for prefix in prefixes:
            if method == "GET" and (_sends_etag(op) or template.endswith(STREAMS)):
                cases.append(Case(method, template, f"{prefix}if-none-match"))
            elif method != "GET" and _sends_etag(operations.get(("GET", template), {})):
                cases.append(Case(method, template, f"{prefix}if-match"))
    return cases


def _fill(
    case: Case,
    table: dict[str, Callable[[Seed], str]],
    names: list[str],
    seed: Seed,
    kind: str,
) -> dict[str, str]:
    values: dict[str, str] = {}
    for name in names:
        if name not in table:
            pytest.fail(
                f"{case.method} {case.template}: no value for {kind} parameter "
                + f"{name!r}; add it to the {kind.upper()}_PARAMS table"
            )
        values[name] = table[name](seed)
    return values


# Where the generic value would match nothing of A's even for A.
# Optional parameters a route needs to reach A's seeded row: A's attachment is a cover.
QUERY_ALWAYS: dict[str, tuple[str, ...]] = {
    "/api/v1/media/{asset_id}/attachments": ("attribute_key",),
}
QUERY_OVERRIDES: dict[tuple[str, str], Any] = {
    ("/api/v1/views", "q"): "alpha",
    ("/api/v1/views", "kind"): "map",
    ("/api/v1/collections", "q"): "alpha",  # collections match on their name
    # A copy of the item's own type leaves nothing behind, so another is asked for.
    ("/api/v1/nodes/{node_id}/duplicate/plan", "type"): "short",
    ("/api/v1/node-types/{node_type_id}/fields/{key}/values", "q"): "R",
    ("/api/v1/presets", "q"): "alpha",  # presets match on their label
    ("/api/v1/edges", "q"): "owns",  # connections match on their type
    # A's one connection is "owns", from the item to the second item.
    ("/api/v1/edges", "type"): "owns",
    ("/api/v1/edges", "target_id"): lambda s: s.item2,
    ("/api/v1/me/tokens", "q"): "alpha",  # tokens match on their name
    ("/api/v1/users", "q"): "alice",  # accounts match on their username
    # These lists run by a key other than the id, so the cursor has to name it. The
    # tokens run newest first, so a date far ahead leaves every token after it.
    ("/api/v1/me/tokens", "after"): Cursor(
        sort=("created_at",),
        order=(SortOrder.DESC,),
        values=("2999-01-01T00:00:00.000000+00:00",),
        id=uuid.UUID(int=1),
    ).encode(),
    ("/api/v1/enrichment/runs", "after"): Cursor(
        sort=("created_at",),
        order=(SortOrder.DESC,),
        values=("2999-01-01T00:00:00.000000+00:00",),
        id=uuid.UUID(int=1),
    ).encode(),
    ("/api/v1/nodes/{node_id}/history", "after"): Cursor(
        sort=("created_at",),
        order=(SortOrder.DESC,),
        values=("2999-01-01T00:00:00.000000+00:00",),
        id=uuid.UUID(int=1),
    ).encode(),
    ("/api/v1/node-types/{node_type_id}/history", "after"): Cursor(
        sort=("created_at",),
        order=(SortOrder.DESC,),
        values=("2999-01-01T00:00:00.000000+00:00",),
        id=uuid.UUID(int=1),
    ).encode(),
    ("/api/v1/edge-types/{edge_type_id}/history", "after"): Cursor(
        sort=("created_at",),
        order=(SortOrder.DESC,),
        values=("2999-01-01T00:00:00.000000+00:00",),
        id=uuid.UUID(int=1),
    ).encode(),
    ("/api/v1/users", "after"): Cursor(
        sort=("username",), order=(SortOrder.ASC,), values=("",), id=uuid.UUID(int=1)
    ).encode(),
}


def _aim_at_smart(case: Case, values: dict[str, str], seed: Seed) -> dict[str, Any]:
    """For a smart variant, point the collection id or query at A's smart one."""
    if case.variant.endswith("slug"):
        smart = case.variant.startswith("smart")
        values["collection_id"] = seed.smart_slug if smart else seed.collection_slug
        return {}
    if not case.variant.startswith("smart"):
        return {}
    if "collection_id" in values:
        values["collection_id"] = seed.smart
        return {}
    return {"params": {"collection": seed.smart}}


def _aim_at_type_entry(case: Case, values: dict[str, str], seed: Seed) -> None:
    """A type's undo needs one of that type's own entries, not an item's."""
    if "/node-types/" in case.template and "history_entry_id" in values:
        values["history_entry_id"] = seed.film_entry
    elif "/edge-types/" in case.template and "history_entry_id" in values:
        values["history_entry_id"] = seed.edge_type_entry
    elif "/collections/" in case.template and "history_entry_id" in values:
        values["history_entry_id"] = seed.collection_entry
    elif "/presets/" in case.template and "history_entry_id" in values:
        values["history_entry_id"] = seed.preset_entry


def _aim_at_run(case: Case, values: dict[str, str], seed: Seed) -> None:
    """For a step a waiting run cannot take, point at A's run in the right state."""
    if run := RUN_FOR.get((case.method, case.template)):
        values["run_id"] = run(seed)


def build_request(
    case: Case, op: dict[str, Any], seed: Seed
) -> tuple[str, dict[str, Any]]:
    """Return the URL and `client.request` kwargs for a case, filled with A's ids."""
    path_names = re.findall(r"{(\w+)}", case.template)
    values = _fill(case, PATH_PARAMS, path_names, seed, "path")
    if case.variant == "staged":
        values["asset_id"] = seed.staged
    _aim_at_run(case, values, seed)
    _aim_at_type_entry(case, values, seed)
    kwargs = _aim_at_smart(case, values, seed)
    url = case.template.format(**values)
    query_names = [p["name"] for p in op.get("parameters", []) if p["in"] == "query"]
    # A required parameter is always sent, or the call would stop at a 422.
    required = [
        p["name"]
        for p in op.get("parameters", [])
        if p["in"] == "query" and p.get("required")
    ] + list(QUERY_ALWAYS.get(case.template, ()))
    if required and not case.variant.startswith("query:"):
        kwargs["params"] = _fill(case, QUERY_PARAMS, required, seed, "query")
    if case.variant.startswith("query:"):
        # `after` would skip A's first item, so the combined call leaves it out.
        chosen = (
            [n for n in query_names if n != "after"]
            if case.variant == "query:all"
            else [case.variant[6:]]
        )
        chosen = list(dict.fromkeys([*required, *chosen]))
        kwargs["params"] = _fill(case, QUERY_PARAMS, chosen, seed, "query")
        for (template, name), value in QUERY_OVERRIDES.items():
            if case.template == template and name in kwargs["params"]:
                kwargs["params"][name] = value(seed) if callable(value) else value
    content = op.get("requestBody", {}).get("content", {})
    if content:
        ref = next(iter(content.values()))["schema"]["$ref"]
        schema = ref.rsplit("/", 1)[-1]
        if schema not in BODIES:
            pytest.fail(
                f"{case.method} {case.template}: no body recipe for {schema!r}; "
                + "add it to BODIES"
            )
        kwargs.update(BODIES[schema](seed))
    return url, kwargs


def is_denied(response: Response, *, admin_only: bool = False) -> bool:
    """404 (403 only on admin-only routes), or a 200 with nothing in it."""
    if response.status_code == 404 or (admin_only and response.status_code == 403):
        return True
    if response.status_code != 200:
        return False
    if response.headers.get(
        "Total-Count", "0"
    ) != "0" or 'rel="next"' in response.headers.get("Link", ""):
        return False
    if "application/json" not in response.headers.get("content-type", ""):
        return False
    return _empty(response.json())


def _with_unknown_ids(
    url: str, kwargs: dict[str, Any], seed: Seed
) -> tuple[str, dict[str, Any]]:
    """The same request with every one of A's ids swapped for a random uuid."""
    # Item and relationship types are shared vocabulary every member can list, and an
    # item's version is a timestamp, not an id.
    shared = {seed.film, seed.edge_type, seed.item_version}
    swaps = {v: str(uuid.uuid7()) for v in vars(seed).values() if v not in shared}

    def swap(value: Any) -> Any:  # noqa: ANN401
        if isinstance(value, str):
            for old, new in swaps.items():
                value = value.replace(old, new)
            return value
        if isinstance(value, list):
            return [swap(v) for v in value]
        if isinstance(value, dict):
            return {k: swap(v) for k, v in value.items()}
        return value

    return swap(url), {k: (v if k == "files" else swap(v)) for k, v in kwargs.items()}


def _shape(response: Response) -> tuple[object, ...]:
    """Status plus problem type/title (or list length): what a caller can observe."""
    body = (
        response.json() if "json" in response.headers.get("content-type", "") else None
    )
    if isinstance(body, dict):
        return (response.status_code, body.get("type"), body.get("title"))
    return (response.status_code, len(body) if isinstance(body, list) else None)


# Variants whose value cannot match anything of A's even for A, and why.
EMPTY_FOR_A: dict[tuple[str, str], str] = {
    ("/api/v1/enrichment/sources", "bare"): (
        "no source is turned on by default, so nobody is offered one"
    ),
    ("/api/v1/enrichment/credits", "bare"): (
        "no source is on by default and nothing is kept from one, so none is owed"
    ),
    **{
        (template, "bare"): "no type has a source until someone chooses one"
        for template in (
            "/api/v1/enrichment/types/{node_type_id}/sources",
            "/api/v1/enrichment/items/{item_id}/sources",
        )
    },
    ("/api/v1/enrichment/items/{item_id}/rejections", "bare"): (
        "nothing is ruled out for an item until someone does"
    ),
    ("/api/v1/enrichment/findings", "query:dismissed"): (
        "nothing is set aside until someone does"
    ),
    ("/api/v1/nodes/{node_id}/contents", "query:after"): (
        "the cursor is the holder itself, which is not in its own contents"
    ),
    **{
        (
            "/api/v1/nodes/{node_id}/path",
            variant,
        ): "nothing holds A's item; it holds one"
        for variant in ("bare", "query:relationship", "query:depth", "query:all")
    },
    ("/api/v1/presets", "query:kind"): "no preset has the kind 'manual'",
    ("/api/v1/users/locks", "bare"): "nothing is locked until sign-ins fail",
    ("/api/v1/presets", "query:all"): "no preset has the kind 'manual'",
    ("/api/v1/search", "bare"): "blank text finds nothing",
    ("/api/v1/search", "query:limit"): "blank text finds nothing",
    ("/api/v1/search", "query:collection"): "blank text finds nothing",
    (
        "/api/v1/node-types/{node_type_id}/fields/{key}/usage",
        "query:sub_key",
    ): "'rating' is a plain value, so no sub-key 'x' exists",
    (
        "/api/v1/edge-types/{edge_type_id}/fields/{key}/usage",
        "query:sub_key",
    ): "the unused edge type has no attributes",
    (
        "/api/v1/edge-types/{edge_type_id}/fields/{key}/usage",
        "query:value",
    ): "the unused edge type has no attributes",
    (
        "/api/v1/node-types/{node_type_id}/fields/{key}/usage",
        "query:all",
    ): "value 'R' with sub-key 'x' matches no item",
    (
        "/api/v1/edge-types/{edge_type_id}/fields/{key}/usage",
        "query:all",
    ): "the unused edge type has no attributes",
    (
        "/api/v1/edge-types/{edge_type_id}/fields/{key}/usage",
        "bare",
    ): "the unused edge type has no attributes",
}


def _empty(body: object) -> bool:
    if isinstance(body, list):
        return not body
    if isinstance(body, dict):
        # Stale-condition warnings are not content; they are compared with an
        # unknown id's in the collection-condition test below.
        return all(_empty(v) for k, v in body.items() if k != "warnings")
    return body in (0, None, "", False)


_APP = create_app()
CASES = generate_cases(_APP)
OPERATIONS = _operations(_APP)
ADMIN_ROUTES = {
    route
    for route, op in OPERATIONS.items()
    if op.get("x-required-permission") in ADMIN_ONLY_ACTIONS
    or route[1].startswith(ADMIN_PREFIXES)
}


def _etag_headers(world: World, case: Case, seed: Seed) -> dict[str, str]:
    """The conditional header carrying A's current ETag for this resource."""
    kind = case.variant.removeprefix("smart-")
    if kind not in ("if-none-match", "if-match"):
        return {}
    base = "smart" if case.variant.startswith("smart-") else "bare"
    url, _ = build_request(Case("GET", case.template, base), {}, seed)
    etag = world.act_as(ALICE).get(url).headers.get("ETag")
    assert etag is not None, f"{case.id}: A's {url} sends no ETag"
    name = "If-None-Match" if kind == "if-none-match" else "If-Match"
    return {name: etag}


# ---- the tests ----


def test_every_route_is_allow_listed_or_generated() -> None:
    """A new route is generated (and so checked); a stale allow-list entry fails."""
    table = route_table(_APP)
    generated = {(c.method, c.template) for c in CASES}

    assert sorted(ALLOWED.keys() - table) == [], "stale allow-list entries"
    assert sorted(table - ALLOWED.keys() - generated) == []
    assert not generated & ALLOWED.keys()
    # The walk sees routes mounted straight on the app as well as the v1 router.
    assert len(table) >= 70, f"the route walk found only {len(table)} routes"
    assert ("GET", "/api/health") in table
    assert ("GET", "/api/v1/nodes/{node_id}") in table


def test_empty_and_query_override_entries_match_generated_cases() -> None:
    """An exemption or override that no generated case uses any more fails."""
    variants = {(c.template, c.variant) for c in CASES}
    stale_empty = sorted(str(key) for key in EMPTY_FOR_A if key not in variants)
    stale_queries = sorted(
        str(key)
        for key in QUERY_OVERRIDES
        if (key[0], f"query:{key[1]}") not in variants
        and (key[0], "query:all") not in variants
    )

    assert stale_empty == [], "stale EMPTY_FOR_A entries"
    assert stale_queries == [], "stale QUERY_OVERRIDES entries"


def test_generated_cases_cover_the_content_routes() -> None:
    """Sanity: lists, search, filters, ETags and media streams are all generated."""
    ids = {c.id for c in CASES}
    for expected in (
        "GET /api/v1/nodes [query:q]",
        "GET /api/v1/nodes [query:collection]",
        "GET /api/v1/nodes [smart]",
        "GET /api/v1/collections/{collection_id} [smart]",
        "GET /api/v1/collections/{collection_id}/items/count [bare]",
        "GET /api/v1/collections/{collection_id}/items/count [smart]",
        "GET /api/v1/collections/{collection_id} [smart-if-none-match]",
        "GET /api/v1/collections/{collection_id} [slug]",
        "GET /api/v1/collections/{collection_id} [smart-slug]",
        "GET /api/v1/collections/{collection_id}/items/count [slug]",
        "PATCH /api/v1/collections/{collection_id} [slug]",
        "DELETE /api/v1/collections/{collection_id} [slug]",
        "PUT /api/v1/collections/{collection_id}/items [slug]",
        "PATCH /api/v1/collections/{collection_id} [smart-if-match]",
        "GET /api/v1/nodes/{node_id} [if-none-match]",
        "PATCH /api/v1/nodes/{node_id} [if-match]",
        "GET /api/v1/media/{asset_id}/content [if-none-match]",
        "GET /api/v1/media/{asset_id}/thumbnail [bare]",
        "GET /api/v1/examples/entities [bare]",
    ):
        assert expected in ids


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_user_b_cannot_reach_user_a_content(case: Case, world: World) -> None:
    """B gets 404/403 or nothing at all; A's own view is untouched afterwards."""
    seed = world.seed()
    op = OPERATIONS.get((case.method, case.template), {})
    url, kwargs = build_request(case, op, seed)
    headers = _etag_headers(world, case, seed)
    # Reads cannot change anything, so only writes pay for the before/after view.
    writes = case.method != "GET"
    before = world.snapshot(seed) if writes else None

    admin_route = (case.method, case.template) in ADMIN_ROUTES
    bob = world.act_as(BOB)
    response = bob.request(case.method, url, headers=headers, **kwargs)

    special = SPECIAL.get((case.method, case.template))
    problem = (
        special(response)
        if special
        else (
            None
            if is_denied(response, admin_only=admin_route)
            else "expected 404 (403 only if admin-only) or an empty result"
        )
    )
    assert problem is None, (
        f"{case.id}: {problem}; got {response.status_code} {response.text[:300]}"
    )
    for canary in CANARIES:
        assert canary not in response.text, f"{case.id}: leaked {canary!r}"
    # A's ids must be indistinguishable from ids that never existed.
    ghost_url, ghost_kwargs = _with_unknown_ids(url, kwargs, seed)
    if (ghost_url, ghost_kwargs) != (url, kwargs):
        ghost = bob.request(case.method, ghost_url, headers=headers, **ghost_kwargs)
        assert _shape(ghost) == _shape(response), (
            f"{case.id}: existence leaks: A's id gives {_shape(response)}, "
            + f"an unknown id gives {_shape(ghost)}"
        )
    if before is not None:
        assert world.snapshot(seed) == before, f"{case.id}: changed A's content"


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_user_a_succeeds_on_the_same_call(case: Case, world: World) -> None:
    """Positive control: the same call as the owner works, so refusals are real."""
    seed = world.seed()
    op = OPERATIONS.get((case.method, case.template), {})
    url, kwargs = build_request(case, op, seed)
    headers = _etag_headers(world, case, seed)
    admin_only = (case.method, case.template) in ADMIN_ROUTES
    if prep := POSITIVE_PREP.get((case.method, case.template)):
        prep(world)
    caller = world.act_as(ADMIN, "admin") if admin_only else world.act_as(ALICE)

    response = caller.request(case.method, url, headers=headers, **kwargs)

    expected = 304 if case.variant.endswith("if-none-match") else None
    if expected is not None:
        assert response.status_code == expected, f"{case.id}: {response.text[:300]}"
    else:
        assert 200 <= response.status_code < 300, (
            f"{case.id}: A got {response.status_code} {response.text[:300]}"
        )
    # A must really see something, or B's empty answer would prove nothing.
    reads_json = (
        case.method == "GET"
        and response.status_code == 200
        and "json" in response.headers.get("content-type", "")
    )
    if reads_json and (case.template, case.variant) not in EMPTY_FOR_A:
        assert not _empty(response.json()), f"{case.id}: A's own answer is empty"


@pytest.mark.parametrize(
    "call",
    [
        lambda c, s: c.put(
            f"/api/v1/collections/{s.smart}/items", json={"item_ids": [s.item2]}
        ),
        lambda c, s: c.post(
            f"/api/v1/collections/{s.smart}/items/remove", json={"item_ids": [s.item]}
        ),
    ],
    ids=["put", "remove"],
)
def test_user_b_cannot_edit_a_smart_collections_membership(
    call: Callable[[TestClient, Seed], Response], world: World
) -> None:
    """B gets the 404 of an unknown collection; A gets the smart collection's 409."""
    seed = world.seed()
    ghost = replace(seed, smart=str(uuid.uuid7()))
    before = world.snapshot(seed)

    bob = world.act_as(BOB)
    response = call(bob, seed)
    unknown = call(bob, ghost)

    assert response.status_code == 404, response.text
    assert _shape(response) == _shape(unknown)
    assert world.snapshot(seed) == before
    owner = call(world.act_as(ALICE), seed)
    assert owner.status_code == 409
    assert owner.json()["title"] == "CollectionKindError"


def test_a_collection_condition_naming_a_foreign_collection_reads_like_an_unknown_one(
    world: World,
) -> None:
    """B's smart collection naming A's collection (or A's smart one) reveals nothing."""
    seed = world.seed()
    bob = world.act_as(BOB)

    def create(collection_id: str, mode: str) -> Response:
        condition = {"kind": "collection", "mode": mode, "in": [collection_id]}
        definition = {"v": 1, "where": {"op": "and", "children": [condition]}}
        return bob.post(
            "/api/v1/collections",
            json={"name": f"Mine {mode}", "definition": definition},
        )

    for foreign in (seed.collection, seed.smart):
        for mode in ("any", "none"):
            mine = create(foreign, mode)
            unknown = create(str(uuid.uuid7()), mode)
            assert mine.status_code == unknown.status_code == 201, mine.text
            assert mine.json()["warnings"] == unknown.json()["warnings"]
            assert mine.json()["warnings"], "the stale id is reported"
            count = bob.get(f"/api/v1/collections/{mine.json()['id']}/items/count")
            assert count.json()["count"] == 0, count.text


def test_searching_with_a_foreign_collection_reads_like_an_unknown_one(
    world: World,
) -> None:
    """B gets the 404 of a missing collection; A's search finds the item, marked."""
    seed = world.seed()
    ghost = str(uuid.uuid7())

    bob = world.act_as(BOB)
    response = bob.get(
        "/api/v1/search", params={"q": "Xenomorph", "collection": seed.collection}
    )
    unknown = bob.get("/api/v1/search", params={"q": "Xenomorph", "collection": ghost})

    assert response.status_code == 404, response.text
    assert _shape(response) == _shape(unknown)
    owner = world.act_as(ALICE).get(
        "/api/v1/search", params={"q": "Xenomorph", "collection": seed.collection}
    )
    assert owner.status_code == 200
    assert [h["ref"] for h in owner.json()["results"] if h["in_collection"]] == [
        seed.item
    ]


@pytest.mark.parametrize(
    ("path", "body"),
    [
        ("/api/v1/enrichment/lookup", {"text": "Xenomorph"}),
        (
            "/api/v1/enrichment/sources/films/kinds/movie/search",
            {"text": "Xenomorph"},
        ),
    ],
)
def test_finding_records_for_a_foreign_item_reads_like_an_unknown_one(
    world: World, path: str, body: dict[str, str]
) -> None:
    """B gets the 404 of a missing item; A finds the source's record for it."""
    seed = world.seed()
    world.turn_on_films()

    bob = world.act_as(BOB)
    response = bob.post(path, json={**body, "item_id": seed.item})
    unknown = bob.post(path, json={**body, "item_id": str(uuid.uuid7())})

    assert response.status_code == 404, response.text
    assert _shape(response) == _shape(unknown)
    owner = world.act_as(ALICE).post(path, json={**body, "item_id": seed.item})
    assert owner.status_code == 200, owner.text
    assert "m1" in owner.text


def _found(client: TestClient, text: str) -> set[tuple[str, str]]:
    """The (kind, ref) of everything the search returns for `text`."""
    response = client.get("/api/v1/search", params={"q": text})
    assert response.status_code == 200, response.text
    return {(h["kind"], h["ref"]) for h in response.json()["results"]}


def test_search_finds_saved_fields_packs_and_people_only_for_whom_they_belong(
    world: World,
) -> None:
    """B never finds A's saved fields, and only an administrator finds people."""
    seed = world.seed()

    # A's saved field is A's alone.
    assert ("saved_field", seed.preset) in _found(world.act_as(ALICE), "genres")
    assert not {k for k, _ in _found(world.act_as(BOB), "genres")} & {"saved_field"}

    # Example packs are listed for everyone who may read them, and nothing else leaks.
    assert ("example_pack", PACK_ID) in _found(world.act_as(BOB), PACK_ID)

    # People are for administrators: others get no user hit and no sign the kind exists.
    member_hits = world.act_as(BOB).get("/api/v1/search", params={"q": "alice"})
    assert member_hits.status_code == 200
    assert "user" not in {h["kind"] for h in member_hits.json()["results"]}
    assert member_hits.json()["failed"] == []
    assert ("user", seed.user) in _found(world.act_as(ADMIN, "admin"), "alice")


def _linking_schema(list_id: str) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "genre": {
                "type": "string",
                "x-menagerist": {"kind": "choice", "list": list_id},
            }
        },
    }


@pytest.mark.parametrize(
    ("route", "body"),
    [
        ("/api/v1/node-types", {"slug": "tape", "label": "Tape"}),
        ("/api/v1/edge-types", {"slug": "tapes", "label": "Tapes"}),
    ],
    ids=["item-type", "relationship-type"],
)
def test_a_type_naming_another_persons_list_is_rejected_like_an_unknown_one(
    route: str, body: dict[str, Any], world: World
) -> None:
    """B cannot link A's choice list; the refusal matches an id that never existed."""
    seed = world.seed()
    bob = world.act_as(BOB)

    foreign = bob.post(
        route, json={**body, "attributes_schema": _linking_schema(seed.preset)}
    )
    unknown = bob.post(
        route, json={**body, "attributes_schema": _linking_schema(str(uuid.uuid7()))}
    )
    own = world.act_as(ALICE).post(
        route, json={**body, "attributes_schema": _linking_schema(seed.preset)}
    )

    assert foreign.status_code == unknown.status_code == 400, foreign.text
    assert _shape(foreign) == _shape(unknown)
    assert "Rock" not in foreign.text
    assert own.status_code == 201, own.text


def test_an_item_naming_another_persons_list_gets_none_of_its_options(
    world: World,
) -> None:
    """B's item schema linking A's list is left unconstrained, as for an unknown one."""
    seed = world.seed()
    bob = world.act_as(BOB)

    def enum_for(list_id: str) -> object:
        response = bob.post(
            "/api/v1/nodes",
            json={"name": "Mine", "extra_schema": _linking_schema(list_id)},
        )
        assert response.status_code == 201, response.text
        assert "Rock" not in response.text
        return response.json()["extra_schema"]["properties"]["genre"].get("enum")

    assert enum_for(seed.preset) == enum_for(str(uuid.uuid7())) is None


def test_user_b_cannot_export_user_as_preset(world: World) -> None:
    """B's export of A's preset id reads like an unknown id; A's works."""
    seed = world.seed()
    bob = world.act_as(BOB)

    url = "/api/v1/bundles/export"
    foreign = bob.post(url, json={"preset_ids": [seed.preset]})
    unknown = bob.post(url, json={"preset_ids": [str(uuid.uuid7())]})
    own = world.act_as(ALICE).post(url, json={"preset_ids": [seed.preset]})

    assert foreign.status_code == 404, foreign.text
    assert _shape(foreign) == _shape(unknown)
    assert "Alpha genres" not in foreign.text
    assert own.status_code == 200, own.text
    assert [i["label"] for i in own.json()["presets"]] == ["Alpha genres"]


@pytest.mark.parametrize("route", ["archive", "archive/plan"])
def test_user_b_cannot_export_user_as_items_with_their_files(
    world: World, route: str
) -> None:
    """A's item id reads like an unknown one to B, before a zip is begun."""
    seed = world.seed()
    bob = world.act_as(BOB)

    url = f"/api/v1/bundles/export/{route}"
    foreign = bob.post(url, json={"item_ids": [seed.item]})
    unknown = bob.post(url, json={"item_ids": [str(uuid.uuid7())]})
    own = world.act_as(ALICE).post(url, json={"item_ids": [seed.item]})

    assert foreign.status_code == 404, foreign.text
    assert _shape(foreign) == _shape(unknown)
    assert own.status_code == 200, own.text
    if route == "archive":
        assert own.headers["Content-Type"] == "application/zip"
        assert own.headers["Cache-Control"] == "no-store"
        assert own.content.startswith(b"PK")
