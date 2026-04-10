from __future__ import annotations

import logging
from dataclasses import dataclass

from .config import (
    Condition,
    NodeDefinition,
    PropertyValue,
    QueryJob,
    RelationshipDefinition,
    RelationshipEndpoint,
)
from .cypher import (
    NodeRecord,
    RelationshipRecord,
    build_node_statement,
    build_relationship_statement,
)
from .errors import ResolutionError
from .prometheus import MetricSample
from .utils import NODE_NAMESPACE, REL_NAMESPACE, stable_uuid, utc_now_iso


@dataclass(frozen=True)
class JobRunSummary:
    job_name: str
    sample_count: int
    node_count: int
    relationship_count: int
    statement_count: int
    skipped_count: int


class CollectorEngine:
    def __init__(
        self,
        prometheus_client,
        graph_client,
        dry_run: bool = False,
        logger: logging.Logger | None = None,
    ) -> None:
        self.prometheus_client = prometheus_client
        self.graph_client = graph_client
        self.dry_run = dry_run
        self.logger = logger or logging.getLogger(__name__)

    def execute_job(self, job: QueryJob) -> JobRunSummary:
        samples = self.prometheus_client.query_instant(job.query)
        nodes: dict[str, NodeRecord] = {}
        relationships: dict[str, RelationshipRecord] = {}
        skipped_count = 0

        for sample in samples:
            fields = sample.resolvable_fields()

            for node_definition in job.nodes:
                if not _conditions_match(node_definition.conditions, fields):
                    continue
                try:
                    node = _resolve_node(node_definition, fields)
                except ResolutionError as exc:
                    skipped_count += 1
                    self.logger.warning(
                        "Skipping node materialization for job '%s': %s", job.name, exc
                    )
                    continue
                nodes[node.node_uid] = node

            for relationship_definition in job.relationships:
                if not _conditions_match(relationship_definition.conditions, fields):
                    continue
                try:
                    relationship = _resolve_relationship(relationship_definition, fields)
                except ResolutionError as exc:
                    skipped_count += 1
                    self.logger.warning(
                        "Skipping relationship materialization for job '%s': %s", job.name, exc
                    )
                    continue
                relationships[relationship.rel_uid] = relationship

        now_iso = utc_now_iso()
        statements = [
            build_node_statement(node, now_iso)
            for node in sorted(nodes.values(), key=lambda item: (item.node_type, item.name))
        ]
        statements.extend(
            build_relationship_statement(relationship, now_iso)
            for relationship in sorted(relationships.values(), key=lambda item: item.rel_uid)
        )
        self.graph_client.execute(statements, dry_run=self.dry_run)

        summary = JobRunSummary(
            job_name=job.name,
            sample_count=len(samples),
            node_count=len(nodes),
            relationship_count=len(relationships),
            statement_count=len(statements),
            skipped_count=skipped_count,
        )
        self.logger.info(
            "Job '%s' processed %s samples and produced %s nodes, %s relationships and %s statements.",
            summary.job_name,
            summary.sample_count,
            summary.node_count,
            summary.relationship_count,
            summary.statement_count,
        )
        return summary


def _conditions_match(
    conditions: list[Condition],
    fields: dict[str, PropertyValue],
) -> bool:
    for condition in conditions:
        if condition.label not in fields:
            return False
        if str(fields[condition.label]) != condition.equals:
            return False
    return True


def _resolve_node(
    definition: NodeDefinition,
    fields: dict[str, PropertyValue],
) -> NodeRecord:
    properties = _resolve_properties(
        definition.static_properties,
        definition.label_properties,
        fields,
    )
    name = _ensure_name(properties, f"node type '{definition.type}'")
    node_uid = stable_uuid(NODE_NAMESPACE, [definition.type, name])
    return NodeRecord(
        node_type=definition.type,
        name=name,
        node_uid=node_uid,
        template_hashes=definition.template_hashes,
        properties=properties,
    )


def _resolve_relationship(
    definition: RelationshipDefinition,
    fields: dict[str, PropertyValue],
) -> RelationshipRecord:
    source_match = _resolve_properties(
        definition.source.match_static_attributes,
        definition.source.match_label_attributes,
        fields,
    )
    target_match = _resolve_properties(
        definition.target.match_static_attributes,
        definition.target.match_label_attributes,
        fields,
    )
    source_name = _ensure_name(source_match, f"relationship source '{definition.source.type}'")
    target_name = _ensure_name(target_match, f"relationship target '{definition.target.type}'")
    rel_uid = stable_uuid(
        REL_NAMESPACE,
        [definition.type, definition.source.type, source_name, definition.target.type, target_name],
    )
    properties = _resolve_properties(
        definition.static_properties,
        definition.label_properties,
        fields,
    )
    return RelationshipRecord(
        rel_type=definition.type,
        rel_uid=rel_uid,
        template_hashes=definition.template_hashes,
        source_type=definition.source.type,
        source_match_attributes=source_match,
        target_type=definition.target.type,
        target_match_attributes=target_match,
        properties=properties,
    )


def _resolve_properties(
    static_properties: dict[str, PropertyValue],
    label_properties: dict[str, str],
    fields: dict[str, PropertyValue],
) -> dict[str, PropertyValue]:
    resolved = dict(static_properties)
    for property_name, label_name in label_properties.items():
        if label_name not in fields:
            raise ResolutionError(f"Field '{label_name}' is missing from the Prometheus sample.")
        resolved[property_name] = fields[label_name]
    return resolved


def _ensure_name(properties: dict[str, PropertyValue], context: str) -> str:
    value = properties.get("name")
    if value is None:
        raise ResolutionError(f"The required name property is missing for {context}.")
    name = str(value).strip()
    if not name:
        raise ResolutionError(f"The required name property is blank for {context}.")
    return name
