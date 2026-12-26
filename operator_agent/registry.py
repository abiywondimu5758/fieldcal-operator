"""Registries: owner, products and agents are data, checked against a schema before any agent reads them."""
import copy, json, pathlib
import yaml
from jsonschema import Draft202012Validator

ROOT = pathlib.Path(__file__).resolve().parent.parent


class RegistryError(ValueError):
    pass


def _check(doc, schema_name, where, root):
    schema = json.loads((root / "registry/schemas" / f"{schema_name}.json").read_text())
    errs = sorted(Draft202012Validator(schema).iter_errors(doc), key=str)
    if errs:
        raise RegistryError(f"{where}: " + "; ".join(f"{'/'.join(map(str, e.path))}: {e.message}" for e in errs[:3]))
    return doc


class Registry:
    def __init__(self, root=ROOT):
        self.root = pathlib.Path(root)
        load = lambda p: yaml.safe_load(p.read_text())
        self.owner = _check(load(self.root / "registry/owner.yaml"), "owner", "owner.yaml", self.root)
        self.products = {}
        for p in sorted((self.root / "registry/products").glob("*.yaml")):
            d = _check(load(p), "product", p.name, self.root)
            if d["owner"] != self.owner["id"]:
                raise RegistryError(f"{p.name}: unknown owner {d['owner']}")
            self.products[d["id"]] = d
        raw = {}
        for p in sorted((self.root / "registry/agents").glob("*.yaml")):
            d = _check(load(p), "agent", p.name, self.root)
            raw[d["id"]] = d
        self.agents = {k: self._inherit(v, raw) for k, v in raw.items() if k != "base"}
        self.current = None
        self.templates = load(self.root / "registry/templates.yaml")

    @staticmethod
    def _inherit(rec, raw):
        """An agent adds to its base. It cannot drop a base instruction, context item or kept-out entry."""
        if not rec["extends"]:
            return rec
        base, out = raw[rec["extends"]], copy.deepcopy(rec)
        out["instructions"] = base["instructions"] + rec["instructions"]
        out["context"]["items"] = base["context"]["items"] + rec["context"]["items"]
        out["context"]["kept_out"] = sorted(set(base["context"]["kept_out"] + rec["context"]["kept_out"]))
        out["evals"] = sorted(set(base["evals"] + rec["evals"]))
        return out

    def live(self):
        return [p for p in self.products.values() if p["status"] == "live"]

    def live_product(self):
        """The live product this piece of work is about. The engine selects it for each event."""
        p = self.products.get(self.current) if self.current else None
        return p if p and p["status"] == "live" else self.live()[0]

    def match(self, text):
        """The live product whose fit signs appear most often in a team's profile."""
        return max(self.live(), key=lambda p: sum(s in text.lower() for s in p["fit_signs"]))["id"]

    def change_product(self, pid, patch, day, why):
        """The owner's change makes a new version. Every agent reads this one object, so no older copy survives."""
        new = copy.deepcopy(self.products[pid])
        for path, value in patch.items():
            node = new
            *head, last = path.split(".")
            for k in head:
                node = node[k]
            node[last] = value
        new["version"] += 1
        new["lineage"].append({"version": new["version"], "day": day, "by": "owner", "why": why})
        self.products[pid] = _check(new, "product", pid, self.root)
        return new

    def rules_for(self, agent):
        ok = {"business", f"agent:{agent}", f"product:{self.live_product()['id']}"}
        return [r for r in self.owner["rules"] if r["scope"] in ok]
