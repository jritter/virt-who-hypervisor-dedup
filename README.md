# VDC Hypervisor Deduplication

A Python CLI that finds and removes duplicate virt-who hypervisor records in
[Red Hat Hybrid Cloud Console](https://console.redhat.com) (HCC) inventory.

When multiple Satellite servers or organizations report the same virtual
infrastructure, HCC can accumulate duplicate hypervisor entries (for example
`virt-who-esxi.example.com-1` and `virt-who-esxi.example.com-2`). These
duplicates inflate subscription counts in Subscription Watch. This tool
identifies those records, consolidates guest mappings onto a single primary
hypervisor, and deletes the extras.

## How it works

1. **Detect** — List inventory hosts whose `display_name` starts with a
   configurable prefix (default: `virt-who-`). Group hosts that share the same
   base name (the part before a trailing `-<number>` suffix).
2. **Elect primary** — Within each group, keep the host with the lowest suffix
   (`-1` beats `-2`; no suffix is treated as `0`).
3. **Consolidate guests** — For guests mapped to duplicate hypervisors via
   satellite facts, patch `virtual_host_name` and `virtual_host_uuid` to point
   at the primary.
4. **Delete duplicates** — Remove duplicate hypervisor inventory records.

```
virt-who-esxi.example.com-1  ──► primary (kept)
virt-who-esxi.example.com-2  ──► guests moved, then deleted
virt-who-esxi.example.com-3  ──► guests moved, then deleted
```

All API interaction goes through the HCC **Inventory** API. Dry-run is the
default; destructive changes require an explicit `--execute` flag.

## Requirements

- Python 3.10+
- A Red Hat Hybrid Cloud Console service account with appropriate RBAC
  permissions — see
  [Creating a service account](docs/service-account-permissions.md#creating-a-service-account-in-hybrid-cloud-console)
  and [required permissions](docs/service-account-permissions.md#required-rbac-permissions)

| Command | Minimum role |
| --- | --- |
| `detect` | Inventory Hosts viewer |
| `dedup --execute` | Inventory Hosts administrator |

## Installation

```bash
git clone <repo-url>
cd vdc-subscription-tracker
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Configuration

Copy the example files and set your service account credentials:

```bash
cp .env.example .env
cp config.example.yaml config.yaml   # optional
```

Environment variables (required):

| Variable | Description |
| --- | --- |
| `RH_CLIENT_ID` | Service account client ID |
| `RH_CLIENT_SECRET` | Service account client secret |

Optional settings in `config.yaml`:

| Key | Default | Description |
| --- | --- | --- |
| `api_base` | `https://console.redhat.com/api` | HCC API base URL |
| `hypervisor_prefix` | `virt-who-` | Inventory `display_name` prefix for hypervisors |
| `sso_url` | Red Hat SSO token endpoint | OAuth2 token URL |
| `sso_scope` | `api.console` | OAuth2 scope |

## Usage

### Detect duplicates (read-only)

```bash
python dedup_hypervisors.py detect
```

Lists duplicate hypervisor groups and the elected primary for each, without
making any changes.

### Deduplicate (dry-run by default)

```bash
python dedup_hypervisors.py dedup
```

Shows what would happen: guest fact patches and hypervisor deletions.

### Apply changes

```bash
python dedup_hypervisors.py dedup --execute
```

Prompts for confirmation before applying. Use `--yes` to skip the prompt:

```bash
python dedup_hypervisors.py dedup --execute --yes
```

### Common options

| Option | Description |
| --- | --- |
| `--config config.yaml` | Load optional YAML configuration |
| `--hypervisor-prefix virt-who-` | Override the hypervisor name prefix |
| `--output report.json` | Write a JSON audit report of all API calls and results |
| `--force` | Delete duplicates even if guest consolidation failed |

## Example output

```
Found 1 duplicate hypervisor group(s):

  Base: virt-who-esxi.example.com
    Primary (suffix 1): virt-who-esxi.example.com-1
    Duplicate (suffix 2): virt-who-esxi.example.com-2
```

## Limitations

- **Subscription Watch lag** — Inventory changes may take up to one conduit sync
  cycle to appear in Subscription Watch tallies.
- **Re-duplication** — If virt-who continues reporting from non-primary
  Satellites or organizations, duplicates can reappear. Fix the root cause by
  disabling duplicate virt-who reporting on those systems.
- **Guest mapping** — Guest-to-hypervisor reassignment uses inventory satellite
  facts (`PATCH /inventory/v1/hosts/{id}/facts/satellite`). There is no direct
  write API on the Subscription Watch side.

## Project structure

```
dedup_hypervisors.py          CLI entry point
vdc_dedup/
  auth.py                     SSO client-credentials token handling
  client.py                   HCC Inventory API client
  detect.py                   Duplicate detection and primary election
  guests.py                   Guest consolidation onto primary hypervisor
  delete.py                   Duplicate hypervisor deletion
  inventory_util.py           Inventory host and satellite fact helpers
  models.py                   Data models and display-name parsing
  cli.py                      Argument parsing and command handlers
docs/
  service-account-permissions.md   RBAC setup guide
config.example.yaml           Optional configuration template
.env.example                  Service account credential template
```

## Further reading

- [Creating a service account](docs/service-account-permissions.md#creating-a-service-account-in-hybrid-cloud-console) —
  step-by-step HCC console setup
- [Service account permissions](docs/service-account-permissions.md) — RBAC
  roles, API-to-permission mapping, and troubleshooting
- [Creating and managing service accounts](https://docs.redhat.com/en/documentation/red_hat_hybrid_cloud_console/1-latest/html-single/creating_and_managing_service_accounts/index) —
  Red Hat documentation
