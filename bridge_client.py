"""HTTP client for the Windows MT5 bridge.

The plugin holds only a bearer token. Broker credentials live on the Windows host and
never cross this boundary.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Optional


class BridgeError(RuntimeError):
    def __init__(self, status: int, body: Any) -> None:
        super().__init__(f"bridge HTTP {status}: {body}")
        self.status = status
        self.body = body


@dataclass
class BridgeClient:
    base_url: str
    token: str
    timeout: float = 10.0

    def _call(self, method: str, path: str, payload: Optional[dict] = None) -> Any:
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(
            f"{self.base_url.rstrip('/')}{path}",
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            raise BridgeError(e.code, e.read().decode(errors="replace")) from e
        except urllib.error.URLError as e:
            raise BridgeError(0, f"unreachable: {e.reason}") from e

    # read
    def health(self) -> dict:
        return self._call("GET", "/health")

    def account(self) -> dict:
        return self._call("GET", "/account")

    def positions(self) -> list[dict]:
        return self._call("GET", "/positions")

    def symbol(self, name: str) -> dict:
        return self._call("GET", f"/symbol/{name}")

    def quote(self, name: str) -> dict:
        return self._call("GET", f"/quote/{name}")

    # write
    def order(self, **fields: Any) -> dict:
        return self._call("POST", "/order", fields)

    def close(self, ticket: int, volume: Optional[float] = None) -> dict:
        return self._call("POST", "/close", {"ticket": ticket, "volume": volume})
