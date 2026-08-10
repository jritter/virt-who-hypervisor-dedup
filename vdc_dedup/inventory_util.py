"""Shared helpers for Hybrid Cloud inventory host data."""

from __future__ import annotations

from vdc_dedup.models import Guest, HypervisorInstance

DEFAULT_HYPERVISOR_PREFIX = "virt-who-"


def host_display_name(host: dict) -> str:
    return host.get("display_name") or host.get("fqdn") or ""


def host_subscription_manager_id(host: dict) -> str | None:
    """Return subscription_manager_id from top-level or canonical_facts."""
    smid = host.get("subscription_manager_id")
    if smid:
        return smid
    canonical = host.get("canonical_facts") or {}
    return canonical.get("subscription_manager_id") or None


def satellite_facts(host: dict) -> dict:
    for fact_set in host.get("facts") or []:
        if fact_set.get("namespace") == "satellite":
            return fact_set.get("facts") or {}
    return {}


def is_hypervisor_inventory_host(host: dict, name_prefix: str) -> bool:
    return host_display_name(host).startswith(name_prefix)


def is_guest_inventory_host(
    host: dict,
    name_prefix: str = DEFAULT_HYPERVISOR_PREFIX,
) -> bool:
    """True if host looks like a VM guest (satellite virtual_host facts)."""
    if is_hypervisor_inventory_host(host, name_prefix):
        return False
    satellite = satellite_facts(host)
    return bool(satellite.get("virtual_host_uuid") or satellite.get("virtual_host_name"))


def guest_mapped_to_hypervisor(
    host: dict,
    hypervisor: HypervisorInstance,
) -> bool:
    """
    Return whether a guest inventory host is mapped to the hypervisor.

    Prefer ``virtual_host_uuid`` when the guest has one so same-named
    hypervisors do not all claim each other's guests via display name.
    Fall back to ``virtual_host_name`` only when the guest has no UUID.
    """
    satellite = satellite_facts(host)
    guest_uuid = satellite.get("virtual_host_uuid")
    if guest_uuid:
        return bool(
            hypervisor.subscription_manager_id
            and guest_uuid == hypervisor.subscription_manager_id
        )
    return bool(
        hypervisor.display_name
        and satellite.get("virtual_host_name") == hypervisor.display_name
    )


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
