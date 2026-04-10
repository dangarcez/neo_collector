from __future__ import annotations

import argparse
import logging
import sys

from .config import load_config
from .engine import CollectorEngine
from .errors import ConfigError, Neo4jError, PrometheusError
from .neo4j_bolt import Neo4jBoltClient
from .prometheus import PrometheusClient
from .service import CollectorService


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="neo-collectors",
        description="Collect Prometheus query results and materialize them into Neo4j.",
    )
    parser.add_argument(
        "--config",
        default="config.yml",
        help="Path to the YAML configuration file.",
    )
    parser.add_argument(
        "--job",
        action="append",
        dest="jobs",
        help="Restrict execution to a job name. Repeat the flag to select multiple jobs.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run each selected job once and exit.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Resolve records and generate Cypher without sending writes to Neo4j.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        config = load_config(args.config)
        selected_jobs = _select_jobs(config.jobs, args.jobs)
        graph_client = Neo4jBoltClient(config.neo4j)
        engine = CollectorEngine(
            prometheus_client=PrometheusClient(config.prometheus),
            graph_client=graph_client,
            dry_run=args.dry_run or config.runtime.dry_run,
        )
        service = CollectorService(config, engine)

        if args.once:
            service.run_once(selected_jobs)
        else:
            service.run_forever(selected_jobs)
        return 0
    except (ConfigError, PrometheusError, Neo4jError) as exc:
        logging.getLogger(__name__).error("%s", exc)
        return 1
    except KeyboardInterrupt:
        logging.getLogger(__name__).info("Execution interrupted by user.")
        return 130
    finally:
        graph_client = locals().get("graph_client")
        if graph_client is not None:
            graph_client.close()


def _select_jobs(all_jobs: list, selected_names: list[str] | None) -> list:
    if not selected_names:
        return all_jobs

    selected = [job for job in all_jobs if job.name in set(selected_names)]
    if not selected:
        raise ConfigError("None of the requested job names exist in the configuration.")
    return selected


if __name__ == "__main__":
    sys.exit(main())
