# Python node of revit_export_ifc.dyn (CPython3 engine, Dynamo for Revit).
# The launcher writes a JSON job file and names it in EPY_DYNAMO_JOB; this node
# uses the model the journal already opened, calls Document.Export with IFCExportOptions and writes the
# outcome next to the job. Nothing here is specific to one project.
import json
import os
import traceback

import clr

clr.AddReference("RevitAPI")
clr.AddReference("RevitServices")
from Autodesk.Revit.DB import IFCExportOptions, IFCVersion, Transaction
from RevitServices.Persistence import DocumentManager

job_path = os.environ["EPY_DYNAMO_JOB"]
with open(job_path, encoding="utf-8") as handle:
    job = json.load(handle)
outcome = {"ok": False, "detail": "", "file": ""}
try:
    uiapp = DocumentManager.Instance.CurrentUIApplication
    document = uiapp.ActiveUIDocument.Document
    options = IFCExportOptions()
    options.FileVersion = getattr(IFCVersion, job["ifc_version"])
    options.ExportBaseQuantities = bool(job["base_quantities"])
    for key, value in job["options"].items():
        options.AddOption(key, str(value))
    transaction = Transaction(document, "epy ifc export")
    transaction.Start()
    exported = document.Export(job["folder"], job["name"], options)
    transaction.RollBack()
    target = os.path.join(job["folder"], job["name"])
    outcome["ok"] = bool(exported) and os.path.isfile(target)
    outcome["file"] = target
    outcome["detail"] = "exported" if outcome["ok"] else "Document.Export returned %s" % exported
except Exception:
    outcome["detail"] = traceback.format_exc()
finally:
    with open(job["result"], "w", encoding="utf-8") as handle:
        json.dump(outcome, handle)
OUT = outcome
