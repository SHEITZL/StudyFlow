"""Archivsichtbarkeit (URS-040): ein Jahr ab Archivierung für alle, danach nur Admin/Superuser."""

from datetime import datetime


def visible_until(archived_at: datetime) -> datetime:
    try:
        return archived_at.replace(year=archived_at.year + 1)
    except ValueError:  # 29.02.
        return archived_at.replace(year=archived_at.year + 1, day=28)


def is_visible(archived_at: datetime | None, privileged: bool, now: datetime) -> bool:
    """Nicht archivierte Studien (archived_at None) sind immer sichtbar; die Archivierung selbst ist keine Löschfrist."""
    return privileged or archived_at is None or now < visible_until(archived_at)
