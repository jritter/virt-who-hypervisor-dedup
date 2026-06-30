"""Shared helpers for Hybrid Cloud inventory host data."""

from __future__ import annotations

from vdc_dedup.models import Guest, HypervisorInstance

DEFAULT_HYPERVISOR_PREFIX = "virt-who-"


def host_display_name(host: dict) -> str:
    return host.get("display_name") or host.get("fqdn") or ""


def satellite_facts(host: dict) -> dict:
    for fact_set in host.get("facts") or []:
        if fact_set.get("namespace") == "satellite":
            return fact_set.get("facts") or {}
    return {}


def is_hypervisor_inventory_host(host: dict, name_prefix: str) -> bool:
    return host_display_name(host).startswith(name_prefix)


def guest_mapped_to_hypervisor(
    host: dict,
    hypervisor: HypervisorInstance,
) -> bool:
    satellite = satellite_facts(host)
    if (
        hypervisor.subscription_manager_id
        and satellite.get("virtual_host_uuid") == hypervisor.subscription_manager_id
    ):
        return True
    if hypervisor.display_name and satellite.get("virtual_host_name") == hypervisor.display_name:
        return True
    return False


def inventory_guests_for_hypervisor(
    hosts: list[dict],
    hypervisor: HypervisorInstance,
    *,
    hypervisor_prefix: str = DEFAULT_HYPERVISOR_PREFIX,
) -> list[Guest]:
    """Find guest VMs mapped to a hypervisor via satellite facts."""
    guests: list[Guest] = []
    for host in hosts:
        if is_hypervisor_inventory_host(host, hypervisor_prefix):
            continue
        if guest_mapped_to_hypervisor(host, hypervisor):
            guests.append(Guest.from_inventory_host(host))
    return guests
