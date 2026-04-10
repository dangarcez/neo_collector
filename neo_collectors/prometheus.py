from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests

from .config import PrometheusConfig
from .errors import PrometheusError


@dataclass(frozen=True)
class MetricSample:
    labels: dict[str, str]
    value: float | str
    timestamp: float

    def resolvable_fields(self) -> dict[str, float | str]:
        fields: dict[str, float | str] = dict(self.labels)
        fields["__value__"] = self.value
        fields["__timestamp__"] = self.timestamp
        return fields


class PrometheusClient:
    def __init__(self, config: PrometheusConfig) -> None:
        self.config = config
        self.session = requests.Session()
        self.session.headers.update(config.headers)

    def query_instant(self, query: str) -> list[MetricSample]:
        try:
            response = self.session.get(
                f"{self.config.base_url}/api/v1/query",
                params={"query": query},
                timeout=self.config.timeout_seconds,
                verify=self.config.verify_tls,
            )
            response.raise_for_status()
        except requests.RequestException as exc:
            raise PrometheusError(f"Prometheus query failed: {exc}") from exc

        payload = response.json()
        if payload.get("status") != "success":
            raise PrometheusError(f"Prometheus returned an error payload: {payload}")

        data = payload.get("data", {})
        result_type = data.get("resultType")
        result = data.get("result")

        if result_type == "vector":
            return [self._parse_vector_sample(item) for item in result]
        if result_type == "scalar":
            return [self._parse_scalar_sample(result)]
        if result_type == "matrix":
            return [self._parse_matrix_sample(item) for item in result]

        raise PrometheusError(f"Unsupported Prometheus resultType: {result_type}")

    def _parse_vector_sample(self, item: dict[str, Any]) -> MetricSample:
        metric = item.get("metric", {})
        timestamp, value = item.get("value", [0, "0"])
        return MetricSample(labels=dict(metric), value=_parse_numeric(value), timestamp=float(timestamp))

    def _parse_scalar_sample(self, item: list[Any]) -> MetricSample:
        timestamp, value = item
        return MetricSample(labels={}, value=_parse_numeric(value), timestamp=float(timestamp))

    def _parse_matrix_sample(self, item: dict[str, Any]) -> MetricSample:
        values = item.get("values") or []
        if not values:
            raise PrometheusError("Prometheus matrix result contains an empty time series.")
        timestamp, value = values[-1]
        return MetricSample(
            labels=dict(item.get("metric", {})),
            value=_parse_numeric(value),
            timestamp=float(timestamp),
        )


def _parse_numeric(raw: Any) -> float | str:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return str(raw)
