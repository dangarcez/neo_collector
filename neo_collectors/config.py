from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml

from .errors import ConfigError
from .utils import expand_env_variables, normalize_url, validate_identifier

ScalarValue = str | int | float | bool
PropertyValue = ScalarValue | list[ScalarValue]

NODE_RESERVED_PROPERTIES = {"node_uid", "origin", "created_at", "updated_at", "template_hashes"}
REL_RESERVED_PROPERTIES = {"rel_uid", "origin", "created_at", "updated_at", "template_hashes"}


@dataclass(frozen=True)
class Condition:
    label: str
    equals: str


@dataclass(frozen=True)
class NodeDefinition:
    type: str
    template_hashes: list[str]
    conditions: list[Condition] = field(default_factory=list)
    static_properties: dict[str, PropertyValue] = field(default_factory=dict)
    label_properties: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RelationshipEndpoint:
    type: str
    match_static_attributes: dict[str, PropertyValue] = field(default_factory=dict)
    match_label_attributes: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class RelationshipDefinition:
    type: str
    template_hashes: list[str]
    source: RelationshipEndpoint
    target: RelationshipEndpoint
    conditions: list[Condition] = field(default_factory=list)
    static_properties: dict[str, PropertyValue] = field(default_factory=dict)
    label_properties: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PrometheusConfig:
    base_url: str
    timeout_seconds: int = 30
    verify_tls: bool = True
    headers: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Neo4jConfig:
    uri: str
    database: str
    username: str | None = None
    password: str | None = None
    timeout_seconds: int = 30
    verify_connectivity: bool = True


@dataclass(frozen=True)
class RuntimeConfig:
    default_interval_seconds: int = 60
    sleep_seconds: float = 1.0
    dry_run: bool = False


@dataclass(frozen=True)
class QueryJob:
    name: str
    query: str
    interval_seconds: int
    nodes: list[NodeDefinition] = field(default_factory=list)
    relationships: list[RelationshipDefinition] = field(default_factory=list)


@dataclass(frozen=True)
class AppConfig:
    prometheus: PrometheusConfig
    neo4j: Neo4jConfig
    runtime: RuntimeConfig
    jobs: list[QueryJob]


def load_config(path: str | Path) -> AppConfig:
    config_path = Path(path)
    if not config_path.exists():
        raise ConfigError(f"Configuration file not found: {config_path}")

    raw_text = expand_env_variables(config_path.read_text(encoding="utf-8"))
    payload = yaml.safe_load(raw_text)
    if not isinstance(payload, dict):
        raise ConfigError("The root of the YAML configuration must be a mapping.")

    runtime = _parse_runtime(payload.get("runtime"))
    config = AppConfig(
        prometheus=_parse_prometheus(payload.get("prometheus")),
        neo4j=_parse_neo4j(payload.get("neo4j")),
        runtime=runtime,
        jobs=_parse_jobs(payload.get("jobs"), runtime.default_interval_seconds),
    )
    _validate_unique_job_names(config.jobs)
    return config


def _parse_prometheus(raw: Any) -> PrometheusConfig:
    section = _ensure_mapping(raw, "prometheus")
    return PrometheusConfig(
        base_url=normalize_url(_ensure_string(section.get("base_url"), "prometheus.base_url")),
        timeout_seconds=_ensure_positive_int(
            section.get("timeout_seconds", 30), "prometheus.timeout_seconds"
        ),
        verify_tls=_ensure_bool(section.get("verify_tls", True), "prometheus.verify_tls"),
        headers=_parse_headers(section.get("headers", {}), "prometheus.headers"),
    )


def _parse_neo4j(raw: Any) -> Neo4jConfig:
    section = _ensure_mapping(raw, "neo4j")
    uri = section.get("uri", section.get("base_url"))
    username = section.get("username")
    password = section.get("password")
    password_env = section.get("password_env")

    if password is not None and password_env is not None:
        raise ConfigError("Use only one of neo4j.password or neo4j.password_env.")

    if password_env is not None:
        password = _ensure_string(password_env, "neo4j.password_env")
        from os import getenv

        resolved = getenv(password)
        if resolved is None:
            raise ConfigError(f"Environment variable '{password}' referenced by neo4j.password_env is missing.")
        password = resolved
    elif password is not None:
        password = _ensure_string(password, "neo4j.password")

    if username is not None:
        username = _ensure_string(username, "neo4j.username")
    if (username and password is None) or (password and username is None):
        raise ConfigError("neo4j.username and neo4j.password must be provided together.")

    return Neo4jConfig(
        uri=_parse_neo4j_uri(uri),
        database=_ensure_string(section.get("database", "neo4j"), "neo4j.database"),
        username=username,
        password=password,
        timeout_seconds=_ensure_positive_int(section.get("timeout_seconds", 30), "neo4j.timeout_seconds"),
        verify_connectivity=_ensure_bool(
            section.get("verify_connectivity", True),
            "neo4j.verify_connectivity",
        ),
    )


