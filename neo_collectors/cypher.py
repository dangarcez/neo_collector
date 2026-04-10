from __future__ import annotations

from dataclasses import dataclass, field

from .config import PropertyValue
from .utils import quote_identifier


@dataclass(frozen=True)
class CypherStatement:
    query: str
    parameters: dict[str, object]


@dataclass(frozen=True)
class NodeRecord:
    node_type: str
    name: str
    node_uid: str
    template_hashes: list[str]
    properties: dict[str, PropertyValue] = field(default_factory=dict)


@dataclass(frozen=True)
class RelationshipRecord:
    rel_type: str
    rel_uid: str
    template_hashes: list[str]
    source_type: str
    source_match_attributes: dict[str, PropertyValue]
    target_type: str
    target_match_attributes: dict[str, PropertyValue]
    properties: dict[str, PropertyValue] = field(default_factory=dict)


def build_node_statement(node: NodeRecord, now_iso: str) -> CypherStatement:
    query = "\n".join(
        [
            f"MERGE (n:Entity:{quote_identifier(node.node_type)} {{name: $name}})",
            "ON CREATE SET",
            "  n.node_uid = $node_uid,",
            "  n.origin = 'auto',",
            "  n.created_at = $created_at",
            "SET",
            "  n.template_hashes = $template_hashes,",
            "  n.updated_at = $updated_at,",
            "  n.origin = coalesce(n.origin, 'auto'),",
            "  n.node_uid = coalesce(n.node_uid, $node_uid),",
            "  n.created_at = coalesce(n.created_at, $created_at)",
            "SET n += $properties",
        ]
    )
    parameters = {
        "name": node.name,
        "node_uid": node.node_uid,
        "template_hashes": node.template_hashes,
        "created_at": now_iso,
        "updated_at": now_iso,
        "properties": node.properties,
    }
    return CypherStatement(query=query, parameters=parameters)


def build_relationship_statement(relationship: RelationshipRecord, now_iso: str) -> CypherStatement:
    source_match, source_parameters = _build_node_match(
        "source",
        relationship.source_type,
        relationship.source_match_attributes,
        "source",
    )
    target_match, target_parameters = _build_node_match(
        "target",
        relationship.target_type,
        relationship.target_match_attributes,
        "target",
    )
    query = "\n".join(
        [
            source_match,
            target_match,
            f"MERGE (source)-[r:{quote_identifier(relationship.rel_type)}]->(target)",
            "ON CREATE SET",
            "  r.rel_uid = $rel_uid,",
            "  r.origin = 'auto',",
            "  r.created_at = $created_at",
            "SET",
            "  r.template_hashes = $template_hashes,",
            "  r.updated_at = $updated_at,",
            "  r.origin = coalesce(r.origin, 'auto'),",
            "  r.rel_uid = coalesce(r.rel_uid, $rel_uid),",
            "  r.created_at = coalesce(r.created_at, $created_at)",
            "SET r += $properties",
        ]
    )
    parameters = {
        **source_parameters,
        **target_parameters,
        "rel_uid": relationship.rel_uid,
        "template_hashes": relationship.template_hashes,
        "created_at": now_iso,
        "updated_at": now_iso,
        "properties": relationship.properties,
    }
    return CypherStatement(query=query, parameters=parameters)


def _build_node_match(
    variable_name: str,
    node_type: str,
    attributes: dict[str, PropertyValue],
    prefix: str,
) -> tuple[str, dict[str, PropertyValue]]:
    predicates: list[str] = []
    parameters: dict[str, PropertyValue] = {}
    for key, value in attributes.items():
        parameter_name = f"{prefix}_{key}"
        predicates.append(f"{variable_name}.{key} = ${parameter_name}")
        parameters[parameter_name] = value
    lines = [f"MATCH ({variable_name}:Entity:{quote_identifier(node_type)})"]
    if predicates:
        lines.append(f"WHERE {' AND '.join(predicates)}")
    return "\n".join(lines), parameters
