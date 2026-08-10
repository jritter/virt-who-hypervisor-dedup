"""Duplicate hypervisor detection and primary election."""

from __future__ import annotations

from collections import defaultdict

from vdc_dedup.client import HybridCloudClient
from vdc_dedup.inventory_util import (
    DEFAULT_HYPERVISOR_PREFIX,
    inventory_guests_for_hypervisor,
    is_hypervisor_inventory_host,
)
from vdc_dedup.models import DuplicateGroup, HypervisorInstance, elect_primary


def fetch_hypervisors(
    client: HybridCloudClient,
    name_prefix: str = DEFAULT_HYPERVISOR_PREFIX,
) -> list[HypervisorInstance]:
    """List hypervisor hosts from inventory by display_name prefix."""
    all_hosts = client.list_inventory_hosts()
    hypervisors: list[HypervisorInstance] = []

    for host in all_hosts:
        if not is_hypervisor_inventory_host(host, name_prefix):
            continue
        hv = HypervisorInstance.from_inventory_host(host)
        hv.number_of_guests = len(
            inventory_guests_for_hypervisor(all_hosts, hv, hypervisor_prefix=name_prefix)
        )
        hypervisors.append(hv)

    return hypervisors


def group_duplicates(hypervisors: list[HypervisorInstance]) -> list[DuplicateGroup]:
    """Group hypervisors by base display name and elect a primary per group."""
    by_base: dict[str, list[HypervisorInstance]] = defaultdict(list)
    for hv in hypervisors:
        by_base[hv.base_name].append(hv)

    groups: list[DuplicateGroup] = []
    for base_name, members in sorted(by_base.items()):
        primary = elect_primary(members)
        # Primary first, then remaining members in election preference order.
        duplicates = [m for m in members if m is not primary]
        duplicates.sort(
            key=lambda h: (
                h.suffix,
                -h.number_of_guests,
                h.last_seen or "",
                h.host_inventory_id or h.id or h.display_name,
            )
        )
        members_sorted = [primary, *duplicates]
        groups.append(
            DuplicateGroup(
                base_name=base_name,
                members=members_sorted,
                primary=primary,
                duplicates=duplicates,
            )
        )
    return groups


def find_duplicate_groups(
    client: HybridCloudClient,
    name_prefix: str = DEFAULT_HYPERVISOR_PREFIX,
) -> list[DuplicateGroup]:
    hypervisors = fetch_hypervisors(client, name_prefix)
    groups = group_duplicates(hypervisors)
    return [g for g in groups if g.has_duplicates]
