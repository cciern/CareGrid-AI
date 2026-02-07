from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Optional

from virtue_ai.storage import InMemoryStore


@dataclass
class DatabricksConfig:
    server_hostname: Optional[str] = None
    http_path: Optional[str] = None
    access_token: Optional[str] = None
    catalog: Optional[str] = None
    schema: Optional[str] = None

    @classmethod
    def from_env(cls) -> "DatabricksConfig":
        return cls(
            server_hostname=os.getenv("DATABRICKS_SERVER_HOSTNAME"),
            http_path=os.getenv("DATABRICKS_HTTP_PATH"),
            access_token=os.getenv("DATABRICKS_TOKEN"),
            catalog=os.getenv("DATABRICKS_CATALOG"),
            schema=os.getenv("DATABRICKS_SCHEMA"),
        )

    def is_configured(self) -> bool:
        return bool(self.server_hostname and self.http_path and self.access_token)


class DatabricksAdapter:
    """Databricks-first adapter with local JSON fallback snapshots for hackathon development."""

    def __init__(self, config: Optional[DatabricksConfig] = None) -> None:
        self.config = config or DatabricksConfig.from_env()

    def health(self) -> Dict[str, object]:
        return {
            "configured": self.config.is_configured(),
            "server_hostname": self.config.server_hostname,
            "http_path_set": bool(self.config.http_path),
            "token_set": bool(self.config.access_token),
            "catalog": self.config.catalog,
            "schema": self.config.schema,
        }

    def sync_store(self, store: InMemoryStore) -> Dict[str, object]:
        snapshot = store.to_serializable()
        timestamp = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        out_file = Path("data/databricks_sync") / f"sync_{timestamp}.json"
        out_file.parent.mkdir(parents=True, exist_ok=True)
        out_file.write_text(__import__("json").dumps(snapshot, indent=2), encoding="utf-8")

        if not self.config.is_configured():
            return {
                "status": "local_snapshot_only",
                "reason": "Databricks credentials not configured",
                "snapshot_path": str(out_file),
                "counts": {
                    "raw_records": len(store.raw_records),
                    "claims": len(store.claims),
                    "verifications": len(store.verifications),
                    "readiness_profiles": len(store.readiness_profiles),
                },
            }

        try:
            from databricks import sql as databricks_sql  # type: ignore

            connection = databricks_sql.connect(
                server_hostname=self.config.server_hostname,
                http_path=self.config.http_path,
                access_token=self.config.access_token,
            )
            cursor = connection.cursor()
            cursor.execute("SELECT current_user()")
            current_user = cursor.fetchone()[0]
            cursor.close()
            connection.close()

            return {
                "status": "connected",
                "databricks_user": current_user,
                "snapshot_path": str(out_file),
                "counts": {
                    "raw_records": len(store.raw_records),
                    "claims": len(store.claims),
                    "verifications": len(store.verifications),
                    "readiness_profiles": len(store.readiness_profiles),
                },
                "note": "Connection validated; table materialization can be executed in Databricks jobs/notebooks.",
            }
        except Exception as exc:
            return {
                "status": "connection_failed",
                "error": str(exc),
                "snapshot_path": str(out_file),
            }
