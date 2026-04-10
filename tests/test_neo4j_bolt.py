from __future__ import annotations

import unittest
from unittest.mock import patch

from neo_collectors.config import Neo4jConfig
from neo_collectors.cypher import CypherStatement
from neo_collectors.neo4j_bolt import Neo4jBoltClient


class FakeResult:
    def consume(self) -> None:
        return None


class FakeTransaction:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def run(self, query: str, **parameters):
        self.calls.append((query, parameters))
        return FakeResult()


class FakeSession:
    def __init__(self) -> None:
        self.database = None
        self.transaction = FakeTransaction()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        return None

    def execute_write(self, callback, statements):
        return callback(self.transaction, statements)


class FakeDriver:
    def __init__(self) -> None:
        self.verify_connectivity_called = False
        self.session_calls: list[str] = []
        self.closed = False
        self.last_session: FakeSession | None = None

    def verify_connectivity(self) -> None:
        self.verify_connectivity_called = True

    def session(self, *, database: str):
        self.session_calls.append(database)
        self.last_session = FakeSession()
        return self.last_session

    def close(self) -> None:
        self.closed = True


class FakeGraphDatabase:
    def __init__(self, driver: FakeDriver) -> None:
        self.driver_instance = driver
        self.calls: list[dict] = []

    def driver(self, uri: str, auth=None, connection_timeout: float = 30.0):
        self.calls.append(
            {
                "uri": uri,
                "auth": auth,
                "connection_timeout": connection_timeout,
            }
        )
        return self.driver_instance


class Neo4jBoltClientTests(unittest.TestCase):
    def test_execute_uses_driver_and_session_write_transaction(self) -> None:
        driver = FakeDriver()
        graph_database = FakeGraphDatabase(driver)

        with patch("neo_collectors.neo4j_bolt.GraphDatabase", graph_database):
            client = Neo4jBoltClient(
                Neo4jConfig(
                    uri="bolt://neo4j:7687",
                    database="neo4j",
                    username="neo4j",
                    password="secret",
                )
            )
            client.execute([CypherStatement(query="RETURN $value", parameters={"value": 1})])
            client.close()

        self.assertEqual(
            graph_database.calls,
            [
                {
                    "uri": "bolt://neo4j:7687",
                    "auth": ("neo4j", "secret"),
                    "connection_timeout": 30.0,
                }
            ],
        )
        self.assertTrue(driver.verify_connectivity_called)
        self.assertEqual(driver.session_calls, ["neo4j"])
        self.assertEqual(driver.last_session.transaction.calls, [("RETURN $value", {"value": 1})])
        self.assertTrue(driver.closed)