def _parse_runtime(raw: Any) -> RuntimeConfig:
    if raw is None:
        return RuntimeConfig()

    section = _ensure_mapping(raw, "runtime")
    return RuntimeConfig(
        default_interval_seconds=_ensure_positive_int(
            section.get("default_interval_seconds", 60), "runtime.default_interval_seconds"
        ),
        sleep_seconds=_ensure_positive_float(section.get("sleep_seconds", 1.0), "runtime.sleep_seconds"),
        dry_run=_ensure_bool(section.get("dry_run", False), "runtime.dry_run"),
    )


def _parse_jobs(raw: Any, default_interval_seconds: int) -> list[QueryJob]:
    jobs = _ensure_list(raw, "jobs")
    if not jobs:
        raise ConfigError("At least one job must be defined in jobs.")

    return [_parse_job(item, default_interval_seconds) for item in jobs]


def _parse_job(raw: Any, default_interval_seconds: int) -> QueryJob:
    section = _ensure_mapping(raw, "job")
    nodes = [_parse_node_definition(item) for item in _ensure_list(section.get("nodes", []), "job.nodes")]
    relationships = [
        _parse_relationship_definition(item)
        for item in _ensure_list(section.get("relationships", []), "job.relationships")
    ]
    if not nodes and not relationships:
        raise ConfigError(f"Job '{section.get('name')}' must define at least one node or relationship.")

    return QueryJob(
        name=_ensure_string(section.get("name"), "job.name"),
        query=_ensure_string(section.get("query"), "job.query"),
        interval_seconds=_ensure_positive_int(
            section.get("interval_seconds", default_interval_seconds), "job.interval_seconds"
        ),
        nodes=nodes,
        relationships=relationships,
    )


def _parse_node_definition(raw: Any) -> NodeDefinition:
    section = _ensure_mapping(raw, "node")
    static_properties = _parse_property_map(
        section.get("static_properties", {}),
        "node.static_properties",
        reserved_keys=NODE_RESERVED_PROPERTIES,
    )
    label_properties = _parse_label_map(
        section.get("label_properties", {}),
        "node.label_properties",
        reserved_keys=NODE_RESERVED_PROPERTIES,
    )
    _ensure_no_property_overlap(static_properties, label_properties, "node")
    _ensure_required_name(static_properties, label_properties, "node")
    return NodeDefinition(
        type=validate_identifier(_ensure_string(section.get("type"), "node.type"), "Node type"),
        template_hashes=_parse_template_hashes(section.get("template_hashes"), "node.template_hashes"),
        conditions=_parse_conditions(section.get("conditions", []), "node.conditions"),
        static_properties=static_properties,
        label_properties=label_properties,
    )


def _parse_relationship_definition(raw: Any) -> RelationshipDefinition:
    section = _ensure_mapping(raw, "relationship")
    static_properties = _parse_property_map(
        section.get("static_properties", {}),
        "relationship.static_properties",
        reserved_keys=REL_RESERVED_PROPERTIES,
    )
    label_properties = _parse_label_map(
        section.get("label_properties", {}),
        "relationship.label_properties",
        reserved_keys=REL_RESERVED_PROPERTIES,
    )
    _ensure_no_property_overlap(static_properties, label_properties, "relationship")
    return RelationshipDefinition(
        type=validate_identifier(_ensure_string(section.get("type"), "relationship.type"), "Relationship type"),
        template_hashes=_parse_template_hashes(
            section.get("template_hashes"), "relationship.template_hashes"
        ),
        source=_parse_relationship_endpoint(section.get("source"), "relationship.source"),
        target=_parse_relationship_endpoint(section.get("target"), "relationship.target"),
        conditions=_parse_conditions(section.get("conditions", []), "relationship.conditions"),
        static_properties=static_properties,
        label_properties=label_properties,
    )


def _parse_relationship_endpoint(raw: Any, path: str) -> RelationshipEndpoint:
    section = _ensure_mapping(raw, path)
    match_static_attributes = _parse_property_map(
        section.get("match_static_attributes", {}),
        f"{path}.match_static_attributes",
        reserved_keys=set(),
    )
    match_label_attributes = _parse_label_map(
        section.get("match_label_attributes", {}),
        f"{path}.match_label_attributes",
        reserved_keys=set(),
    )
    _ensure_no_property_overlap(match_static_attributes, match_label_attributes, path)
    _ensure_required_name(match_static_attributes, match_label_attributes, path)
    return RelationshipEndpoint(
        type=validate_identifier(_ensure_string(section.get("type"), f"{path}.type"), "Node type"),
        match_static_attributes=match_static_attributes,
        match_label_attributes=match_label_attributes,
    )


def _parse_conditions(raw: Any, path: str) -> list[Condition]:
    items = _ensure_list(raw, path)
    conditions: list[Condition] = []
    for index, item in enumerate(items):
        section = _ensure_mapping(item, f"{path}[{index}]")
        conditions.append(
            Condition(
                label=_ensure_string(section.get("label"), f"{path}[{index}].label"),
                equals=str(section.get("equals"))
                if section.get("equals") is not None
                else _raise_missing(f"{path}[{index}].equals"),
            )
        )
    return conditions


