"""Registre d'audit infalsifiable (chaîne d'empreintes SHA-256), sans aucune donnée audio.

Chaque entrée contient l'empreinte de la précédente : modifier, insérer ou supprimer une entrée au
milieu du registre est détecté par :meth:`AuditLog.verify`. Utile pour démontrer à un partenaire ou
à l'autorité de protection des données (HAPDP) quand l'anonymisation était active, quelles voix de
personnes réelles ont été ajoutées et avec quel consentement.
"""

from __future__ import annotations

import csv
import hashlib
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

GENESIS = "0" * 64


@dataclass
class VerifyResult:
    ok: bool
    entries: int
    first_invalid: int | None = None
    reason: str = ""


def _digest(prev: str, body: dict[str, Any]) -> str:
    canonical = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256((prev + canonical).encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _last_hash(self) -> tuple[str, int]:
        if not self.path.is_file():
            return GENESIS, 0
        last, n = GENESIS, 0
        with self.path.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    last, n = json.loads(line)["hash"], n + 1
        return last, n

    def record(self, event: str, **details: Any) -> dict[str, Any]:
        with self._lock:
            prev, n = self._last_hash()
            body = {"seq": n + 1, "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "event": event, "details": details}
            entry = {**body, "prev": prev, "hash": _digest(prev, body)}
            with self.path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
            return entry

    def entries(self) -> list[dict[str, Any]]:
        if not self.path.is_file():
            return []
        with self.path.open(encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]

    def verify(self) -> VerifyResult:
        prev = GENESIS
        entries = self.entries()
        for i, e in enumerate(entries, 1):
            body = {k: e[k] for k in ("seq", "time", "event", "details")}
            if e.get("prev") != prev or e.get("seq") != i:
                return VerifyResult(False, len(entries), i, "chaînage rompu (entrée supprimée ou insérée)")
            if _digest(prev, body) != e.get("hash"):
                return VerifyResult(False, len(entries), i, "contenu modifié")
            prev = e["hash"]
        return VerifyResult(True, len(entries))

    def export_csv(self, out: Path) -> Path:
        with Path(out).open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["seq", "date", "évènement", "détails", "empreinte"])
            for e in self.entries():
                w.writerow([e["seq"], e["time"], e["event"], json.dumps(e["details"], ensure_ascii=False), e["hash"]])
        return Path(out)
