"""Hybrid Cloud Console API client."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlparse

import requests

from vdc_dedup.auth import TokenProvider

ACCEPT_JSON = "application/json"


@dataclass
class AuditEntry:
    method: str
    url: str
    status_code: int | None
    detail: str = ""


@dataclass
class HybridCloudClient:
    """HTTP client for inventory and rhsm-subscriptions APIs."""

    token_provider: TokenProvider
    api_base: str = "https://console.redhat.com/api"
    audit_log: list[AuditEntry] = field(default_factory=list)

    def _headers(
        self,
        *,
        accept: str = ACCEPT_JSON,
        content_type: str | None = None,
    ) -> dict[str, str]:
        headers = self.token_provider.auth_headers()
        headers["Accept"] = accept
        if content_type:
            headers["Content-Type"] = content_type
        return headers

    def _auth_headers(self, accept: str = ACCEPT_JSON) -> dict[str, str]:
        headers = self.token_provider.auth_headers()
        headers["Accept"] = accept
        return headers

    def _url(self, path: str) -> str:
        return urljoin(self.api_base.rstrip("/") + "/", path.lstrip("/"))

    def _record(self, method: str, url: str, status_code: int | None, detail: str = "") -> None:
        self.audit_log.append(AuditEntry(method, url, status_code, detail))

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        accept: str = ACCEPT_JSON,
        retry_auth: bool = True,
    ) -> requests.Response:
        url = self._url(path)
        headers = (
            self._headers(accept=accept, content_type="application/json")
            if json_body is not None
            else self._auth_headers(accept=accept)
        )
        resp = requests.request(
            method,
            url,
            headers=headers,
            params=params,
            json=json_body,
            timeout=60,
        )

        if resp.status_code == 401 and retry_auth:
            self.token_provider.get_token(force_refresh=True)
            return self._request(
                method,
                path,
                params=params,
                json_body=json_body,
                accept=accept,
                retry_auth=False,
            )

        self._record(method, url, resp.status_code, resp.text[:500] if resp.status_code >= 400 else "")
        self._handle_auth_errors(resp)
        return resp

    @staticmethod
    def _handle_auth_errors(resp: requests.Response) -> None:
        if resp.status_code == 401:
            raise SystemExit(
                "401 Unauthorized: token missing, expired, or invalid. "
                "Generate a new token and verify Authorization header syntax."
            )
        if resp.status_code == 403:
            raise SystemExit(
                "403 Forbidden: service account lacks RBAC permissions. "
                "Ensure inventory:hosts:read (detect) and inventory:hosts:write "
                "(dedup --execute). See docs/service-account-permissions.md."
            )

    def get_json(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        accept: str = ACCEPT_JSON,
    ) -> dict[str, Any]:
        resp = self._request("GET", path, params=params, accept=accept)
        resp.raise_for_status()
        return resp.json()

    def delete(self, path: str) -> requests.Response:
        return self._request("DELETE", path)

    def patch_json(self, path: str, body: dict[str, Any]) -> requests.Response:
        resp = self._request("PATCH", path, json_body=body)
        return resp

    def paginate(
        self,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        data_key: str = "data",
        accept: str = ACCEPT_JSON,
    ) -> list[dict[str, Any]]:
        """Follow links.next until all pages are retrieved."""
        params = dict(params or {})
        if "limit" not in params:
            params["limit"] = 100

        items: list[dict[str, Any]] = []
        next_url: str | None = None

        while True:
            if next_url:
                resp = requests.get(
                    next_url,
                    headers=self._auth_headers(accept=accept),
                    timeout=60,
                )
                self._record("GET", next_url, resp.status_code)
                self._handle_auth_errors(resp)
                resp.raise_for_status()
                payload = resp.json()
            else:
                payload = self.get_json(path, params, accept=accept)

            page_items = payload.get(data_key, payload.get("results", []))
            if isinstance(page_items, list):
                items.extend(page_items)

            links = payload.get("links") or {}
            next_link = links.get("next")
            if not next_link:
                break
            if next_link.startswith("http"):
                next_url = next_link
            elif next_link.startswith("/api/"):
                parsed = urlparse(self.api_base)
                next_url = f"{parsed.scheme}://{parsed.netloc}{next_link}"
            else:
                next_url = self._url(next_link.lstrip("/"))

        return items

    def list_inventory_hosts(self) -> list[dict[str, Any]]:
        return self.paginate(
            "inventory/v1/hosts",
            data_key="results",
            accept=ACCEPT_JSON,
        )

    def get_inventory_host(self, inventory_id: str) -> dict[str, Any]:
        return self.get_json(f"inventory/v1/hosts/{inventory_id}")

    def inventory_host_exists(self, inventory_id: str) -> bool:
        """Return whether a host is still present in Hybrid Cloud inventory."""
        path = f"inventory/v1/hosts/{inventory_id}"
        resp = self._request("GET", path)
        if resp.status_code == 404:
            return False
        if resp.status_code != 200:
            resp.raise_for_status()
        return True

    def patch_guest_satellite_facts(
        self,
        guest_inventory_id: str,
        *,
        virtual_host_uuid: str,
        virtual_host_name: str,
    ) -> requests.Response:
        """Point guest satellite facts at the primary hypervisor."""
        path = f"inventory/v1/hosts/{guest_inventory_id}/facts/satellite"
        body = {
            "virtual_host_uuid": virtual_host_uuid,
            "virtual_host_name": virtual_host_name,
        }
        return self.patch_json(path, body)

    def delete_inventory_host(self, inventory_id: str) -> requests.Response:
        """DELETE inventory host; caller handles 404 as already removed."""
        return self.delete(f"inventory/v1/hosts/{inventory_id}")
