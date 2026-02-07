from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from virtue_ai.storage import InMemoryStore


class JsonPersistence:
    def __init__(self, file_path: str = "data/virtue_store.json") -> None:
        self.path = Path(file_path)

    def load(self, store: InMemoryStore) -> bool:
        if not self.path.exists():
            return False
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        store.load_serializable(payload)
        return True

    def save(self, store: InMemoryStore) -> None:
        payload: Any = store.to_serializable()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
