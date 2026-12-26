from functools import cache
from pathlib import Path
from string import Template
from typing import TYPE_CHECKING, Any

from fastapi.openapi.utils import get_openapi

from app.entrypoints.api.openapi_examples import add_success_examples
from app.entrypoints.api.openapi_links import add_conventional_links
from app.entrypoints.api.openapi_responses import add_error_responses
from app.platform.config import get_identity_settings

if TYPE_CHECKING:
    from fastapi import FastAPI

# Every tag a route uses must be declared here, with "System" and "v1" last, so
# Swagger lists them after the resource groups. A test pins both.
OPENAPI_TAGS: list[dict[str, str]] = [
    {
        "name": "Nodes",
        "description": "Items: create, find, change, delete and restore them.",
    },
    {
        "name": "Edges",
        "description": "Connections between items.",
    },
    {
        "name": "Node Types",
        "description": "Item types and the fields they define.",
    },
    {
        "name": "Edge Types",
        "description": "Connection types and the fields they define.",
    },
    {
        "name": "Media",
        "description": "Pictures and files, and what they are attached to.",
    },
    {
        "name": "Presets",
        "description": "Saved fields that can be reused.",
    },
    {
        "name": "Examples",
        "description": "Install and remove the example packs.",
    },
    {
        "name": "Catalogue",
        "description": "Endpoints for adding ready-made saved fields and types.",
    },
    {
        "name": "Enrichment",
        "description": "Endpoints for the outside sources that can fill in an item.",
    },
    {
        "name": "Bundles",
        "description": "Endpoints for importing and exporting files of saved fields.",
    },
    {
        "name": "Imports",
        "description": "Endpoints for importing spreadsheets as items.",
    },
    {
        "name": "Collections",
        "description": "Collections of items, by hand or by a saved search.",
    },
    {
        "name": "Views",
        "description": (
            "Maps, connections maps and timelines set up in Explore and kept by name."
        ),
    },
    {
        "name": "Backups",
        "description": "Endpoints for whole-instance backups and restores.",
    },
    {
        "name": "Personal backups",
        "description": "Endpoints for exporting and importing your own data.",
    },
    {
        "name": "Authentication",
        "description": "Sign in and out, and set up the first account.",
    },
    {
        "name": "Account",
        "description": "Your own account: its name, password and picture.",
    },
    {
        "name": "Users",
        "description": "Administer user accounts.",
    },
    {
        "name": "Sessions",
        "description": "Signed-in sessions and devices, your own and everyone's.",
    },
    {
        "name": "API tokens",
        "description": "Create, list, rotate and revoke personal access tokens.",
    },
    {
        "name": "Scheduling",
        "description": "See, run and preview the background jobs.",
    },
    {
        "name": "Search",
        "description": "Find items, collections, item types, settings and tasks.",
    },
    {
        "name": "Settings",
        "description": "Read and change instance settings, and fetch their schema.",
    },
    {
        "name": "Personal settings",
        "description": "Read and change your own preferences, and fetch their schema.",
    },
    {
        "name": "Personal memory",
        "description": "What the app remembers for you, such as recent searches.",
    },
    {
        "name": "Areas",
        "description": "The areas a person keeps, to search inside.",
    },
    {
        "name": "Places",
        "description": "Looking places up by name or position.",
    },
    {
        "name": "System",
        "description": "System-level endpoints for health checks and diagnostics.",
    },
    {
        "name": "v1",
        "description": "Version 1 of the API.",
    },
]


_DESCRIPTION_PATH = Path(__file__).parent / "docs" / "templates" / "api-description.md"


@cache
def api_description() -> str:
    """Return the long API description with the configured cookie names filled in."""
    settings = get_identity_settings()
    return Template(_DESCRIPTION_PATH.read_text(encoding="utf-8")).substitute(
        session_cookie_name=settings.cookie_name,
    )


def _rewrite_refs(node: object, renamed_refs: dict[str, str]) -> None:
    """Recursively rewrite `$ref` pointers throughout an OpenAPI schema tree."""
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref in renamed_refs:
            node["$ref"] = renamed_refs[ref]
        for value in node.values():
            _rewrite_refs(value, renamed_refs)
    elif isinstance(node, list):
        for item in node:
            _rewrite_refs(item, renamed_refs)


def _normalise_openapi_schemas(openapi_schema: dict[str, Any]) -> None:
    """Rename FastAPI's auto-generated `Body_<operation_id>` schemas.

    FastAPI synthesises a request-body model named ``Body_<operation_id>`` for
    any endpoint that combines a file upload with other form fields - there is
    no supported way to name that wrapper model per-endpoint (see
    `backend/README.md` for the underlying constraint). Rename it here instead,
    e.g. ``Body_upload_and_attach_media`` -> ``UploadAndAttachMediaBody``.
    """
    components = openapi_schema.get("components", {}).get("schemas", {})
    renames = {
        name: "".join(word.capitalize() for word in name.split("_")[1:]) + "Body"
        for name in list(components)
        if name.startswith("Body_")
    }
    if not renames:
        return
    for old_name, new_name in renames.items():
        schema = components.pop(old_name)
        schema["title"] = new_name
        operation_id = old_name.removeprefix("Body_")
        schema.setdefault("description", f"The multipart form for `{operation_id}`.")
        components[new_name] = schema
    renamed_refs = {
        f"#/components/schemas/{old_name}": f"#/components/schemas/{new_name}"
        for old_name, new_name in renames.items()
    }
    _rewrite_refs(openapi_schema, renamed_refs)

    openapi_schema["components"]["schemas"] = dict(sorted(components.items()))


def _declare_merge_patch(openapi_schema: dict[str, Any]) -> None:
    """Declare PATCH bodies as RFC 7396 merge patches.

    A PATCH body is a partial resource: an omitted field is unchanged and an explicit
    null clears an optional one. FastAPI parses any ``+json`` media type as JSON, so
    only the contract needs to say so.
    """
    for operations in openapi_schema.get("paths", {}).values():
        content = operations.get("patch", {}).get("requestBody", {}).get("content", {})
        if "application/json" in content:
            content["application/merge-patch+json"] = content.pop("application/json")


def configure_openapi(app: FastAPI) -> None:
    """Attach customised OpenAPI schema generation and tag metadata."""
    app.openapi_tags = OPENAPI_TAGS

    def custom_openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        openapi_schema = get_openapi(
            title=app.title,
            version=app.version,
            openapi_version=app.openapi_version,
            description=api_description(),
            routes=app.routes,
            tags=app.openapi_tags,
            servers=app.servers,
            terms_of_service=app.terms_of_service,
            contact=app.contact,
            license_info=app.license_info,
            summary=app.summary or app.description or None,
        )
        openapi_schema["info"]["x-logo"] = {
            "url": "/api/docs/logo.svg",
            "altText": f"{app.title} logo",
        }
        _normalise_openapi_schemas(openapi_schema)
        _declare_merge_patch(openapi_schema)
        add_conventional_links(openapi_schema)
        add_error_responses(openapi_schema)
        add_success_examples(openapi_schema)
        app.openapi_schema = openapi_schema
        return openapi_schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
