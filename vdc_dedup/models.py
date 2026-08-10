"""Data models for hypervisor deduplication."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

SUFFIX_PATTERN = re.compile(r"^(?P<base>.+)-(?P<suffix>\d+)$")


@dataclass
class HypervisorInstance:
    """A hypervisor record from Hybrid Cloud inventory."""

    id: str
    instance_id: str
    display_name: str
    inventory_id: str | None
    subscription_manager_id: str | None
    number_of_guests: int
    last_seen: str | None
    base_name: str = ""
    suffix: int = 0

    @classmethod
    def from_inventory_host(cls, host: dict) -> HypervisorInstance:
        # Import locally to avoid a circular import with inventory_util.
        from vdc_dedup.inventory_util import (
            host_display_name,
            host_subscription_manager_id,
        )

        host_id = host.get("id", "")
        display_name = host_display_name(host)
        base_name, suffix = parse_display_name(display_name)
        return cls(
            id=host_id,
            instance_id=host_id,
            display_name=display_name,
            inventory_id=host_id,
            subscription_manager_id=host_subscription_manager_id(host),
            number_of_guests=0,
            last_seen=host.get("last_check_in"),
            base_name=base_name,
            suffix=suffix,
        )

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> HypervisorInstance:
        """Build from rhsm-subscriptions instance payload (legacy)."""
        display_name = data.get("display_name") or ""
        base_name, suffix = parse_display_name(display_name)
        return cls(
            id=data.get("id", ""),
            instance_id=data.get("instance_id", data.get("id", "")),
            display_name=display_name,
            inventory_id=data.get("inventory_id"),
            subscription_manager_id=data.get("subscription_manager_id"),
            number_of_guests=int(data.get("number_of_guests") or 0),
            last_seen=data.get("last_seen"),
            base_name=base_name,
            suffix=suffix,
        )

    @property
    def host_inventory_id(self) -> str:
        """Inventory UUID used for DELETE / PATCH calls."""
        return self.inventory_id or self.id


@dataclass
class Guest:
    """A guest VM mapped to a hypervisor."""

    inventory_id: str | None
    display_name: str
    subscription_manager_id: str | None
    last_seen: str | None

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Guest:
        return cls(
            inventory_id=data.get("inventory_id") or data.get("insights_id"),
            display_name=data.get("display_name") or "",
            subscription_manager_id=data.get("subscription_manager_id"),
            last_seen=data.get("last_seen"),
        )

    @classmethod
    def from_inventory_host(cls, host: dict[str, Any]) -> Guest:
        return cls(
            inventory_id=host.get("id"),
            display_name=host.get("display_name") or host.get("fqdn") or "",
            subscription_manager_id=host.get("subscription_manager_id"),
            last_seen=host.get("last_check_in"),
        )

    @property
    def identity_key(self) -> str:
        """Stable key for deduplicating guests across hypervisors."""
        if self.inventory_id:
            return f"inv:{self.inventory_id}"
        if self.subscription_manager_id:
            return f"sm:{self.subscription_manager_id}"
        return f"name:{self.display_name}"


@dataclass
class GuestConsolidationResult:
    """Outcome of attempting to reassign a guest to the primary hypervisor."""

    guest: Guest
    source_hypervisor: HypervisorInstance
    status: str  # consolidated, skipped_already_on_primary, patch_failed, dry_run
    detail: str = ""


@dataclass
class DeleteResult:
    """Outcome of deleting a duplicate hypervisor inventory host."""

    hypervisor: HypervisorInstance
    status: str  # deleted, skipped, dry_run, failed
    detail: str = ""


@dataclass
class DuplicateGroup:
    """A set of hypervisor records sharing the same base display name."""

    base_name: str
    members: list[HypervisorInstance] = field(default_factory=list)
    primary: HypervisorInstance | None = None
    duplicates: list[HypervisorInstance] = field(default_factory=list)
    guest_results: list[GuestConsolidationResult] = field(default_factory=list)
    delete_results: list[DeleteResult] = field(default_factory=list)

    @property
    def has_duplicates(self) -> bool:
        return len(self.members) > 1


def parse_display_name(display_name: str) -> tuple[str, int]:
    """
    Parse display_name into base name and numeric suffix.

    esxi01.example.com-2 -> (esxi01.example.com, 2)
    esxi01.example.com   -> (esxi01.example.com, 0)
    """
    match = SUFFIX_PATTERN.match(display_name)
    if match:
        return match.group("base"), int(match.group("suffix"))
    return display_name, 0


def elect_primary(members: list[HypervisorInstance]) -> HypervisorInstance:
    """
    Elect the primary hypervisor for a duplicate group.

    Preference order:
    1. Lowest numeric suffix (``-1`` beats ``-2``; no suffix is ``0``)
    2. Most mapped guests (useful when several hosts share the exact same name)
    3. Newest ``last_seen`` / last check-in
    4. Stable inventory id (deterministic tie-break)
    """
    if not members:
        raise ValueError("elect_primary requires at least one hypervisor")
    return max(
        members,
        key=lambda h: (
            -h.suffix,
            h.number_of_guests,
            h.last_seen or "",
            h.host_inventory_id or h.id or h.display_name,
        ),
    )
