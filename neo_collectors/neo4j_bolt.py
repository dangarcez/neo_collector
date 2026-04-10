from __future__ import annotations

import logging
from typing import Iterable

from .config import Neo4jConfig
from .cypher import CypherStatement
from .errors import Neo4jError

try:
    from neo4j import GraphDatabase
    from neo4j.exceptions import Neo4jError as DriverNeo4jError
except ImportError:  # pragma: no cover - exercised through runtime guard.
    GraphDatabase = None
    DriverNeo4jError = Exception


class Neo4jBoltClient:
    def __init__(self, config: Neo4jConfig) -> None:
        self.config = config
        self.logger = logging.getLogger(__name__)

        if GraphDatabase is None:
            raise Neo4jError(
                "The 'neo4j' package is required for Bolt connections. Install dependencies with "
                "'pip install -e .' or 'pip install neo4j'."
            )

        auth = None
        if config.username and config.password:
            auth = (config.username, config.password)

        try:
            self.driver = GraphDatabase.driver(
                config.uri,
                auth=auth,
                connection_timeout=float(config.timeout_seconds),
            )
            if config.verify_connectivity:
                self.driver.verify_connectivity()
        except DriverNeo4jError as exc:
            raise Neo4jError(f"Neo4j Bolt connection failed: {exc}") from exc
        except Exception as exc:
            raise Neo4jError(f"Neo4j Bolt connection failed: {exc}") from exc

    def execute(self, statements: Iterable[CypherStatement], dry_run: bool = False) -> None:
        prepared = list(statements)
        if not prepared:
            return
        if dry_run:
            self.logger.info("Dry-run enabled. Skipping %s Neo4j statements.", len(prepared))
            for statement in prepared:
                self.logger.debug("Cypher:\n%s\nParameters: %s", statement.query, statement.parameters)
            return

        try:
            with self.driver.session(database=self.config.database) as session:
                session.execute_write(self._run_statements, prepared)
        except DriverNeo4jError as exc:
            raise Neo4jError(f"Neo4j Bolt execution failed: {exc}") from exc
        except Exception as exc:
            raise Neo4jError(f"Neo4j Bolt execution failed: {exc}") from exc

    def close(self) -> None:
        self.driver.close()

    @staticmethod
    def _run_statements(tx, statements: list[CypherStatement]) -> None:
        for statement in statements:
            tx.run(statement.query, **statement.parameters).consume()
