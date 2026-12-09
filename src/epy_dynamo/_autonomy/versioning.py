"""Versionado de las revisiones del proyecto con ``epy_kepygit`` y empaquetado ``.zepy``.

Cada etapa entregada y cada integración de una edición del usuario se guarda
como una version mas del documento ``etapas/<etapa>.json`` en el
``proyecto.kepy`` (historial trazable con diff). El empaquetado final produce un
``.zepy`` (ZIP con ``zepy.json``) que incluye el ``proyecto.kepy`` y **siempre**
los archivos de referencia que originaron el proyecto.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from epy_kepygit import KepyGit

__all__ = ["FORMAT_VERSION", "MANIFEST", "ProjectVersions"]

FORMAT_VERSION = 1
MANIFEST = "zepy.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProjectVersions:
    """Historial de revisiones del proyecto sobre su propio ``proyecto.kepy``."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.kepy = self.root / "proyecto.kepy"
        self.kepy.parent.mkdir(parents=True, exist_ok=True)
        self.git = KepyGit(self.kepy)

    def snapshot(self, stage: str, files: list[str]) -> dict:
        """Registra una version de la etapa: manifiesto de hashes de sus archivos."""
        record = {
            "stage": stage,
            "created_at": _now(),
            "files": {
                str(Path(path)): _sha256(Path(path))
                for path in files
                if Path(path).exists()
            },
        }
        text = json.dumps(record, indent=1, ensure_ascii=False)
        version = self.git.commit(f"etapas/{stage}.json", text)
        return {"stage": stage, "version": version.version,
                "sha256": version.sha256}

    def history(self, stage: str) -> list[dict]:
        """Lista las versiones registradas de una etapa."""
        return [
            {"version": version.version, "sha256": version.sha256,
             "created_at": version.created_at}
            for version in self.git.versions(f"etapas/{stage}.json")
        ]

    def diff(self, stage: str, before: int, after: int) -> str:
        """Diff unificado entre dos versiones de la etapa."""
        return self.git.diff(f"etapas/{stage}.json", before, after)

    def pack_zepy(self, target: str | Path, references: list[str]) -> Path:
        """Empaqueta ``proyecto.kepy`` + referencias de origen en un ``.zepy``."""
        destination = Path(target)
        destination.parent.mkdir(parents=True, exist_ok=True)
        reference_files = [Path(item) for item in references
                           if Path(item).exists()]
        payload = [self.kepy] + reference_files
        manifest = {
            "format": "zepy",
            "format_version": FORMAT_VERSION,
            "project": self.root.name,
            "created_at": _now(),
            "files": {path.name: _sha256(path) for path in payload},
        }
        with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr(MANIFEST,
                            json.dumps(manifest, indent=1, ensure_ascii=False))
            bundle.write(self.kepy, "proyecto.kepy")
            for path in reference_files:
                bundle.write(path, f"referencias/{path.name}")
        return destination
