from __future__ import annotations

import time
from dataclasses import dataclass, field

import httpx

from .writer import writer


class WorkflowyAPIError(RuntimeError):
    def __init__(
        self, message: str, *, status_code: int | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code


@dataclass(slots=True)
class WorkflowyClient:
    api_key: str = field(repr=False)
    base_url: str = "https://workflowy.com/api/v1"
    max_retries: int = 5
    timeout: float = 30.0
    _client: httpx.Client = field(init=False, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.api_key, str) or not self.api_key or any(
            ord(character) < 32 or ord(character) > 126 for character in self.api_key
        ):
            raise WorkflowyAPIError("Workflowy API credential has an invalid header format")
        self._client = httpx.Client(
            base_url=self.base_url.rstrip("/"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "User-Agent": "workflowy-importer/0.2",
            },
            timeout=self.timeout,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "WorkflowyClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def _request(self, method, path, **kwargs):
        if method.upper() in {"GET", "HEAD"}:
            return self._request_unlocked(method, path, **kwargs)
        with writer():
            return self._request_unlocked(method, path, **kwargs)

    def _request_unlocked(
        self,
        method: str,
        path: str,
        *,
        retry_safe: bool = False,
        retry_rate_limited: bool = False,
        **kwargs,
    ) -> httpx.Response:
        attempts = self.max_retries + 1 if retry_safe or retry_rate_limited else 1
        for attempt in range(attempts):
            try:
                response = self._client.request(
                    method, path, **kwargs
                )
            except httpx.RequestError:
                if not retry_safe or attempt + 1 >= attempts:
                    break
                time.sleep(min(2**attempt, 8))
                continue

            retryable_status = response.status_code in {
                429,
                500,
                502,
                503,
                504,
            }
            if (
                retryable_status
                and (retry_safe or (retry_rate_limited and response.status_code == 429))
                and attempt + 1 < attempts
            ):
                retry_after = response.headers.get("Retry-After")
                try:
                    if retry_after:
                        delay = float(retry_after)
                    elif response.status_code == 429:
                        payload = response.json()
                        body_retry_after = payload.get("retry_after") or payload.get("retryAfter")
                        delay = float(body_retry_after) if body_retry_after is not None else 60.0
                    else:
                        delay = min(2**attempt, 8)
                except (ValueError, TypeError, httpx.DecodingError):
                    delay = 60.0 if response.status_code == 429 else min(2**attempt, 8)
                time.sleep(max(0.0, min(delay, 60.0)))
                continue

            if response.is_error:
                raise WorkflowyAPIError(
                    f"Workflowy API {method} failed: HTTP {response.status_code}",
                    status_code=response.status_code,
                )
            return response

        raise WorkflowyAPIError("Workflowy API transport failed") from None

    def create_node(
        self,
        parent_id: str,
        name: str,
        layout_mode: str = "bullets",
        position: str = "bottom",
        note: str | None = None,
    ) -> str:
        payload: dict[str, object] = {
            "parent_id": parent_id,
            "name": name,
            "layoutMode": layout_mode,
            "position": position,
        }
        if note is not None:
            payload["note"] = note
        response = self._request(
            "POST", "/nodes", json=payload
        )
        item_id = response.json().get("item_id")
        if not item_id:
            raise WorkflowyAPIError(
                "Create node response did not contain item_id"
            )
        return str(item_id)

    def update_node(
        self,
        node_id: str,
        name: str | None = None,
        *,
        note: str | None = None,
        layout_mode: str | None = None,
    ) -> None:
        payload: dict[str, object] = {}
        if name is not None:
            payload["name"] = name
        if note is not None:
            payload["note"] = note
        if layout_mode is not None:
            payload["layoutMode"] = layout_mode
        if not payload:
            return
        self._request(
            "POST", f"/nodes/{node_id}", json=payload,
            retry_rate_limited=True,
        )

    def complete_node(self, node_id: str) -> None:
        self._request(
            "POST", f"/nodes/{node_id}/complete"
        )

    def uncomplete_node(self, node_id: str) -> None:
        self._request(
            "POST", f"/nodes/{node_id}/uncomplete"
        )

    def delete_node(self, node_id: str) -> None:
        self._request("DELETE", f"/nodes/{node_id}")

    def move_node(
        self,
        node_id: str,
        parent_id: str,
        position: str | int = "top",
    ) -> None:
        self._request(
            "POST",
            f"/nodes/{node_id}/move",
            json={
                "parent_id": parent_id,
                "position": position,
            },
            retry_rate_limited=True,
        )

    def mirror_node(
        self,
        node_id: str,
        parent_id: str,
        position: str = "top",
    ) -> tuple[str, str]:
        response = self._request(
            "POST",
            f"/nodes/{node_id}/mirror",
            json={
                "parent_id": parent_id,
                "position": position,
            },
        )
        data = response.json()
        item_id = data.get("item_id")
        origin_id = data.get("origin_id")
        if not item_id or not origin_id:
            raise WorkflowyAPIError(
                "Mirror response did not contain "
                "item_id/origin_id"
            )
        return str(item_id), str(origin_id)

    def delete_mirror(self, node_id: str) -> None:
        self._request(
            "DELETE", f"/nodes/{node_id}/mirror"
        )

    def get_node(self, node_id: str) -> dict:
        response = self._request(
            "GET",
            f"/nodes/{node_id}",
            retry_safe=True,
        )
        node = response.json().get("node")
        if not isinstance(node, dict):
            raise WorkflowyAPIError(
                "Retrieve node response did not contain "
                "a node object"
            )
        return node

    def list_nodes(self, parent_id: str) -> list[dict]:
        response = self._request(
            "GET",
            "/nodes",
            params={"parent_id": parent_id},
            retry_safe=True,
        )
        nodes = response.json().get("nodes")
        if not isinstance(nodes, list):
            raise WorkflowyAPIError(
                "List nodes response did not contain "
                "a nodes array"
            )
        return [
            node for node in nodes
            if isinstance(node, dict)
        ]

    def export_nodes(self) -> list[dict]:
        response = self._request(
            "GET", "/nodes-export", retry_safe=True
        )
        nodes = response.json().get("nodes")
        if not isinstance(nodes, list):
            raise WorkflowyAPIError(
                "Export response did not contain "
                "a nodes array"
            )
        return [
            node for node in nodes
            if isinstance(node, dict)
        ]

    def list_targets(self) -> list[dict]:
        response = self._request(
            "GET", "/targets", retry_safe=True
        )
        targets = response.json().get("targets")
        if not isinstance(targets, list):
            raise WorkflowyAPIError(
                "Targets response did not contain "
                "a targets array"
            )
        return [
            target for target in targets
            if isinstance(target, dict)
        ]

    def resolve_target_id(self, target: str) -> str:
        return str(self.get_node(target)["id"])

    def node_exists(self, node_id: str) -> bool:
        try:
            self.get_node(node_id)
            return True
        except WorkflowyAPIError as exc:
            if exc.status_code == 404:
                return False
            raise
