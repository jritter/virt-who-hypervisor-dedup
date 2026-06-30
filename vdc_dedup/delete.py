"""Delete duplicate hypervisor inventory hosts."""

from __future__ import annotations

from vdc_dedup.client import HybridCloudClient
from vdc_dedup.models import DeleteResult, DuplicateGroup
from vdc_dedup.guests import consolidation_has_failures


def delete_duplicate_hypervisors(
    client: HybridCloudClient,
    group: DuplicateGroup,
    *,
    dry_run: bool = True,
    force: bool = False,
) -> list[DeleteResult]:
    """Remove duplicate hypervisor records from Hybrid Cloud inventory."""
    results: list[DeleteResult] = []
    guest_failed = consolidation_has_failures(group.guest_results)

    for dup in group.duplicates:
        inventory_id = dup.host_inventory_id
        if not inventory_id:
            results.append(
                DeleteResult(
                    hypervisor=dup,
                    status="failed",
                    detail="No inventory_id available for DELETE",
                )
            )
            continue

        if guest_failed and not force:
            results.append(
                DeleteResult(
                    hypervisor=dup,
                    status="skipped",
                    detail="Guest consolidation failed; use --force to delete anyway",
                )
            )
            continue

        if not client.inventory_host_exists(inventory_id):
            results.append(
                DeleteResult(
                    hypervisor=dup,
                    status="already_deleted",
                    detail=(
                        "Host not in inventory (already removed); "
                        "Subscription Watch may still list this hypervisor until conduit sync"
                    ),
                )
            )
            continue

        if dry_run:
            results.append(
                DeleteResult(
                    hypervisor=dup,
                    status="dry_run",
                    detail=f"Would DELETE inventory/v1/hosts/{inventory_id}",
                )
            )
            continue

        resp = client.delete_inventory_host(inventory_id)
        if resp.status_code in (200, 204):
            results.append(
                DeleteResult(
                    hypervisor=dup,
                    status="deleted",
                    detail=f"DELETE succeeded HTTP {resp.status_code}",
                )
            )
        elif resp.status_code == 404:
            results.append(
                DeleteResult(
                    hypervisor=dup,
                    status="already_deleted",
                    detail="DELETE returned 404 (host already removed from inventory)",
                )
            )
        else:
            results.append(
                DeleteResult(
                    hypervisor=dup,
                    status="failed",
                    detail=f"DELETE failed HTTP {resp.status_code}: {resp.text[:300]}",
                )
            )

    group.delete_results = results
    return results


def delete_has_failures(results: list[DeleteResult]) -> bool:
    return any(r.status == "failed" for r in results)
