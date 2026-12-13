"""GitHub Enterprise Audit Log Stream provider (REST fallback: GraphQL lacks audit stream API)."""

from __future__ import annotations

from typing import Any

from gh_iac.core.client import GitHubAPIError, GitHubClient
from gh_iac.core.config import ResourceKind, ResourceSpec
from gh_iac.core.state import sanitize_attributes
from gh_iac.providers.base import RemoteResource


class EnterpriseAuditStreamProvider:
    """Manages Enterprise audit log streaming (S3, Azure, Splunk, Datadog, GCS).

    REST fallback: GitHub's GraphQL API does not expose audit log stream queries or mutations.
    """

    kind: ResourceKind = "enterprise_audit_stream"

    def __init__(self, client: GitHubClient) -> None:
        self.client = client

    def _from_rest(self, enterprise: str, data: dict[str, Any]) -> RemoteResource:
        sid = data["id"]
        vendor = data.get("vendor_specific") or {}
        return RemoteResource(
            remote_id=f"{enterprise}#{sid}",
            node_id=None,
            attributes={
                "enterprise": enterprise,
                "stream_type": data.get("stream_type"),
                "enabled": data.get("enabled", True),
                "vendor_specific": sanitize_attributes(vendor) if isinstance(vendor, dict) else {},
            },
        )

    async def read(self, spec: ResourceSpec) -> RemoteResource | None:
        enterprise = str(spec.attributes["enterprise"])
        stream_type = str(spec.attributes["stream_type"])
        try:
            streams: list[dict[str, Any]] = await self.client.rest_request(
                "GET", f"/enterprises/{enterprise}/audit-log/streams"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        for st in streams:
            if st.get("stream_type") == stream_type:
                return self._from_rest(enterprise, st)
        return None

    async def create(self, spec: ResourceSpec) -> RemoteResource:
        enterprise = str(spec.attributes["enterprise"])
        payload = {
            "stream_type": spec.attributes["stream_type"],
            "enabled": spec.attributes.get("enabled", True),
            "vendor_specific": spec.attributes.get("vendor_specific", {}),
        }
        data = await self.client.rest_request(
            "POST", f"/enterprises/{enterprise}/audit-log/streams", json=payload
        )
        return self._from_rest(enterprise, data)

    async def update(self, spec: ResourceSpec, current: RemoteResource) -> RemoteResource:
        enterprise, sid = current.remote_id.split("#", 1)
        payload = {
            "stream_type": spec.attributes["stream_type"],
            "enabled": spec.attributes.get("enabled", True),
            "vendor_specific": spec.attributes.get("vendor_specific", {}),
        }
        data = await self.client.rest_request(
            "PUT", f"/enterprises/{enterprise}/audit-log/streams/{sid}", json=payload
        )
        return self._from_rest(enterprise, data)

    async def delete(self, spec: ResourceSpec, current: RemoteResource) -> None:
        _ = spec
        enterprise, sid = current.remote_id.split("#", 1)
        await self.client.rest_request(
            "DELETE", f"/enterprises/{enterprise}/audit-log/streams/{sid}"
        )

    async def import_resource(self, identifier: str) -> RemoteResource | None:
        """Import by `<enterprise>#<stream_id>`."""
        if "#" not in identifier:
            raise ValueError("Audit stream identifier must be in '<enterprise>#<id>' format.")
        enterprise, sid = identifier.split("#", 1)
        try:
            data = await self.client.rest_request(
                "GET", f"/enterprises/{enterprise}/audit-log/streams/{sid}"
            )
        except GitHubAPIError as exc:
            if exc.status_code == 404:
                return None
            raise
        return self._from_rest(enterprise, data)
