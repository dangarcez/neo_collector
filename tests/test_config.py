from __future__ import annotations

import os
import tempfile
import textwrap
import unittest
from pathlib import Path

from neo_collectors.config import load_config
from neo_collectors.errors import ConfigError


class LoadConfigTests(unittest.TestCase):
    def test_load_config_resolves_env_and_defaults(self) -> None:
        os.environ["NEO4J_PASSWORD"] = "super-secret"
        path = self._write_config(
            """
            prometheus:
              base_url: ${PROMETHEUS_URL:http://prometheus:9090}

            neo4j:
              uri: bolt://neo4j:7687
              database: neo4j
              username: neo4j
              password_env: NEO4J_PASSWORD

            runtime:
              default_interval_seconds: 45

            jobs:
              - name: scrape_targets
                query: up
                nodes:
                  - type: Target
                    template_hashes:
                      - target-v1
                    static_properties:
                      kind: scrape_target
                    label_properties:
                      name: instance
            """
        )
        self.addCleanup(path.unlink)

        config = load_config(path)

        self.assertEqual(config.prometheus.base_url, "http://prometheus:9090")
        self.assertEqual(config.neo4j.password, "super-secret")
        self.assertEqual(config.neo4j.uri, "bolt://neo4j:7687")
        self.assertEqual(config.runtime.default_interval_seconds, 45)
        self.assertEqual(config.jobs[0].interval_seconds, 45)
        self.assertEqual(config.jobs[0].nodes[0].label_properties["name"], "instance")

    def test_missing_name_property_is_rejected(self) -> None:
        path = self._write_config(
            """
            prometheus:
              base_url: http://prometheus:9090

            neo4j:
              uri: bolt://neo4j:7687
              database: neo4j

            jobs:
              - name: invalid_job
                query: up
                nodes:
                  - type: Target
                    template_hashes:
                      - target-v1
                    static_properties:
                      kind: scrape_target
            """
        )
        self.addCleanup(path.unlink)

        with self.assertRaises(ConfigError):
            load_config(path)

    def _write_config(self, content: str) -> Path:
        handle = tempfile.NamedTemporaryFile("w", delete=False, suffix=".yml")
        handle.write(textwrap.dedent(content))
        handle.flush()
        handle.close()
        return Path(handle.name)
