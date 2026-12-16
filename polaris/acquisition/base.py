"""Provider base class and availability policy.

Every data source in POLARIS is a :class:`Provider`. A provider either returns
a payload together with a provenance record whose ``access_status`` is ``live``
or ``cached``, or it returns ``None`` and registers an ``unavailable`` record
carrying the reason. There is no third option, which is how the system keeps
its promise never to imply that an unavailable dataset was acquired.
"""
from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable

import config
from polaris.utilities.logging_setup import get_logger
from polaris.utilities.provenance import DatasetProvenance, ProvenanceLedger

log = get_logger("acquisition.base")

try:  # pragma: no cover
    import requests

    HAS_REQUESTS = True
except Exception:  # pragma: no cover
    requests = None  # type: ignore[assignment]
    HAS_REQUESTS = False


@dataclass
class AcquisitionResult:
    """What a provider hands back: payload plus its provenance record."""

    payload: Any
    provenance: DatasetProvenance

    @property
    def ok(self) -> bool:
        return self.payload is not None and self.provenance.is_available


class ProviderUnavailable(RuntimeError):
    """Raised in strict ``live`` mode when a required provider cannot be used."""


class Provider(ABC):
    """A single external data source."""

    #: stable identifier used as the provenance dataset_id prefix
    provider_id: str = "provider"
    #: human-readable organisation name
    organisation: str = "unknown"
    #: whether the provider needs credentials to work at all
    requires_credentials: bool = False

    def __init__(self, ledger: ProvenanceLedger | None = None) -> None:
        # explicit None test: an empty ledger is falsy (it defines __len__)
        self.ledger = ProvenanceLedger() if ledger is None else ledger

    # -- contract ----------------------------------------------------------
    @abstractmethod
    def availability(self) -> tuple[bool, str]:
        """Return (usable, reason). Must not perform heavy work."""

    @abstractmethod
    def fetch(self, **kwargs: Any) -> AcquisitionResult | None:
        """Retrieve data, or return None after registering an unavailable record."""

    # -- helpers for subclasses -------------------------------------------
    def unavailable(self, dataset_id: str, title: str, reason: str, **kw: Any) -> None:
        log.warning("%s unavailable: %s", dataset_id, reason)
        self.ledger.register_unavailable(
            dataset_id=dataset_id,
            provider=self.organisation,
            title=title,
            reason=reason,
            **kw,
        )

    def http_get(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        stream: bool = False,
        timeout: float | None = None,
    ):
        """GET with bounded retries and exponential backoff. None on failure."""
        if not HAS_REQUESTS:
            log.warning("requests not installed; cannot reach %s", url)
            return None
        timeout = timeout or config.NETWORK_TIMEOUT_S
        last: Exception | None = None
        for attempt in range(config.MAX_LIVE_RETRIES + 1):
            try:
                resp = requests.get(
                    url, params=params, headers=headers,
                    timeout=timeout, stream=stream,
                )
                if resp.status_code == 200:
                    return resp
                last = RuntimeError(f"HTTP {resp.status_code}: {resp.reason}")
                if 400 <= resp.status_code < 500 and resp.status_code != 429:
                    break  # client errors will not improve on retry
            except Exception as exc:
                last = exc
            if attempt < config.MAX_LIVE_RETRIES:
                time.sleep(1.5 * (2**attempt))
        log.warning("GET %s failed: %s", url, last)
        return None

    def http_post(
        self,
        url: str,
        data: Any = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ):
        if not HAS_REQUESTS:
            log.warning("requests not installed; cannot reach %s", url)
            return None
        timeout = timeout or config.NETWORK_TIMEOUT_S
        last: Exception | None = None
        for attempt in range(config.MAX_LIVE_RETRIES + 1):
            try:
                resp = requests.post(
                    url, data=data, json=json_body, headers=headers, timeout=timeout
                )
                if resp.status_code == 200:
                    return resp
                last = RuntimeError(f"HTTP {resp.status_code}: {resp.reason}")
                if 400 <= resp.status_code < 500 and resp.status_code != 429:
                    break
            except Exception as exc:
                last = exc
            if attempt < config.MAX_LIVE_RETRIES:
                time.sleep(2.0 * (2**attempt))
        log.warning("POST %s failed: %s", url, last)
        return None


def mode_allows_network() -> bool:
    return config.DATA_MODE in ("auto", "live")


def mode_allows_synthetic() -> bool:
    return config.DATA_MODE in ("auto", "synthetic")


def guard_live_only(provider_id: str, reason: str) -> None:
    """In strict live mode, a missing provider is a hard failure."""
    if config.DATA_MODE == "live":
        raise ProviderUnavailable(
            f"POLARIS_DATA_MODE=live but provider {provider_id!r} is unusable: {reason}"
        )


def run_providers(
    providers: list[Provider],
    kwargs_by_provider: dict[str, dict[str, Any]] | None = None,
) -> dict[str, AcquisitionResult]:
    """Fetch from each provider, tolerating individual failures."""
    out: dict[str, AcquisitionResult] = {}
    kwargs_by_provider = kwargs_by_provider or {}
    for p in providers:
        usable, reason = p.availability()
        if not usable:
            guard_live_only(p.provider_id, reason)
            p.unavailable(
                dataset_id=f"{p.provider_id}",
                title=f"{p.organisation} {p.provider_id}",
                reason=reason,
            )
            continue
        try:
            res = p.fetch(**kwargs_by_provider.get(p.provider_id, {}))
        except Exception as exc:
            log.exception("provider %s raised", p.provider_id)
            guard_live_only(p.provider_id, str(exc))
            p.unavailable(
                dataset_id=f"{p.provider_id}",
                title=f"{p.organisation} {p.provider_id}",
                reason=f"exception during fetch: {exc}",
            )
            continue
        if res is not None and res.ok:
            out[p.provider_id] = res
    return out
