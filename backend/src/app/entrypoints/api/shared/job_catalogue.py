"""The jobs the instance can run, composed once for every entrypoint.

The worker, the CLI and the API all read the same catalogue and schedule source, so
what an administrator sees is what the worker runs. A module adds its jobs by
contributing a `JobContribution` to `CONTRIBUTIONS`.
"""

from functools import lru_cache
from typing import TYPE_CHECKING

from app.entrypoints.api.shared.data_jobs import data_job_contribution
from app.entrypoints.api.shared.enrichment_jobs import enrichment_job_contribution
from app.entrypoints.api.shared.import_jobs import import_job_contribution
from app.entrypoints.api.shared.settings_reader import (
    get_settings_catalogue,
    get_settings_reader,
)
from app.modules.backup.adapters.scheduling.jobs import backup_job_contribution
from app.modules.identity.adapters.scheduling.jobs import identity_job_contribution
from app.modules.media.adapters.scheduling.jobs import media_job_contribution
from app.modules.scheduling.adapters.cli.catalogue import JobCatalogue
from app.modules.scheduling.adapters.platform.reader_schedule_source import (
    ReaderScheduleSource,
)
from app.modules.scheduling.adapters.scheduling.jobs import scheduling_job_contribution
from app.modules.settings.domain.setting import SettingScope
from app.modules.system.adapters.scheduling.jobs import system_job_contribution
from app.modules.transfer.adapters.scheduling.jobs import transfer_job_contribution

if TYPE_CHECKING:
    from app.shared_kernel.jobs import JobContribution

CONTRIBUTIONS: tuple[JobContribution, ...] = (
    scheduling_job_contribution(),
    backup_job_contribution(),
    identity_job_contribution(),
    media_job_contribution(),
    data_job_contribution(),
    system_job_contribution(),
    transfer_job_contribution(),
    import_job_contribution(),
    enrichment_job_contribution(),
)


def build_catalogue() -> JobCatalogue:
    """Collect every module's jobs with their handlers."""
    return JobCatalogue(
        binding for item in CONTRIBUTIONS for binding in item.bindings()
    )


def tunable_schedule_keys() -> frozenset[str]:
    """Settings an administrator may change, which a schedule key can name."""
    return frozenset(
        descriptor.key
        for descriptor in get_settings_catalogue().descriptors(SettingScope.INSTANCE)
    )


def build_schedule_source() -> ReaderScheduleSource:
    """Resolve tunable schedules through the settings, the rest from env.

    The worker keeps it for its whole life, so it reads the saved schedules afresh
    for each question: a schedule saved through any process applies at the next tick.
    """
    return ReaderScheduleSource(
        get_settings_reader,
        live=tunable_schedule_keys(),
        static={
            key: value
            for item in CONTRIBUTIONS
            for key, value in item.schedules().items()
        },
    )


@lru_cache(maxsize=1)
def get_job_catalogue() -> JobCatalogue:
    """The catalogue for this process, built once."""
    return build_catalogue()


def get_schedule_source() -> ReaderScheduleSource:
    """The schedule source for the API: the saved schedules, read afresh (#1023)."""
    return build_schedule_source()
