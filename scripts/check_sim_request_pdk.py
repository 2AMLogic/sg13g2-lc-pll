#!/usr/bin/env python3
"""Guard (#656): every live `klt sim` request under sim/ names the PDK variant `ihp-sg13g2` in models.pdk.

On the `batch` backend `models.pdk` is the PDK variant directory as the fleet image's inventory
publishes it. The image carries `ihp-sg13g2`, so a request naming the family alias `sg13g2` is
refused before anything is uploaded or launched (klayout-tools#9944) -- and `klt sim --dry-run`
reports that same request valid, so nothing warns before the submit. A generator's `--check` mode
only proves a request matches its generator, so this scans the request files themselves.

A request is recognised by its structure, not its file name: a JSON object with a string top-level
`netlist`, the one field `klt sim` requires. That covers every naming style (`*.request.json`,
`request-stage1.json`, `request.json`) and the VCE skeleton, whose `models` block
scripts/gen_prescaler_vce_request.py copies into the request. Anything under records/ is skipped:
it is the append-only evidence of runs submitted as they were, request digest included. A JSON file
under sim/ that is not a request (pins, limits, results) is not flagged; one that does not parse is,
since it cannot be classified.

  check_sim_request_pdk.py [--root DIR]
Exit 0 ok, 1 on violations. PDK-free: a JSON parse, no PDK install and no fleet.
"""
import argparse, json, os, sys

SKIP_DIRS = {".git", ".loom", ".fetched", "records", "node_modules", "__pycache__"}
VARIANT = "ihp-sg13g2"
ALIAS = "sg13g2"


def is_request(doc):
    """a `klt sim` request: its one required field, `netlist`, as a string at the top level"""
    return isinstance(doc, dict) and isinstance(doc.get("netlist"), str)


def problem(doc):
    """None when the request DOC names the variant in models.pdk, else the diagnostic"""
    models = doc.get("models")
    pdk = models.get("pdk") if isinstance(models, dict) else None
    if pdk is None:
        return f"models.pdk is missing (expected '{VARIANT}')"
    if pdk == ALIAS:
        return (f"models.pdk is '{pdk}', the PDK family alias: the batch fleet image ships the variant "
                f"'{VARIANT}' and refuses the alias before upload, though `klt sim --dry-run` reports it valid")
    if pdk != VARIANT:
        return f"models.pdk is {json.dumps(pdk)} (expected '{VARIANT}')"
    return None


def flagged(root):
    """([(relative path, diagnostic)] for every violation, the number of requests checked) under <root>/sim"""
    bad, seen = [], 0
    for d, dirs, files in os.walk(os.path.join(root, "sim")):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        for f in sorted(files):
            if not f.endswith(".json"):
                continue
            rel = os.path.relpath(os.path.join(d, f), root)
            try:
                with open(os.path.join(d, f), encoding="utf-8") as fh:
                    doc = json.load(fh)
            except (OSError, UnicodeDecodeError, ValueError) as e:
                bad.append((rel, f"not readable JSON ({e}), so models.pdk cannot be checked"))
                continue
            if not is_request(doc):
                continue
            seen += 1
            why = problem(doc)
            if why:
                bad.append((rel, why))
    return bad, seen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    a = ap.parse_args()
    bad, seen = flagged(os.path.abspath(a.root))
    for rel, why in bad:
        print(f"FAIL {rel}: {why}")
    if bad:
        return 1
    print(f"ok: {seen} request file(s) under sim/ name models.pdk '{VARIANT}' (records/ skipped)")
    return 0


sys.exit(main())