def _parse_template_hashes(raw: Any, path: str) -> list[str]:
    items = _ensure_list(raw, path)
    hashes = [_ensure_string(item, f"{path}[]") for item in items]
    if not hashes:
        raise ConfigError(f"{path} must contain at least one value.")
    return hashes


def _parse_headers(raw: Any, path: str) -> dict[str, str]:
    section = _ensure_mapping(raw, path)
    return {str(key): _ensure_string(value, f"{path}.{key}") for key, value in section.items()}


def _parse_property_map(
    raw: Any,
    path: str,
    reserved_keys: set[str],
) -> dict[str, PropertyValue]:
    section = _ensure_mapping(raw, path)
    parsed: dict[str, PropertyValue] = {}
    for key, value in section.items():
        parsed_key = validate_identifier(str(key), "Property name")
        if parsed_key in reserved_keys:
            raise ConfigError(f"{path}.{parsed_key} is reserved and managed automatically.")
        parsed[parsed_key] = _ensure_property_value(value, f"{path}.{parsed_key}")
    return parsed


def _parse_label_map(
    raw: Any,
    path: str,
    reserved_keys: set[str],
) -> dict[str, str]:
    section = _ensure_mapping(raw, path)
    parsed: dict[str, str] = {}
    for key, value in section.items():
        parsed_key = validate_identifier(str(key), "Property name")
        if parsed_key in reserved_keys:
            raise ConfigError(f"{path}.{parsed_key} is reserved and managed automatically.")
        parsed[parsed_key] = _ensure_string(value, f"{path}.{parsed_key}")
    return parsed


def _ensure_required_name(
    static_properties: dict[str, PropertyValue],
    label_properties: dict[str, str],
    path: str,
) -> None:
    if "name" not in static_properties and "name" not in label_properties:
        raise ConfigError(f"{path} must define the required property 'name'.")


def _ensure_no_property_overlap(
    static_properties: dict[str, PropertyValue],
    label_properties: dict[str, str],
    path: str,
) -> None:
    overlaps = sorted(set(static_properties) & set(label_properties))
    if overlaps:
        names = ", ".join(overlaps)
        raise ConfigError(
            f"{path} defines duplicated keys in static_properties and label_properties: {names}."
        )


def _validate_unique_job_names(jobs: list[QueryJob]) -> None:
    names = [job.name for job in jobs]
    if len(names) != len(set(names)):
        raise ConfigError("Job names must be unique.")


def _parse_neo4j_uri(raw: Any) -> str:
    uri = _ensure_string(raw, "neo4j.uri")
    parsed = urlparse(uri)
    allowed_schemes = {"bolt", "bolt+s", "bolt+ssc", "neo4j", "neo4j+s", "neo4j+ssc"}
    if parsed.scheme not in allowed_schemes:
        raise ConfigError(
            "neo4j.uri must use one of the supported Neo4j Bolt schemes: "
            "bolt, bolt+s, bolt+ssc, neo4j, neo4j+s or neo4j+ssc."
        )
    if not parsed.hostname:
        raise ConfigError("neo4j.uri must include a host.")
    if parsed.path not in ("", "/"):
        raise ConfigError("neo4j.uri must not include a path. Use the database field instead.")
    return uri


def _ensure_mapping(raw: Any, path: str) -> dict[str, Any]:
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} must be a mapping.")
    return raw


def _ensure_list(raw: Any, path: str) -> list[Any]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError(f"{path} must be a list.")
    return raw


def _ensure_string(raw: Any, path: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ConfigError(f"{path} must be a non-empty string.")
    return raw.strip()


def _ensure_bool(raw: Any, path: str) -> bool:
    if not isinstance(raw, bool):
        raise ConfigError(f"{path} must be a boolean.")
    return raw


def _ensure_positive_int(raw: Any, path: str) -> int:
    if not isinstance(raw, int) or isinstance(raw, bool) or raw <= 0:
        raise ConfigError(f"{path} must be a positive integer.")
    return raw


def _ensure_positive_float(raw: Any, path: str) -> float:
    if not isinstance(raw, (int, float)) or isinstance(raw, bool) or raw <= 0:
        raise ConfigError(f"{path} must be a positive number.")
    return float(raw)


def _ensure_property_value(raw: Any, path: str) -> PropertyValue:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, (str, int, float)):
        return raw
    if isinstance(raw, list):
        values: list[ScalarValue] = []
        for index, item in enumerate(raw):
            if isinstance(item, bool):
                values.append(item)
                continue
            if not isinstance(item, (str, int, float)):
                raise ConfigError(f"{path}[{index}] must be a string, number or boolean.")
            values.append(item)
        return values
    raise ConfigError(f"{path} must be a string, number, boolean or list of scalar values.")


def _raise_missing(path: str) -> None:
    raise ConfigError(f"{path} is required.")
