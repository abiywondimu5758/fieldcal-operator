"""Recompute archived reports and cross-check the underlying run evidence."""

import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from operator_agent.registry import ROOT, Registry
from operator_agent.report import autonomy_md, failures_md, results_md
from operator_agent.store import Store
from operator_agent.world import World


def require(condition, message):
    if not condition:
        raise SystemExit(f"Evidence check failed: {message}")


def main():
    archive = ROOT / "runs/latest"
    trace = archive / "traces/steps.jsonl"
    with TemporaryDirectory() as tmp:
        run = Path(tmp) / archive.name
        shutil.copytree(archive, run)
        store = Store(run / "operator.db")
        world = World(run / "market.db")
        db_trace = [json.loads(row["doc"]) for row in store.q("SELECT doc FROM traces ORDER BY id")]
        require(db_trace == [json.loads(line) for line in trace.read_text().splitlines()],
                "operator database and JSONL trace disagree")
        require(trace.read_bytes() == (ROOT / "traces/steps.jsonl").read_bytes(),
                "top-level trace differs from the archive")
        for week in range(1, 5):
            snapshot = Path(f"memory/week-{week}.json")
            require((archive / snapshot).read_bytes() == (ROOT / snapshot).read_bytes(),
                    f"{snapshot} differs from the archive")
        reports = {
            "RESULTS.md": results_md(run, Registry(), store, world),
            "AUTONOMY.md": autonomy_md(run, store),
            "FAILURES.md": failures_md(),
        }
        for name, generated in reports.items():
            require((ROOT / name).read_text() == generated, f"{name} differs from the regenerated report")
        mail = world.q("SELECT addr FROM mail")
        require(all(row["addr"].endswith(".example") for row in mail),
                "archived mail includes an address outside the simulated namespace")
        print(f"Verified {len(db_trace)} trace records, {len(mail)} sandbox messages, "
              "four memory snapshots, and three regenerated reports.")


if __name__ == "__main__":
    main()
