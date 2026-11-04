"""Local stock ledger and supplier import processor."""
import csv
import io
from copy import deepcopy

class ImportWorker:
    def __init__(self, config):
        self.config = config
        self.jobs = []
        self.stock = {"BOLT-M6": 100, "WASHER-M6": 200, "TAPE-48": 20}
        self.next_id = 1

    def submit(self, payload):
        name = payload.get("filename", "upload.csv")
        ident = f"IMP-{self.next_id:04d}"
        self.next_id += 1
        job = dict(id=ident, filename=name, status="queued", progress=0,
                   result=None, error=None, elapsed=0, applied=False)
        self.jobs.append(job)
        mapping = payload.get("mapping", {})
        try:
            rows = list(csv.DictReader(io.StringIO(payload["csv"]), delimiter=payload.get("delimiter", ",")))
            sku_col, qty_col = mapping["sku"], mapping["quantity"]
            if not rows or sku_col not in rows[0] or qty_col not in rows[0]:
                raise ValueError("Choose the SKU and quantity columns from the file headers.")
            quantities = {}
            for n, row in enumerate(rows, 2):
                sku = row[sku_col].strip()
                try:
                    quantity = int(row[qty_col])
                except (ValueError, TypeError):
                    raise ValueError(f"Row {n}: quantity '{row[qty_col]}' is not a whole number. Replace it with a whole number and upload the corrected file.")
                if sku not in self.stock:
                    raise ValueError(f"Row {n}: SKU '{sku}' is not in the catalog. Correct the SKU and upload the file again.")
                quantities[sku] = quantities.get(sku, 0) + quantity
            job["quantities"] = quantities
            job["row_count"] = len(rows)
        except (ValueError, KeyError) as exc:
            job.update(status="rejected", error=str(exc), result="No quantities applied")
            return 422, dict(job_id=ident, error=job["error"], result=job["result"])
        return 202, dict(job_id=ident, status="queued")

    def tick(self):
        for job in self.jobs:
            if job["status"] not in ("queued", "running"):
                continue
            profile = self.config["profiles"].get(job["filename"], self.config["default"])
            job["elapsed"] += 1
            running = job["elapsed"] - profile["queued_ticks"]
            if running <= 0:
                continue
            job["status"] = "running"
            job["progress"] = min(100, int(100 * running / profile["running_ticks"]))
            if job["progress"] == 100:
                for sku, qty in job["quantities"].items():
                    self.stock[sku] += qty
                job.update(status="completed", applied=True,
                           result=f"Applied {job['row_count']} rows to stock")

    def cancel(self, ident):
        job = self.get(ident)
        if job and job["status"] == "queued":
            original = next(j for j in self.jobs if j["id"] == ident)
            original.update(status="cancelled", result="Cancelled; no quantities applied")
            return 200, deepcopy(original)
        return 409, {"error": "This job has left the queue; it cannot be cancelled."}

    def get(self, ident):
        return next((deepcopy(j) for j in self.jobs if j["id"] == ident), None)

    def history(self, query=""):
        return [deepcopy(j) for j in reversed(self.jobs)
                if query.lower() in (j["id"] + " " + j["filename"] + " " + j["status"]).lower()]
