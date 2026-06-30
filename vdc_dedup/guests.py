"""Guest consolidation onto the primary hypervisor."""

from __future__ import annotations

from vdc_dedup.client import HybridCloudClient
from vdc_dedup.inventory_util import (
    DEFAULT_HYPERVISOR_PREFIX,
    guest_mapped_to_hypervisor,
    inventory_guests_for_hypervisor,
)
from vdc_dedup.models import (
    DuplicateGroup,
    Guest,
    GuestConsolidationResult,
    HypervisorInstance,
)


def _guest_mapped_to_primary(
    client: HybridCloudClient,
    guest: Guest,
    primary: HypervisorInstance,
) -> bool:
    if not guest.inventory_id:
        return False
    try:
        host = client.get_inventory_host(guest.inventory_id)
    except Exception:  # noqa: BLE001
        return False
    return guest_mapped_to_hypervisor(host, primary)


def fetch_guests(
    client: HybridCloudClient,
    hypervisor: HypervisorInstance,
    *,
    hypervisor_prefix: str = DEFAULT_HYPERVISOR_PREFIX,
) -> list[Guest]:
    """Guests for a hypervisor from inventory satellite facts."""
    return inventory_guests_for_hypervisor(
        client.list_inventory_hosts(),
        hypervisor,
        hypervisor_prefix=hypervisor_prefix,
    )


def consolidate_group_guests(
    client: HybridCloudClient,
    group: DuplicateGroup,
    *,
    dry_run: bool = True,
    hypervisor_prefix: str = DEFAULT_HYPERVISOR_PREFIX,
) -> list[GuestConsolidationResult]:
    """Move guests from duplicate hypervisors onto the primary (best-effort)."""
    if not group.primary:
        return []

    primary = group.primary
    results: list[GuestConsolidationResult] = []
    all_hosts = client.list_inventory_hosts()

    if not primary.subscription_manager_id:
        for dup in group.duplicates:
            for guest in inventory_guests_for_hypervisor(
                all_hosts, dup, hypervisor_prefix=hypervisor_prefix
            ):
                results.append(
                    GuestConsolidationResult(
                        guest=guest,
                        source_hypervisor=dup,
                        status="patch_failed",
                        detail="Primary hypervisor has no subscription_manager_id",
                    )
                )
        group.guest_results = results
        return results

    for dup in group.duplicates:
        for guest in inventory_guests_for_hypervisor(
            all_hosts, dup, hypervisor_prefix=hypervisor_prefix
        ):
            if _guest_mapped_to_primary(client, guest, primary):
                results.append(
                    GuestConsolidationResult(
                        guest=guest,
                        source_hypervisor=dup,
                        status="skipped_already_on_primary",
                        detail=(
                            "Guest satellite facts already point at primary hypervisor"
                        ),
                    )
                )
                continue

            if not guest.inventory_id:
                results.append(
                    GuestConsolidationResult(
                        guest=guest,
                        source_hypervisor=dup,
                        status="patch_failed",
                        detail="Guest has no inventory_id for facts PATCH",
                    )
                )
                continue

            if dry_run:
                results.append(
                    GuestConsolidationResult(
                        guest=guest,
                        source_hypervisor=dup,
                        status="dry_run",
                        detail=(
                            f"Would PATCH satellite facts virtual_host_name="
                            f"{primary.display_name}, virtual_host_uuid="
                            f"{primary.subscription_manager_id}"
                        ),
                    )
                )
                continue

            resp = client.patch_guest_satellite_facts(
                guest.inventory_id,
                virtual_host_uuid=primary.subscription_manager_id,
                virtual_host_name=primary.display_name,
            )
            if resp.status_code in (200, 204):
                results.append(
                    GuestConsolidationResult(
                        guest=guest,
                        source_hypervisor=dup,
                        status="consolidated",
                        detail=f"Patched satellite facts (HTTP {resp.status_code})",
                    )
                )
            else:
                results.append(
                    GuestConsolidationResult(
                        guest=guest,
                        source_hypervisor=dup,
                        status="patch_failed",
                        detail=f"PATCH failed HTTP {resp.status_code}: {resp.text[:300]}",
                    )
                )

    group.guest_results = results
    return results


def consolidation_has_failures(results: list[GuestConsolidationResult]) -> bool:
    return any(r.status == "patch_failed" for r in results)
