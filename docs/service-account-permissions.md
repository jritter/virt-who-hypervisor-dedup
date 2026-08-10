# Hybrid Cloud Console service account permissions

This tool authenticates to Red Hat Hybrid Cloud Console (HCC) with a
[service account](https://console.redhat.com/iam/service-accounts) using OAuth2
client credentials. The service account must be added to a User Access group
that grants the RBAC permissions described below.

Only an **Organization Administrator** or **User Access administrator** can add
a service account to a User Access group
([docs](https://docs.redhat.com/en/documentation/red_hat_hybrid_cloud_console/1-latest/html-single/creating_and_managing_service_accounts/index)).

## Authentication

| Setting | Value |
| --- | --- |
| Token endpoint | `https://sso.redhat.com/auth/realms/redhat-external/protocol/openid-connect/token` |
| Grant type | `client_credentials` |
| Scope | `api.console` |
| Credentials | `RH_CLIENT_ID` and `RH_CLIENT_SECRET` (see `.env.example`) |

Every HCC API call sends `Authorization: Bearer <token>`.

## Required RBAC permissions

The tool uses the **Inventory** API only. It does **not** call Subscription
Watch (`rhsm-subscriptions`) in the current implementation.

### Minimum permissions

| Permission | Required for | Used by |
| --- | --- | --- |
| `inventory:hosts:read` | `detect` and `dedup` | List inventory hosts, read host details and satellite facts |
| `inventory:hosts:write` | `dedup --execute` only | Patch guest satellite facts, delete duplicate hypervisor hosts |

Permissions not used by this tool:

- `inventory:groups:read` / `inventory:groups:write` — workspace management
- Subscriptions viewer / Subscriptions administrator — Subscription Watch API

### Predefined roles (recommended)

Assign the service account to a dedicated User Access group with one of these
roles instead of picking individual permissions:

| Command | Role | Notes |
| --- | --- | --- |
| `status` / `detect` (read-only) | **Inventory Hosts viewer** | Sufficient to list hypervisors and guest mappings |
| `dedup --execute` | **Inventory Hosts administrator** | Includes read and write on inventory hosts |

Using **Inventory administrator** also works but grants broader inventory access
than this tool needs.

## API operations mapped to permissions

| Operation | HTTP | Endpoint | Permission |
| --- | --- | --- | --- |
| List hypervisors and guests | `GET` | `/inventory/v1/hosts` | `inventory:hosts:read` |
| Read a single host | `GET` | `/inventory/v1/hosts/{id}` | `inventory:hosts:read` |
| Reassign guest to primary hypervisor | `PATCH` | `/inventory/v1/hosts/{id}/facts/satellite` | `inventory:hosts:write` |
| Remove duplicate hypervisor record | `DELETE` | `/inventory/v1/hosts/{id}` | `inventory:hosts:write` |

### What each command does

**`status`** — connectivity check and inventory counts:

1. Obtain an SSO token (client credentials).
2. Paginate all inventory hosts.
3. Report totals for virt-who instances, VM guests, and other hosts.

**`detect`** — read-only duplicate discovery:

1. Paginate all inventory hosts.
2. Filter hosts whose `display_name` starts with the configured hypervisor
   prefix (default: `virt-who-`).
3. Group duplicates by base name and elect a primary.

**`dedup`** — guest consolidation and cleanup (writes when `--execute` is used):

1. Same discovery as `detect`.
2. For guests mapped to duplicate hypervisors, patch satellite facts to point at
   the primary hypervisor (`virtual_host_name`, `virtual_host_uuid`).
3. Delete duplicate hypervisor inventory records.

Without `--execute`, `dedup` runs in dry-run mode and only needs
`inventory:hosts:read`.

## Creating a service account in Hybrid Cloud Console

Setting up a service account is a two-step process:

1. **Create the service account** and save its credentials — any user in the
   organization can do this.
2. **Assign RBAC permissions** by adding the service account to a User Access
   group — requires an **Organization Administrator** or **User Access
   administrator**.

Official reference:
[Creating and managing service accounts](https://docs.redhat.com/en/documentation/red_hat_hybrid_cloud_console/1-latest/html/creating_and_managing_service_accounts/index)

### Step 1: Create the service account

Any logged-in user can create a service account.

1. Open [Hybrid Cloud Console](https://console.redhat.com).
2. Click the **Settings** icon (gear) in the top navigation.
3. Select **Service Accounts** (or go directly to
   [console.redhat.com/iam/service-accounts](https://console.redhat.com/iam/service-accounts)).
4. Click **Create service account**.
5. Enter a **Service account name** (for example, `vdc-dedup-automation`) and an
   optional short description.
6. Click **Create**.
7. Copy the **Client ID** and **Client secret** to a secure location.

> **Important:** The client secret is shown **only once**. If you close the
> credentials window without saving it, you must
> [reset the credentials](https://docs.redhat.com/en/documentation/red_hat_hybrid_cloud_console/1-latest/html/creating_and_managing_service_accounts/proc-ciam-svc-acct-overview-creating-service-acct#resetting-a-service-account-secret)
> to obtain a new secret.

8. Confirm you have saved the credentials, check the confirmation box, and close
   the window.

The service account now appears on the Service Accounts page, but it has **no
API permissions yet** until it is added to a User Access group.

### Step 2: Grant permissions via a User Access group

An Organization Administrator or User Access administrator must assign roles.
Choose one of the approaches below.

#### Option A — Create a dedicated group (recommended)

Best for a new automation account with least-privilege access.

1. Click the **Settings** icon → **User Access**.
2. Open the **Groups** tab.
3. Click **Create group**.
4. Enter a group name (for example, `vdc-dedup-inventory-admin`) and optional
   description, then click **Next**.
5. On the **Add roles** step, search for and select the role your use case
   requires:

   | Intended use | Select this role |
   | --- | --- |
   | Read-only `detect` | **Inventory Hosts viewer** |
   | Full `dedup --execute` | **Inventory Hosts administrator** |

   Click **Next**.
6. On **Add members**, click **Next** (skip adding human users).
7. On **Add service accounts**, select the service account you created in
   Step 1, then click **Next**.
8. Review the summary and click **Submit**.

The service account now inherits the inventory permissions granted to that group.

#### Option B — Add to an existing group

Use this when a suitable group already exists (for example, one that already has
**Inventory Hosts administrator**).

1. Click the **Settings** icon → **User Access**.
2. Open the **Groups** tab and click the target group name.
3. Open the **Service accounts** tab.
4. Click **Add service account**.
5. Select your service account and click **Add to group**.

### Step 3: Configure this tool

Copy the credentials into your environment:

```bash
cp .env.example .env
# Edit .env and set:
#   RH_CLIENT_ID=<client ID from Step 1>
#   RH_CLIENT_SECRET=<client secret from Step 1>
```

Or export them directly:

```bash
export RH_CLIENT_ID="..."
export RH_CLIENT_SECRET="..."
```

### Step 4: Verify access

After the service account is in a group with the correct role, verify that
authentication and permissions work:

```bash
export RH_CLIENT_ID="..."
export RH_CLIENT_SECRET="..."

# Obtain a token
curl -s "${SSO_URL:-https://sso.redhat.com/auth/realms/redhat-external/protocol/openid-connect/token}" \
  --data-urlencode "grant_type=client_credentials" \
  --data-urlencode "client_id=${RH_CLIENT_ID}" \
  --data-urlencode "client_secret=${RH_CLIENT_SECRET}" \
  --data-urlencode "scope=api.console" | jq -r .access_token

# Verify inventory read access (replace TOKEN)
curl -s -H "Authorization: Bearer TOKEN" \
  "https://console.redhat.com/api/inventory/v1/hosts?limit=1"

# Verify RBAC grants for inventory (replace TOKEN)
curl -s -H "Authorization: Bearer TOKEN" \
  "https://console.redhat.com/api/rbac/v1/access/?application=inventory"

# Run a read-only check with this tool
python dedup_hypervisors.py detect
```

If Step 4 returns **403 Forbidden**, the service account is not yet in a User
Access group with inventory permissions, or the token was obtained before roles
were assigned — request a fresh token and try again.

### Who can perform each task

| Task | Required role |
| --- | --- |
| Create a service account | Any HCC user |
| Create a User Access group | Organization Administrator or User Access administrator |
| Add a service account to a group | Organization Administrator or User Access administrator |
| Reset or delete any service account | Service account owner, or Organization Administrator |

### Credential rotation

To rotate the client secret without changing the client ID:

1. **Settings** → **Service Accounts**.
2. Select the service account → options menu (⋮) → **Reset credentials**.
3. Save the new secret and update `.env` or your secrets store.

## Troubleshooting

| HTTP status | Likely cause | Action |
| --- | --- | --- |
| **401 Unauthorized** | Invalid or expired token; wrong client ID/secret | Regenerate credentials; confirm `scope=api.console` |
| **403 Forbidden** | Service account not in a User Access group, or group lacks inventory permissions | Add the account to a group with **Inventory Hosts viewer** (read) or **Inventory Hosts administrator** (read + write) |
| **403 on PATCH/DELETE only** | Group has viewer but not administrator role | Grant `inventory:hosts:write` or assign **Inventory Hosts administrator** |
| **404 on DELETE** | Host already removed from inventory | Usually harmless; Subscription Watch may still show the hypervisor until the next conduit sync |

The tool exits with an actionable message on 401/403 responses from the Inventory
API.

## Principle of least privilege

| Use case | Recommended group membership |
| --- | --- |
| Monitoring / reporting (`detect`) | **Inventory Hosts viewer** |
| One-time or scheduled cleanup (`dedup --execute`) | **Inventory Hosts administrator** |
| Both detect and dedup on the same account | **Inventory Hosts administrator** |

Consider using separate service accounts for read-only detection and destructive
deduplication if your security policy requires it.
