from app.platform.config._base import MenageristBaseSettings
from app.platform.config.api import ApiSettings, get_api_settings
from app.platform.config.avatars import AvatarSettings, get_avatar_settings
from app.platform.config.backup import BackupSettings, get_backup_settings
from app.platform.config.branding import BrandingSettings, get_branding_settings
from app.platform.config.database import DatabaseSettings, get_database_settings
from app.platform.config.date_time import DateTimeSettings, get_date_time_settings
from app.platform.config.enrichment_digikey import DigiKeySettings, get_digikey_settings
from app.platform.config.enrichment_discogs import DiscogsSettings, get_discogs_settings
from app.platform.config.enrichment_igdb import IgdbSettings, get_igdb_settings
from app.platform.config.enrichment_musicbrainz import (
    MusicBrainzSettings,
    get_musicbrainz_settings,
)
from app.platform.config.enrichment_open_library import (
    OpenLibrarySettings,
    get_open_library_settings,
)
from app.platform.config.enrichment_schedule import (
    EnrichmentScheduleSettings,
    get_enrichment_schedule_settings,
)
from app.platform.config.enrichment_tmdb import TmdbSettings, get_tmdb_settings
from app.platform.config.enrichment_tvmaze import TvmazeSettings, get_tvmaze_settings
from app.platform.config.enrichment_viaf import ViafSettings, get_viaf_settings
from app.platform.config.enrichment_wikidata import (
    WikidataSettings,
    get_wikidata_settings,
)
from app.platform.config.home import HomeSettings, get_home_settings
from app.platform.config.identity import IdentitySettings, get_identity_settings
from app.platform.config.identity_cli import (
    IdentityCliSettings,
    get_identity_cli_settings,
)
from app.platform.config.logging import LoggingSettings, LogLevel, get_logging_settings
from app.platform.config.maps import MapSettings, get_map_settings
from app.platform.config.media import MediaSettings, get_media_settings
from app.platform.config.outbound_http import (
    OutboundHttpSettings,
    get_outbound_http_settings,
)
from app.platform.config.rate_limit import RateLimitSettings, get_rate_limit_settings
from app.platform.config.release import ReleaseSettings, get_release_settings
from app.platform.config.retention import RetentionSettings, get_retention_settings
from app.platform.config.scheduler import SchedulerSettings, get_scheduler_settings
from app.platform.config.search import SearchSettings, get_search_settings
from app.platform.config.server import ServerSettings, get_server_settings
from app.platform.config.shared_data import SharedDataSettings, get_shared_data_settings
from app.platform.config.terminal import TerminalSettings, get_terminal_settings
from app.platform.config.transfer import TransferSettings, get_transfer_settings

# Settings that describe a running instance. The CLI-only identity settings, the
# shared-data location and the terminal are read fresh where they are needed, so they
# are not part of it.
INSTANCE_SETTINGS = (
    get_api_settings,
    get_avatar_settings,
    get_backup_settings,
    get_branding_settings,
    get_database_settings,
    get_date_time_settings,
    get_home_settings,
    get_identity_settings,
    get_logging_settings,
    get_map_settings,
    get_media_settings,
    get_musicbrainz_settings,
    get_open_library_settings,
    get_outbound_http_settings,
    get_rate_limit_settings,
    get_release_settings,
    get_retention_settings,
    get_scheduler_settings,
    get_search_settings,
    get_server_settings,
    get_discogs_settings,
    get_digikey_settings,
    get_igdb_settings,
    get_tmdb_settings,
    get_tvmaze_settings,
    get_transfer_settings,
    get_enrichment_schedule_settings,
    get_viaf_settings,
    get_wikidata_settings,
)

# Every deployment settings class, including the CLI-only ones. The generated
# reference lists all of them; the settings page keeps only their tunable fields.
ALL_SETTINGS: tuple[type[MenageristBaseSettings], ...] = (
    ApiSettings,
    AvatarSettings,
    BackupSettings,
    BrandingSettings,
    DatabaseSettings,
    DateTimeSettings,
    HomeSettings,
    IdentitySettings,
    IdentityCliSettings,
    LoggingSettings,
    MapSettings,
    MediaSettings,
    MusicBrainzSettings,
    OpenLibrarySettings,
    OutboundHttpSettings,
    RateLimitSettings,
    ReleaseSettings,
    RetentionSettings,
    SchedulerSettings,
    SearchSettings,
    ServerSettings,
    SharedDataSettings,
    TerminalSettings,
    DiscogsSettings,
    IgdbSettings,
    DigiKeySettings,
    TmdbSettings,
    TvmazeSettings,
    TransferSettings,
    EnrichmentScheduleSettings,
    ViafSettings,
    WikidataSettings,
)

__all__ = [
    "ALL_SETTINGS",
    "INSTANCE_SETTINGS",
    "ApiSettings",
    "AvatarSettings",
    "BackupSettings",
    "BrandingSettings",
    "DatabaseSettings",
    "DateTimeSettings",
    "DigiKeySettings",
    "DiscogsSettings",
    "EnrichmentScheduleSettings",
    "HomeSettings",
    "IdentityCliSettings",
    "IdentitySettings",
    "IgdbSettings",
    "LogLevel",
    "LoggingSettings",
    "MapSettings",
    "MediaSettings",
    "MenageristBaseSettings",
    "MusicBrainzSettings",
    "OpenLibrarySettings",
    "OutboundHttpSettings",
    "RateLimitSettings",
    "ReleaseSettings",
    "RetentionSettings",
    "SchedulerSettings",
    "SearchSettings",
    "ServerSettings",
    "SharedDataSettings",
    "TerminalSettings",
    "TmdbSettings",
    "TransferSettings",
    "TvmazeSettings",
    "ViafSettings",
    "WikidataSettings",
    "get_api_settings",
    "get_avatar_settings",
    "get_backup_settings",
    "get_branding_settings",
    "get_database_settings",
    "get_date_time_settings",
    "get_digikey_settings",
    "get_discogs_settings",
    "get_enrichment_schedule_settings",
    "get_home_settings",
    "get_identity_cli_settings",
    "get_identity_settings",
    "get_igdb_settings",
    "get_logging_settings",
    "get_map_settings",
    "get_media_settings",
    "get_musicbrainz_settings",
    "get_open_library_settings",
    "get_outbound_http_settings",
    "get_rate_limit_settings",
    "get_release_settings",
    "get_retention_settings",
    "get_scheduler_settings",
    "get_search_settings",
    "get_server_settings",
    "get_shared_data_settings",
    "get_terminal_settings",
    "get_tmdb_settings",
    "get_transfer_settings",
    "get_tvmaze_settings",
    "get_viaf_settings",
    "get_wikidata_settings",
]
