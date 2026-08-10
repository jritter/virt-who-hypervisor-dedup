"""CLI for VDC hypervisor deduplication."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

import yaml

from vdc_dedup.auth import TokenProvider
from vdc_dedup.client import HybridCloudClient
from vdc_dedup.delete import delete_duplicate_hypervisors, delete_has_failures
from vdc_dedup.detect import find_duplicate_groups
from vdc_dedup.guests import consolidate_group_guests, consolidation_has_failures


from vdc_dedup.inventory_util import (
    DEFAULT_HYPERVISOR_PREFIX,
    is_guest_inventory_host,
    is_hypervisor_inventory_host,
)

LIMITATION_NOTE = (
    "Subscription Watch may take up to one conduit sync cycle to reflect changes. "
    "Disable duplicate virt-who reporting on non-primary Satellites/orgs to prevent "
    "re-duplication."
)


def load_config(path: str | None) -> dict[str, Any]:
    if not path:
        return {}
    config_path = Path(path)
    if not config_path.exists():
        raise SystemExit(f"Config file not found: {path}")
    with config_path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def build_client(config: dict[str, Any]) -> HybridCloudClient:
    token_provider = TokenProvider.from_env(
        sso_url=config.get(
            "sso_url",
            "https://sso.redhat.com/auth/realms/redhat-external/protocol/openid-connect/token",
        ),
        scope=config.get("sso_scope", "api.console"),
    )
    return HybridCloudClient(
        token_provider=token_provider,
        api_base=config.get("api_base", "https://console.redhat.com/api"),
    )


def _hypervisor_dict(hv) -> dict[str, Any]:
    return {
        "source": "inventory",
        "display_name": hv.display_name,
        "suffix": hv.suffix,
        "instance_id": hv.instance_id,
        "inventory_id": hv.inventory_id,
        "subscription_manager_id": hv.subscription_manager_id,
        "number_of_guests": hv.number_of_guests,
        "last_seen": hv.last_seen,
    }


def group_to_dict(group) -> dict[str, Any]:
    return {
        "base_name": group.base_name,
        "primary": _hypervisor_dict(group.primary) if group.primary else None,
        "duplicates": [_hypervisor_dict(d) for d in group.duplicates],
        "guest_results": [
            {
                "guest_display_name": r.guest.display_name,
                "guest_inventory_id": r.guest.inventory_id,
                "source_hypervisor": r.source_hypervisor.display_name,
                "status": r.status,
                "detail": r.detail,
            }
            for r in group.guest_results
        ],
        "delete_results": [
            {
                "hypervisor": r.hypervisor.display_name,
                "number_of_guests": r.hypervisor.number_of_guests,
                "status": r.status,
                "detail": r.detail,
            }
            for r in group.delete_results
        ],
    }


def print_detect_summary(groups) -> None:
    if not groups:
        print("No duplicate hypervisor groups found.")
        return

    print(f"Found {len(groups)} duplicate hypervisor group(s):\n")
    for group in groups:
        primary = group.primary
        print(f"  Base: {group.base_name}")
        print(
            f"    Primary (suffix {primary.suffix}, "
            f"guests {primary.number_of_guests}): {primary.display_name}"
        )
        for dup in group.duplicates:
            print(
                f"    Duplicate (suffix {dup.suffix}, "
                f"guests {dup.number_of_guests}): {dup.display_name}"
            )
        print()


def print_dedup_summary(groups, *, dry_run: bool) -> None:
    mode = "DRY-RUN" if dry_run else "EXECUTED"
    print(f"\n=== Dedup plan ({mode}) ===\n")
    for group in groups:
        primary = group.primary
        print(f"Group: {group.base_name}")
        print(
            f"  Primary (guests {primary.number_of_guests}): {primary.display_name}"
        )
        for dup in group.duplicates:
            print(
                f"  Duplicate (guests {dup.number_of_guests}): {dup.display_name}"
            )
        guest_actions = [r for r in group.guest_results if r.status != "skipped_already_on_primary"]
        if guest_actions:
            print(f"  Guest actions: {len(guest_actions)}")
            for r in guest_actions:
                print(f"    - {r.guest.display_name}: {r.status} ({r.detail})")
        else:
            print("  Guest actions: none required")

        for r in group.delete_results:
            print(
                f"  Delete {r.hypervisor.display_name} "
                f"(guests {r.hypervisor.number_of_guests}): "
                f"{r.status} ({r.detail})"
            )
        print()

    print(f"Note: {LIMITATION_NOTE}\n")


def confirm_execute() -> bool:
    answer = input("Type 'yes' to execute destructive changes: ").strip().lower()
    return answer == "yes"


def cmd_status(args: argparse.Namespace) -> int:
    """Check API connectivity and summarize inventory host counts."""
    config = load_config(args.config)
    name_prefix = args.hypervisor_prefix or config.get(
        "hypervisor_prefix", DEFAULT_HYPERVISOR_PREFIX
    )
    api_base = config.get("api_base", "https://console.redhat.com/api")

    try:
        client = build_client(config)
    except SystemExit as exc:
        print(f"SSO: FAILED — {exc}")
        return 1

    try:
        client.token_provider.get_token()
        print("SSO: OK")
    except SystemExit as exc:
        print(f"SSO: FAILED — {exc}")
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"SSO: FAILED — {exc}")
        return 1

    try:
        hosts = client.list_inventory_hosts()
        print(f"Inventory API: OK ({api_base})")
    except SystemExit as exc:
        print(f"Inventory API: FAILED — {exc}")
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"Inventory API: FAILED — {exc}")
        return 1

    virt_who = sum(1 for h in hosts if is_hypervisor_inventory_host(h, name_prefix))
    guests = sum(1 for h in hosts if is_guest_inventory_host(h, name_prefix))
    total = len(hosts)
    other = total - virt_who - guests

    print()
    print("Inventory summary:")
    print(f"  Total hosts:          {total}")
    print(f"  virt-who instances:   {virt_who}  (prefix {name_prefix!r})")
    print(f"  VM guests:            {guests}")
    print(f"  Other hosts:          {other}")

    report = {
        "command": "status",
        "sso": "ok",
        "inventory_api": "ok",
        "api_base": api_base,
        "hypervisor_prefix": name_prefix,
        "total_hosts": total,
        "virt_who_instances": virt_who,
        "vm_guests": guests,
        "other_hosts": other,
        "audit_log": [asdict(e) for e in client.audit_log],
    }
    _write_report(args.output, report)
    return 0


def cmd_detect(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    client = build_client(config)
    name_prefix = args.hypervisor_prefix or config.get(
        "hypervisor_prefix", DEFAULT_HYPERVISOR_PREFIX
    )

    groups = find_duplicate_groups(client, name_prefix)
    print_detect_summary(groups)

    report = {
        "command": "detect",
        "hypervisor_prefix": name_prefix,
        "duplicate_groups": len(groups),
        "groups": [
            {
                "base_name": g.base_name,
                "primary": _hypervisor_dict(g.primary),
                "duplicates": [_hypervisor_dict(d) for d in g.duplicates],
            }
            for g in groups
        ],
        "audit_log": [asdict(e) for e in client.audit_log],
    }
    _write_report(args.output, report)
    return 0


def cmd_dedup(args: argparse.Namespace) -> int:
    config = load_config(args.config)
    client = build_client(config)
    name_prefix = args.hypervisor_prefix or config.get(
        "hypervisor_prefix", DEFAULT_HYPERVISOR_PREFIX
    )

    dry_run = not args.execute
    if args.execute and not args.yes:
        if not confirm_execute():
            print("Aborted.")
            return 1

    groups = find_duplicate_groups(client, name_prefix)
    if not groups:
        print("No duplicate hypervisor groups found. Nothing to do.")
        return 0

    for group in groups:
        consolidate_group_guests(
            client, group, dry_run=dry_run, hypervisor_prefix=name_prefix
        )
        delete_duplicate_hypervisors(
            client, group, dry_run=dry_run, force=args.force
        )

    print_dedup_summary(groups, dry_run=dry_run)

    report = {
        "command": "dedup",
        "dry_run": dry_run,
        "hypervisor_prefix": name_prefix,
        "duplicate_groups": len(groups),
        "groups": [group_to_dict(g) for g in groups],
        "limitation_note": LIMITATION_NOTE,
        "audit_log": [asdict(e) for e in client.audit_log],
    }
    _write_report(args.output, report)

    if any(
        consolidation_has_failures(g.guest_results) or delete_has_failures(g.delete_results)
        for g in groups
    ):
        return 1
    return 0


def _write_report(path: str | None, report: dict[str, Any]) -> None:
    if not path:
        return
    out = Path(path)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Report written to {out}")


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--config",
        help="Path to config.yaml (optional)",
    )
    common.add_argument(
        "--hypervisor-prefix",
        help=f'Inventory display_name prefix for hypervisors (default: "{DEFAULT_HYPERVISOR_PREFIX}")',
    )
    common.add_argument(
        "--output",
        help="Write JSON audit report to this file",
    )

    parser = argparse.ArgumentParser(
        description="Deduplicate VDC hypervisor records in Red Hat Hybrid Cloud Console.",
    )
    parser.add_argument(
        "--config",
        help="Path to config.yaml (optional)",
    )
    parser.add_argument(
        "--hypervisor-prefix",
        help=f'Inventory display_name prefix for hypervisors (default: "{DEFAULT_HYPERVISOR_PREFIX}")',
    )
    parser.add_argument(
        "--output",
        help="Write JSON audit report to this file",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser(
        "status",
        parents=[common],
        help="Check API connectivity and summarize inventory counts",
    )

    sub.add_parser(
        "detect",
        parents=[common],
        help="List duplicate hypervisor groups (read-only)",
    )

    dedup_parser = sub.add_parser(
        "dedup",
        parents=[common],
        help="Consolidate guests and delete duplicates (dry-run unless --execute)",
    )
    dedup_parser.add_argument(
        "--execute",
        action="store_true",
        help="Apply guest PATCH and DELETE operations (default is dry-run)",
    )
    dedup_parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip interactive confirmation when using --execute",
    )
    dedup_parser.add_argument(
        "--force",
        action="store_true",
        help="Delete duplicates even if guest consolidation failed",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "status":
        return cmd_status(args)
    if args.command == "detect":
        return cmd_detect(args)
    if args.command == "dedup":
        return cmd_dedup(args)

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
