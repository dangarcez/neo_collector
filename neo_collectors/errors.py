"""Project-specific exception types."""


class ConfigError(ValueError):
    """Raised when the YAML configuration is invalid."""


class PrometheusError(RuntimeError):
    """Raised when a Prometheus request fails."""


class Neo4jError(RuntimeError):
    """Raised when a Neo4j request fails."""


class ResolutionError(RuntimeError):
    """Raised when a query sample cannot be materialized into a graph item."""
