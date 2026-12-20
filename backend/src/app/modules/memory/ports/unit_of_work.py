"""The memory repository bundle and its transaction boundary."""

from dataclasses import dataclass

from app.modules.memory.ports.memory_repository import MemoryRepository
from app.shared_kernel.unit_of_work import UnitOfWork


@dataclass(kw_only=True)
class MemoryRepos:
    """Repositories participating in one memory transaction."""

    entries: MemoryRepository


MemoryUnitOfWork = UnitOfWork[MemoryRepos]
