from app.modules.transfer.adapters.api.bundle.schemas import ExportArchivePlanResponse
from app.modules.transfer.application.bundle_export import ArchivePlan, ExportContents


def test_an_export_plan_says_what_the_file_holds() -> None:
    """The plan's answer carries every count the export made."""
    contents = ExportContents(
        items=3,
        connections=2,
        item_types=1,
        connection_types=1,
        saved_fields=4,
        collections=1,
    )
    plan = ArchivePlan(contents=contents, files=5, files_size=900, rounds_places=True)

    response = ExportArchivePlanResponse.from_domain(plan)

    assert response.contents.model_dump() == {
        "items": 3,
        "connections": 2,
        "item_types": 1,
        "connection_types": 1,
        "saved_fields": 4,
        "collections": 1,
    }
    assert (response.files, response.files_size, response.rounds_places) == (
        5,
        900,
        True,
    )
    assert response.problem is None
