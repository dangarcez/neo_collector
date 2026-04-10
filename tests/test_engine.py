from __future__ import annotations

import unittest

from neo_collectors.config import (
    NodeDefinition,
    QueryJob,
    RelationshipDefinition,
    RelationshipEndpoint,
)
from neo_collectors.engine import CollectorEngine
from neo_collectors.prometheus import MetricSample


class FakePrometheusClient:
    def __init__(self, samples: list[MetricSample]) -> None:
        self.samples = samples

    def query_instant(self, query: str) -> list[MetricSample]:
        return self.samples


class FakeGraphClient:
    def __init__(self) -> None:
        self.calls: list[tuple[list, bool]] = []

    def execute(self, statements, dry_run: bool = False) -> None:
        self.calls.append((list(statements), dry_run))


class CollectorEngineTests(unittest.TestCase):
    def test_engine_materializes_deduplicated_nodes_and_relationships(self) -> None:
        job = QueryJob(
            name="prometheus_targets",
            query="up",
            interval_seconds=30,
            nodes=[
                NodeDefinition(
                    type="PrometheusJob",
                    template_hashes=["job-v1"],
                    label_properties={
                        "name": "job",
                        "job": "job",
                    },
                ),
                NodeDefinition(
                    type="PrometheusTarget",
                    template_hashes=["target-v1"],
                    static_properties={"kind": "scrape_target"},
                    label_properties={
                        "name": "instance",
                        "instance": "instance",
                        "status": "__value__",
                    },
                ),
            ],
            relationships=[
                RelationshipDefinition(
                    type="SCRAPES",
                    template_hashes=["scrapes-v1"],
                    source=RelationshipEndpoint(
                        type="PrometheusJob",
                        match_label_attributes={"name": "job"},
                    ),
                    target=RelationshipEndpoint(
                        type="PrometheusTarget",
                        match_label_attributes={"name": "instance"},
                    ),
                )
            ],
        )
        samples = [
            MetricSample(
                labels={"job": "prometheus", "instance": "prometheus:9090"},
                value=1.0,
                timestamp=1710000000.0,
            ),
            MetricSample(
                labels={"job": "prometheus", "instance": "prometheus:9090"},
                value=1.0,
                timestamp=1710000001.0,
            ),
        ]
        graph_client = FakeGraphClient()
        engine = CollectorEngine(
            prometheus_client=FakePrometheusClient(samples),
            graph_client=graph_client,
        )

        summary = engine.execute_job(job)

        self.assertEqual(summary.sample_count, 2)
        self.assertEqual(summary.node_count, 2)
        self.assertEqual(summary.relationship_count, 1)
        self.assertEqual(summary.statement_count, 3)
        self.assertEqual(len(graph_client.calls), 1)

        statements, dry_run = graph_client.calls[0]
        self.assertFalse(dry_run)
        self.assertEqual(len(statements), 3)

        node_queries = [statement for statement in statements if "MERGE (n:Entity:" in statement.query]
        rel_queries = [statement for statement in statements if "MERGE (source)-[r:" in statement.query]

        self.assertEqual(len(node_queries), 2)
        self.assertEqual(len(rel_queries), 1)
        self.assertEqual(rel_queries[0].parameters["source_name"], "prometheus")
        self.assertEqual(rel_queries[0].parameters["target_name"], "prometheus:9090")

        target_statement = next(
            statement
            for statement in node_queries
            if statement.parameters["name"] == "prometheus:9090"
        )
        self.assertEqual(target_statement.parameters["properties"]["status"], 1.0)
        self.assertEqual(target_statement.parameters["properties"]["kind"], "scrape_target")
