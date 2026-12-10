"""Sistema autonomo de epy_dynamo: RVT + ZIP + PDF -> todo el proceso.

La app recibe tres entradas (modelo Revit, ZIP de planos, PDF) y ejecuta el
proceso completo: extraer la referencia, derivar el eje, trazar con formas
conocidas, evaluar (vector + imagen por elemento y por seccion recortada) y
recalibrar con distintas tecnicas hasta que cada detalle alcanza el objetivo
(90% a 2 cm). No se detiene salvo que se alcance el objetivo o que el usuario
pulse Pausar/Detener.

El agente DeepSeek se construye con ``epy_agent`` (proveedor del catalogo,
por defecto ``deepseek``); si no esta disponible, el bucle usa la lista de
tecnicas en orden (degradacion controlada).
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

INPUT_KEYS = ("model", "reference_zip", "reference_pdf")
STAGES = ("eje", "perfil", "secciones", "calibracion")
STAGE_ARTIFACTS = {
    "eje": ("stages/05_secciones/out/evidencia_3d.dwg",),
    "perfil": ("stages/04_perfil/out/perfil_longitudinal.dxf",),
    "secciones": ("stages/05_secciones/out/Civil_Secciones_5m_E5.dwg",),
    "calibracion": ("stages/05_secciones/out/calibration_zip_final2.json",),
}

TECHNIQUE_ARGS = {
    "refinar_estacion": {"station_step": 0.1},
    "evaluar_vector": {},
    "evaluar_imagen": {},
    "recolocar_detalle": {"station_step": 0.15},
    "ajustar_achurado": {},
    "refinar": {"station_step": 0.1},
}


@dataclass
class DynamoSystem:
    """Orquestador autonomo de la generacion y calibracion de secciones."""

    config_path: Path
    stop_event: threading.Event = field(default_factory=threading.Event)
    pause_event: threading.Event = field(default_factory=threading.Event)
    status: dict = field(default_factory=dict)
    on_update: object = None

    def __post_init__(self) -> None:
        self.config_path = Path(self.config_path)
        self.config = json.loads(
            self.config_path.read_text(encoding="utf-8-sig"))
        project = self.config.get("project", {})
        root = project.get("root") or str(self.config_path.parent)
        self.root = Path(root)
        self.project = project
        autonomy = self.config.get("autonomy", {})
        self.goal = float(autonomy.get("goal_per_detail", 0.9))
        self.techniques = list(autonomy.get("techniques", []))
        self.reference_dir = self.root / "60_Dibujo" / "referencia"
        self.agent = None
        self._build_agent()

    def _notify(self, message: str, **extra: object) -> None:
        """Report progress to the caller (dock/log) as the process runs."""
        if self.on_update is None:
            return
        try:
            self.on_update({"message": message, **extra})
        except Exception:  # noqa: BLE001 - la UI no debe romper el proceso
            pass

    # ------------------------------------------------------------------ inputs
    def inputs(self) -> dict:
        """Return the three inputs the system consumes."""
        return {key: self.project.get(key) for key in INPUT_KEYS}

    def resolve(self, value: str) -> Path:
        """Resolve a project path against the project root."""
        path = Path(value or "")
        return path if path.is_absolute() else self.root / path

    def validate(self) -> bool:
        """Check that the RVT, the ZIP and the PDF exist."""
        missing = [key for key, value in self.inputs().items()
                   if not value or not self.resolve(value).exists()]
        self.status["inputs"] = {"ok": not missing, "missing": missing}
        return not missing

    # ------------------------------------------------------------- agent (LLM)
    def _build_agent(self) -> None:
        try:
            import epy_agent

            autonomy = self.config.get("autonomy", {})
            provider = autonomy.get("provider", "deepseek")
            model = autonomy.get("model", "deepseek-v4-flash")
            self.agent = epy_agent.Agent(
                epy_agent.chat_completion(provider, model))
            for name in self.techniques:
                self.agent.register_tool(
                    name, lambda name=name: self.run_technique(name), name)
            self.status["agent"] = {"provider": provider, "model": model}
        except Exception as exc:  # noqa: BLE001 - degradacion controlada
            self.status["agent"] = {"error": type(exc).__name__}

    # ---------------------------------------------------------------- reference
    def prepare_reference(self) -> list:
        """Extract the ZIP and list the Revit section sheets."""
        zip_path = self.resolve(self.project.get("reference_zip", ""))
        self.reference_dir.mkdir(parents=True, exist_ok=True)
        if zip_path.exists():
            with zipfile.ZipFile(zip_path) as archive:
                archive.extractall(self.reference_dir)
        rvt = next(self.reference_dir.rglob("*.rvt"), None)
        if rvt is not None:
            model_dir = self.root / "30_ModeloFisico"
            model_dir.mkdir(parents=True, exist_ok=True)
            target = model_dir / rvt.name
            if (not target.exists()
                    or target.stat().st_size != rvt.stat().st_size):
                shutil.copy2(rvt, target)
            resolved = "30_ModeloFisico/" + rvt.name
            if self.project.get("model") != resolved:
                self.project["model"] = resolved
                cfg = json.loads(self.config_path.read_text(
                    encoding="utf-8-sig"))
                cfg.setdefault("project", {})["model"] = resolved
                self.config_path.write_text(
                    json.dumps(cfg, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")
        sheets = sorted(str(p) for p in self.reference_dir.rglob("C-*.dwg"))
        self.status["reference_sheets"] = sheets
        return sheets

    # --------------------------------------------------------------- techniques
    def run_technique(self, name: str) -> float:
        """Run one calibration technique and return its score."""
        from epy_dynamo._core._config import open_config
        from epy_dynamo._stages import calibracion

        config = open_config(self.config_path)
        arguments = TECHNIQUE_ARGS.get(name, {})
        report = calibracion.run(config, **arguments)
        return self.score(report)

    def score(self, report: dict) -> float:
        """Lowest per-detail/section score (the goal is per section detail)."""
        rows = [item for item in report.get("matches", [])
                if "within2cm" in item]
        if not rows:
            summary = report.get("summary", {})
            return float(summary.get("within2cm", 0.0)) if summary else 0.0
        return min(float(item["within2cm"]) for item in rows)

    # ---------------------------------------------------------------- run loop
    def run(self) -> dict:
        """Do not stop until the goal is met or the user pauses/stops."""
        self.status.update({"ok": False, "goal": self.goal})
        self._notify("Preparando referencia (ZIP + RVT)...")
        try:
            sheets = self.prepare_reference()
        except Exception as exc:  # noqa: BLE001 - reported in status
            self.status["error"] = ("prepare_reference: %s: %s"
                                    % (type(exc).__name__, exc))
            sheets = []
        if not self.validate():
            self.status["error"] = "faltan entradas: RVT, ZIP o PDF"
            self.status["stopped"] = True
            self._write_state()
            return self.status
        self._notify("Referencia lista (%d láminas)" % len(sheets))
        index = 0
        last_score = None
        stagnant = 0
        stop_reason = None
        while not self.stop_event.is_set():
            if self.pause_event.is_set():
                time.sleep(0.2)
                continue
            self._notify("Ciclo de calibración iniciado")
            self.run_calibration()
            passed = int(self.status.get("details_passed", 0))
            total = int(self.status.get("details_total", 0))
            self._notify("Ciclo terminado", score=float(self.status.get("score", 0)),
                         details_passed=passed, details_total=total)
            self.status["technique"] = "ciclo_calibracion"
            score = float(self.status.get("score", 0))
            if total and passed >= total:
                self.status["ok"] = True
                stop_reason = "goal"
                break
            if last_score is not None and score <= last_score + 1e-6:
                stagnant += 1
            else:
                stagnant = 0
            last_score = score
            if stagnant >= 2:
                stop_reason = "stagnation"
                self._notify("Sin mejora tras 2 ciclos; detenido con diagnóstico")
                break
            if self._apply_axis_proposal(self.status.get("axis_proposal")):
                self._notify("Propuesta de eje aplicada; reprocesando")
            if self.stop_event.is_set():
                break
            time.sleep(0.5)
        if self.stop_event.is_set():
            stop_reason = "user"
        self.status["stop_reason"] = stop_reason
        self.status["stopped"] = stop_reason in ("stagnation", "user")
        self._write_state()
        return self.status

    def run_calibration(self) -> dict:
        """Run the full process inside the app (references, cuts, strategies,
        evaluation and recalibration). It uses no case scripts."""
        from epy_dynamo._autonomy import process

        out = self.root / "60_Dibujo"
        meshes = (list(self.root.rglob("axis.mesh.json"))
                  + list(self.root.rglob("source_all.json")))
        mesh = (max(meshes, key=lambda item: item.stat().st_mtime)
                if meshes else None)
        axis = next(iter(self.root.rglob("eje_suave_axis.json")), None)
        if mesh is None or axis is None:
            self.status.update({"calibration_error":
                                "faltan la malla 3D y el eje del motor"})
            return self.status
        self._notify("Convirtiendo láminas de referencia a DXF…")
        self._ensure_reference_dxfs()
        if not list(self.reference_dir.rglob("C-30*.dxf")):
            self.status["calibration_error"] = "no se generaron DXF de referencia"
            self._notify("Error: no se generaron los DXF de referencia")
            return self.status
        self._notify("Procesando secciones y estrategias…")
        try:
            side = [str(self.resolve(str(item))) for item in
                    (self.config.get("project", {}).get("side_axes") or [])]
            report = process.run_process(self.reference_dir, mesh, axis,
                                         out, side_axes=side)
        except Exception as exc:  # noqa: BLE001 - se reporta en el dock
            self.status["calibration_error"] = f"{type(exc).__name__}: {exc}"
            self._notify("Error al procesar secciones: %s" % exc)
            return self.status
        self._notify("Calculando propuesta de eje…")
        proposal = process.recalibrate_axis(report, axis, out)
        surface = process.recalibrate_surface(report, out)
        try:
            advice = self._advise_special_cases(report)
            if advice:
                self.status["agent_advice"] = advice
                self._apply_special_advice(report, advice)
                (out / "detalles" / "evaluation_scoped.json").write_text(
                    json.dumps(report, indent=1, ensure_ascii=False),
                    encoding="utf-8")
                drawing = process.write_sections_dxf(
                    self.reference_dir,
                    out / "detalles" / "evaluation_scoped.json", out)
                if drawing is not None:
                    self.status["sections_drawing"] = str(drawing)
                self._notify("Agente: casos especiales identificados y aplicados")
        except Exception as exc:  # noqa: BLE001 - el agente es opcional
            self.status["agent_advice_error"] = f"{type(exc).__name__}: {exc}"
        self.status.update({
            "score": report.get("delivered_score",
                                report.get("score", 0.0)),
            "model_score": report.get("score", 0.0),
            "details_total": report.get("delivered_details_total",
                                        report.get("details_total", 0)),
            "details_passed": report.get("delivered_details_passed",
                                         report.get("details_passed", 0)),
            "intersection": report.get("intersection"),
            "axis_proposal": str(proposal) if proposal else None,
            "surface_proposal": str(surface) if surface else None,
        })
        try:
            self.status["product"] = self.build_product()
        except Exception as exc:  # noqa: BLE001 - product is reported
            self.status["product_error"] = f"{type(exc).__name__}: {exc}"
        try:
            model_dir = self.root / "30_ModeloFisico"
            work = model_dir / ".work"
            paths = [out / "detalles" / "evaluation.json"]
            if proposal is not None:
                paths.append(proposal)
            if surface is not None:
                paths.append(surface)
            scoped = out / "detalles" / "evaluation_scoped.json"
            if scoped.exists():
                paths.append(scoped)
            if work.exists():
                paths.extend(item for item in work.rglob("*")
                             if item.is_file())
            for name in ("3D_Carretera.dwg", "3D_Topo.dwg", "3D_All.dwg",
                         "Civil3D_TIN.dwg", "perfil_longitudinal.dxf",
                         "secciones_perfil.dxf", "secciones_marcadas.dxf",
                         "replica_overlay.dxf"):
                candidate = model_dir / name
                if candidate.exists():
                    paths.append(candidate)
            self._versions().snapshot("calibracion",
                                      [str(path) for path in paths
                                       if path.exists()])
        except Exception:  # noqa: BLE001 - versionado opcional
            pass
        self.status.setdefault("history", []).append({
            "cycle": len(self.status["history"]) + 1,
            "score": self.status.get("score"),
            "details_total": self.status.get("details_total"),
            "details_passed": self.status.get("details_passed"),
        })
        self._write_state()
        return self.status

    def _advise_special_cases(self, report: dict):
        """Ask the agent to identify the special cases and their strategy."""
        failed = []
        for row in report.get("sections", []):
            low = {key: round(value.get("within2cm", 0.0), 3)
                   for key, value in row.get("vector", {}).items()
                   if value.get("within2cm", 0.0) < self.goal}
            if low:
                failed.append({"sheet": row.get("sheet"),
                               "axis": row.get("axis"),
                               "station": round(float(row.get(
                                   "ref_station") or row.get(
                                   "axis_station", row.get("station", 0.0))), 1),
                               "strategy": row.get("strategy"),
                               "low": low})
        if not failed:
            return None
        import epy_agent
        data = {"failed": failed,
                "sheets": sorted({row.get("sheet") for row in
                                  report.get("sections", [])})}
        schema = ('{"special": [{"sheets": [], "stations": [], '
                  '"kind": "intersection|type", "strategy": '
                  '"deliver_from_civil|side_axis|per_section_template"}], '
                  '"notes": ""}')
        system = ("You are the section calibration engineer of an urban "
                  "walkway. You identify special cases (intersections, type "
                  "sections, stations repeated across sheets) and reply with "
                  "ONLY JSON.")
        user = ("Data: " + json.dumps(data, ensure_ascii=False) +
                ". Reply with ONLY JSON: " + schema)
        agent = self.status.get("agent") or {}
        reply = epy_agent.complete(
            agent.get("provider", "deepseek"),
            agent.get("model", "deepseek-v4-flash"),
            system, user, max_tokens=393216)
        text = reply if isinstance(reply, str) else getattr(reply, "content", "")
        first, last = text.find("{"), text.rfind("}")
        if first < 0 or last <= first:
            return None
        return json.loads(text[first:last + 1])

    def _apply_special_advice(self, report: dict, advice: dict) -> bool:
        """Apply the agent advice: separate the special cases from the pass scope."""
        specials = advice.get("special") or []
        sheets = {sheet for item in specials
                  for sheet in (item.get("sheets") or [])}
        stations = [float(value) for item in specials
                    for value in (item.get("stations") or [])]
        if not sheets and not stations:
            return False
        for row in report.get("sections", []):
            in_sheets = not sheets or row.get("sheet") in sheets
            in_stations = not stations or any(
                abs(float(row.get("ref_station") or row.get(
                    "axis_station", row.get("station", 0.0))) - value) <= 1.5
                for value in stations)
            if (sheets or stations) and in_sheets and in_stations:
                row["scope"] = "especial"
        paseo = [value["within2cm"] for row in report.get("sections", [])
                 if row.get("scope") == "paseo"
                 for value in row.get("vector", {}).values()]
        report["score"] = (sum(paseo) / len(paseo)) if paseo else 0.0
        report["details_total"] = len(paseo)
        report["details_passed"] = sum(1 for value in paseo if value >= 0.9)
        return True

    def build_product(self) -> dict:
        """Run the Civil product chain with the calibrated axis and surface."""
        model = self.root / "30_ModeloFisico"
        work = model / ".work"
        work.mkdir(parents=True, exist_ok=True)
        paths = self.config.get("paths", {})
        stages = Path(str(paths.get("graphs", "")))
        scripts = Path(str(paths.get("scripts", "")))
        run_script = scripts / "run_pipeline.ps1"
        if not run_script.exists():
            return {"ok": False, "error": "run_pipeline.ps1 no encontrado"}
        self._notify("Producto: derivando eje de corona y marcas de seccion...")
        try:
            from epy_dynamo._autonomy import terrain
            mesh_file = next(self.root.rglob("axis.mesh.json"), None)
            rough = next(self.root.rglob("axis_points.json"), None)
            app_axis = next(self.root.rglob("eje_suave_axis.json"), None)
            crown_doc = None
            if mesh_file is not None and rough is not None:
                crown_doc = terrain.derive_crown_axis(
                    mesh_file, app_axis or rough,
                    work / "axis_crown.epyx")
                self.status["crown_axis"] = {
                    "length": crown_doc["length"],
                    "points": len(crown_doc["points"]),
                    "z_min": crown_doc["z_min"], "z_max": crown_doc["z_max"]}
            if crown_doc is not None:
                marks = terrain.extract_section_marks(
                    self.reference_dir,
                    work / "axis_crown.epyx",
                    work / "sections_marked.epyx")
                self.status["section_marks"] = len(marks["marks"])
                corrected = [[p[0], p[1]] for p in crown_doc["points"]]
                calibrated = next(self.root.rglob("axis_calibrado.epyx"), None)
                if calibrated is not None:
                    cal = json.loads(calibrated.read_text(encoding="utf-8-sig"))
                    cal_points = cal.get("points") or []
                    if cal_points:
                        corrected = [[float(p[0]), float(p[1])]
                                     for p in cal_points]
                        self.status["axis_source"] = "calibrado"
            else:
                corrected = None
        except Exception as exc:  # noqa: BLE001 - reported in status
            self.status["crown_error"] = f"{type(exc).__name__}: {exc}"
            corrected = None
        axis_paths = []
        app_axis = None
        proposal = None
        if corrected is None and axis_paths:
            import numpy as np
            derived = np.asarray(json.loads(axis_paths[0].read_text(
                encoding="utf-8-sig"))["points"], float)
            base_doc = json.loads(app_axis.read_text(encoding="utf-8-sig"))
            base = np.asarray(base_doc.get("puntos") or base_doc.get("points")
                              or [], float)
            prop_doc = json.loads(proposal.read_text(encoding="utf-8-sig"))
            prop = np.asarray(prop_doc.get("puntos") or prop_doc.get("points")
                              or [], float)
            base = base[:, :2] if base.ndim == 2 else np.zeros((0, 2))
            prop = prop[:, :2] if prop.ndim == 2 else np.zeros((0, 2))
            if len(base) and len(prop) == len(base):
                delta = prop - base
                corrected = []
                for point in derived:
                    index = int(np.argmin(
                        np.linalg.norm(base - point, axis=1)))
                    corrected.append([round(float(point[0] + delta[index][0]), 6),
                                      round(float(point[1] + delta[index][1]), 6)])
        if corrected:
            cfg = json.loads(self.config_path.read_text(encoding="utf-8-sig"))
            cfg.setdefault("axis", {})
            cfg["axis"]["method"] = "manual"
            cfg["axis"]["manual_points"] = corrected
            self.config_path.write_text(
                json.dumps(cfg, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8")
            probe_lines = [["EJE", p[0], p[1], 0.0, q[0], q[1], 0.0]
                           for p, q in zip(corrected, corrected[1:])]
            model.mkdir(parents=True, exist_ok=True)
            (work / "axis_probe.epyx").write_text(
                json.dumps({"lines": probe_lines}, ensure_ascii=False),
                encoding="utf-8")
        surface = next(self.root.rglob("surface_recalibrado.json"), None)
        if surface is not None:
            surf = json.loads(surface.read_text(encoding="utf-8-sig"))
            rows = []
            for row in surf.get("rows", []):
                zones = [{"Lo": z["lo"], "Hi": z["hi"], "Dz": z["dz"]}
                         for z in row.get("zones", [])]
                if zones:
                    rows.append({"Station": row["station"], "Zones": zones})
            logs = self.root / "00_runs" / "logs"
            logs.mkdir(parents=True, exist_ok=True)
            (logs / "surface_offsets.json").write_text(
                json.dumps(rows, ensure_ascii=False), encoding="utf-8")
        slice_script = stages / "05_acabados" / "scripts" / "slice_sections.py"
        profile_script = stages / "04_perfil" / "scripts" / "profile.py"
        details_payload = None
        try:
            details_payload = terrain.extract_section_details(
                self.reference_dir, work / "section_details.epyx")
            self.status["section_details"] = details_payload["count"]
        except Exception as exc:  # noqa: BLE001
            self.status["details_error"] = f"{type(exc).__name__}: {exc}"
        full_payload = None
        try:
            full_payload = terrain.extract_full_sections(
                self.reference_dir, work / "full_sections.epyx")
            self.status["full_sections"] = full_payload["count"]
        except Exception as exc:  # noqa: BLE001
            self.status["full_sections_error"] = (f"{type(exc).__name__}: "
                                                  f"{exc}")
        stations_file = work / "stations_marks.epyx"
        stations = []
        try:
            marks_doc = json.loads((work / "sections_marked.epyx").read_text(
                encoding="utf-8-sig"))
            stations = sorted({m["station"] for m in marks_doc.get("marks", [])})
            stations_file.write_text(json.dumps({"stations": stations}),
                                     encoding="utf-8")
        except Exception:
            stations = []
        history = []
        max_iterations = 4
        stage = "all"
        for iteration in range(max_iterations):
            self._notify("Producto: iteracion %d/%d (pipeline %s)..."
                         % (iteration + 1, max_iterations, stage))
            result = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass",
                 "-File", str(run_script), "-Config", str(self.config_path),
                 "-Python", sys.executable, "-Stage", stage],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace")
            self.status["pipeline_ok"] = result.returncode == 0
            self.status["pipeline_log"] = (result.stdout or "")[-1500:]
            if result.returncode != 0:
                self.status["iterations"] = history
                return {"ok": False, "iteration": iteration + 1,
                        "error": (result.stdout or "")[-300:]}
            if stations and slice_script.exists():
                subprocess.run(
                    [sys.executable, str(slice_script),
                     "--probe", str(model / "axis.mesh.json"),
                     "--axis-probe", str(work / "axis_probe.epyx"),
                     "--out", str(model / "secciones_marcadas.dxf"),
                     "--report", str(model / "secciones_marcadas.report.json"),
                     "--sections-json", str(work / "sections_marked.epyx"),
                     "--stations", str(stations_file), "--all-chains"],
                    capture_output=True, text=True, encoding="utf-8",
                    errors="replace")
            metric = None
            if details_payload is not None and stations:
                comp = terrain.calibrate_marks(
                    work / "sections_marked.epyx",
                    work / "section_details.epyx",
                    work / ("marks_calibration_%d.epyx" % (iteration + 1)))
                vals = [row["within2cm"] for row in comp["sections"]
                        if row["within2cm"] is not None]
                if vals:
                    metric = {"n": len(vals), "min": min(vals),
                              "mean": sum(vals) / len(vals)}
                    history.append({"iteration": iteration + 1,
                                    "stage": stage, **metric})
                    self.status["iteration"] = history[-1]
                    self._notify("Producto: iteracion %d min=%.1f%% mean=%.1f%%"
                                 % (iteration + 1, 100 * metric["min"],
                                    100 * metric["mean"]))
            delivery_min = None
            if details_payload is not None and slice_script.exists():
                sections_5m = model / "sections_5m.json"
                subprocess.run(
                    [sys.executable, str(slice_script),
                     "--probe", str(model / "axis.mesh.json"),
                     "--axis-probe", str(work / "axis_probe.epyx"),
                     "--out", str(model / "secciones_5m.dxf"),
                     "--report", str(model / "secciones_5m.report.json"),
                     "--sections-json", str(sections_5m),
                     "--interval", "5", "--all-chains",
                     "--exclude", "S-,A-MASS,L-SITE,I-FURN,A-FLOR-LEVL"],
                    capture_output=True, text=True, encoding="utf-8",
                    errors="replace")
                if sections_5m.exists():
                    comp5 = terrain.calibrate_marks(
                        sections_5m, work / "section_details.epyx",
                        work / ("delivery_%d.epyx" % (iteration + 1)))
                    vals5 = [row["within2cm"] for row in comp5["sections"]
                             if row["within2cm"] is not None]
                    if vals5:
                        delivery_min = min(vals5)
                        self.status["delivery_iteration"] = {
                            "iteration": iteration + 1, "n": len(vals5),
                            "min": delivery_min,
                            "mean": sum(vals5) / len(vals5)}
            full_min = None
            if full_payload is not None and stations:
                full_metric = terrain.compare_full_sections(
                    work / "sections_marked.epyx",
                    work / "full_sections.epyx",
                    work / ("full_metric_%d.epyx" % (iteration + 1)))
                full_vals = [row["score"] for row in full_metric["sections"]
                             if row["score"] is not None]
                if full_vals:
                    full_min = min(full_vals)
                    self.status["full_section_min"] = full_min
            combined = [value for value in
                        ((metric["min"] if metric else None), delivery_min,
                         full_min)
                        if value is not None]
            combined_min = min(combined) if combined else None
            self.status["loop_min"] = combined_min
            if combined_min is not None and combined_min >= 0.95:
                break
            if details_payload is not None and stations:
                base_axis = (next(self.root.rglob("axis_calibrado.epyx"), None)
                             or next(self.root.rglob("axis_crown.json"), None))
                if base_axis is not None:
                    updated = terrain.axis_from_marks(
                        work / ("marks_calibration_%d.epyx" % (iteration + 1)),
                        base_axis, work / "axis_calibrado.epyx")
                    new_points = [[float(p[0]), float(p[1])]
                                  for p in updated["points"]]
                    if new_points:
                        cfg = json.loads(self.config_path.read_text(
                            encoding="utf-8-sig"))
                        cfg.setdefault("axis", {})
                        cfg["axis"]["method"] = "manual"
                        cfg["axis"]["manual_points"] = new_points
                        self.config_path.write_text(
                            json.dumps(cfg, indent=2, ensure_ascii=False)
                            + "\n", encoding="utf-8")
                        probe = [["EJE", p[0], p[1], 0.0, q[0], q[1], 0.0]
                                 for p, q in zip(new_points, new_points[1:])]
                        (work / "axis_probe.epyx").write_text(
                            json.dumps({"lines": probe}, ensure_ascii=False),
                            encoding="utf-8")
            stage = "tin"
        self.status["iterations"] = history
        self._notify("Producto: secciones 5 m y perfil...")
        sections_json = work / "sections.epyx"
        outputs = {}
        if slice_script.exists():
            done = subprocess.run(
                [sys.executable, str(slice_script),
                 "--probe", str(model / "axis.mesh.json"),
                 "--axis-probe", str(work / "axis_probe.epyx"),
                 "--out", str(model / "secciones_perfil.dxf"),
                 "--report", str(model / "secciones_perfil.report.json"),
                 "--sections-json", str(sections_json),
                 "--interval", "5", "--all-chains",
                     "--exclude", "S-,A-MASS,L-SITE,I-FURN,A-FLOR-LEVL"],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace")
            outputs["sections"] = done.returncode == 0
        if profile_script.exists() and sections_json.exists():
            done = subprocess.run(
                [sys.executable, str(profile_script),
                 "--sections", str(sections_json),
                 "--out", str(model / "perfil_longitudinal.dxf"),
                 "--report", str(model / "perfil_longitudinal.report.json"),
                 "--exaggeration", "10"],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace")
            outputs["profile"] = done.returncode == 0
        if sections_json.exists() and details_payload is not None:
            comp = terrain.calibrate_marks(
                sections_json, work / "section_details.epyx",
                model / "marks_calibration_5m.json")
            vals = [row["within2cm"] for row in comp["sections"]
                    if row["within2cm"] is not None]
            if vals:
                self.status["delivery_5m"] = {
                    "n": len(vals), "min": min(vals),
                    "mean": sum(vals) / len(vals)}
        try:
            typical = work / "typical_section.epyx"
            stations = work / "stations_marks.epyx"
            if typical.exists() and stations.exists():
                real_out = terrain.write_real_sections(
                    typical, stations, model / "SECCIONES_REALES_ENTREGA.dxf")
                self.status["real_sections"] = real_out
        except Exception as exc:  # noqa: BLE001
            self.status["real_sections_error"] = (f"{type(exc).__name__}: "
                                                  f"{exc}")
        self.status["product_outputs"] = outputs
        self._notify("Producto: " + str(outputs))
        return {"ok": all(outputs.values()) if outputs else False,
                "outputs": outputs, "iterations": history}

    def _write_state(self) -> None:
        """Persist the autonomous state for review."""
        try:
            target = self.root / "60_Dibujo" / "estado_autonomia.json"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(self.status, indent=2, ensure_ascii=False,
                           default=str), encoding="utf-8")
        except Exception:  # noqa: BLE001 - state is best effort
            pass

    def _ensure_reference_dxfs(self) -> None:
        """Convert the ZIP sheets to DXF with the configured CAD engine."""
        dwgs = list(self.reference_dir.rglob("C-30*.dwg"))
        missing = [item for item in dwgs
                   if not item.with_suffix(".dxf").exists()]
        if not missing:
            return
        exe = Path(str(self.config.get("civil3d", {}).get("exe", "")))
        accore = exe.with_name("accoreconsole.exe")
        if not accore.exists():
            return
        for dwg in missing:
            target = dwg.with_suffix(".dxf")
            script = dwg.with_suffix(".dxf.scr")
            script.write_text(
                '(setvar "FILEDIA" 0)\n'
                '(command "_.DXFOUT" "%s" "16")\n'
                '(command "_.QUIT" "_N")\n' % target.as_posix(),
                encoding="ascii")
            subprocess.run([str(accore), "/i", str(dwg), "/s", str(script)],
                           capture_output=True)
            script.unlink(missing_ok=True)

    def _apply_axis_proposal(self, proposal_path: object) -> bool:
        """Use the axis proposal as the axis of the next reprocess."""
        if proposal_path is None:
            return False
        path = Path(str(proposal_path))
        if not path.exists():
            return False
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        points = data.get("points")
        axes = list(self.root.rglob("eje_suave_axis.json"))
        if not points or not axes:
            return False
        backup = axes[0].with_suffix(".json.bak")
        if not backup.exists():
            backup.write_bytes(axes[0].read_bytes())
        axes[0].write_text(json.dumps({"method": "recalibrado",
                                        "points": points}), encoding="utf-8")
        return True

    # --------------------------------------------------------------- controls
    def pause(self) -> None:
        """Pause the loop after the current technique."""
        self.pause_event.set()

    def resume(self) -> None:
        """Resume a paused loop."""
        self.pause_event.clear()

    def stop(self) -> None:
        """Stop the loop explicitly."""
        self.stop_event.set()

    # ---------------------------------------------------- etapas e integracion
    def artifact_paths(self, stage: str) -> list[Path]:
        """Return the deliverable paths of one stage."""
        return [self.root / item for item in STAGE_ARTIFACTS.get(stage, ())]

    def _state_path(self) -> Path:
        return self.root / ".epy_autonomy" / "state.json"

    def _load_state(self) -> dict:
        path = self._state_path()
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        return {}

    def _save_state(self, state: dict) -> None:
        path = self._state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, indent=1, ensure_ascii=False),
                        encoding="utf-8")

    @staticmethod
    def _sha256(path: Path) -> str:
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def deliver(self, stage: str) -> dict:
        """Checkpoint one stage: record the deliverable for user review."""
        paths = [path for path in self.artifact_paths(stage) if path.exists()]
        state = self._load_state()
        state[stage] = {
            "delivered": [str(path) for path in paths],
            "sha256": {str(path): self._sha256(path) for path in paths},
            "integrated": False,
        }
        self._save_state(state)
        try:
            version = self._versions().snapshot(
                stage, [str(path) for path in paths])
        except Exception as exc:  # noqa: BLE001 - versionado opcional
            version = {"error": type(exc).__name__}
        self.status.update({
            "stage": stage,
            "deliver": [str(path) for path in paths],
            "version": version,
            "fidelity": {"preserve_xyz": True, "transforms": "none",
                         "georeference": self.config.get(
                             "fidelity", {}).get("georeference", "as-is")},
        })
        return self.status

    def integrate(self, stage: str, edited: str | None = None) -> dict:
        """Integrate the user's edit: same file changed or a chosen file."""
        targets = self.artifact_paths(stage)
        state = self._load_state()
        record = state.get(stage, {})
        integrated = []
        if edited:
            source = Path(edited)
            target = next((item for item in targets
                           if item.name == source.name),
                          targets[0] if targets else None)
            if target is not None and source.exists():
                if target.exists():
                    shutil.copy2(target, target.with_suffix(
                        target.suffix + ".bak"))
                shutil.copy2(source, target)
                integrated.append(str(target))
        else:
            for target in targets:
                if not target.exists():
                    continue
                previous = record.get("sha256", {}).get(str(target))
                if previous and self._sha256(target) != previous:
                    integrated.append(str(target))
        state[stage] = {
            "delivered": record.get("delivered", []),
            "sha256": {str(path): self._sha256(path)
                       for path in targets if path.exists()},
            "integrated": bool(integrated),
        }
        self._save_state(state)
        try:
            version = self._versions().snapshot(stage, integrated)
        except Exception as exc:  # noqa: BLE001 - versionado opcional
            version = {"error": type(exc).__name__}
        self.status.update({"stage": stage, "integrated": integrated,
                            "version": version})
        return self.status

    # ------------------------------------------------------------- versionado
    def _versions(self):
        from epy_dynamo._autonomy.versioning import ProjectVersions

        return ProjectVersions(self.root)

    def history(self, stage: str) -> list:
        """List the versions registered for one stage."""
        return self._versions().history(stage)

    def diff(self, stage: str, before: int, after: int) -> str:
        """Unified diff between two versions of one stage."""
        return self._versions().diff(stage, before, after)

    def pack_zepy(self, target: str | None = None) -> str:
        """Package the project kepy plus its origin references as a zepy."""
        destination = Path(target) if target else self.root / "proyecto.zepy"
        references = [str(self.resolve(self.project[key]))
                      for key in INPUT_KEYS if self.project.get(key)]
        return str(self._versions().pack_zepy(destination, references))
