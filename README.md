# ePy Dynamo

Autodesk I/O bridge of the ePy suite. It moves data between Revit, Dynamo,
Civil 3D and the suite; it holds no domain logic.

- **Revit side.** Exports the configured 3D views of a Revit model to DWG
  through Dynamo, from one `pipeline.epyson` document (executable, export
  setup, views and their categories, shared coordinates).
- **Civil 3D transport.** Builds the TIN surfaces from the exported views and
  samples sections, for the road workflow. Road geometry itself (alignments,
  profiles, sections, an axis proposed from a paved footprint) is owned by
  `epy_highways`; this package only hands data over.
- **Verification.** Checks the prerequisites (executables, graphs, runners)
  before a run and the outputs after it.

## Use

```bash
epy_dynamo
epy_dynamo --run path/to/pipeline.epyson --stage all
epy_dynamo --verify path/to/pipeline.epyson
epy_dynamo --register
epy_dynamo --unregister
```

The window edits the `pipeline.epyson` document, lists the prerequisites,
launches the orchestrator and streams its log.

## Extension point: Revit to IFC

The export of a Revit model to IFC is not implemented yet. It needs an export
matrix (IFC version, view definition, geometry settings, property sets)
scored against the suite's own readers, so the choice is measured, not
assumed. When it lands it extends `RevitConfig` (the export setup and the
list of exported formats) and the runner in `epy_dynamo._core._pipeline`;
the IFC itself is read and written only through `epy_ifc`.

## Suite

Registers in ePy Studio with `register: "none"` (it claims no file types) and
uses the standard header, step guide and themes of `epy_export`.
