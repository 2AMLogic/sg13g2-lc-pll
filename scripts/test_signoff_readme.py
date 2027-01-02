"""Check the documented T1 grades against the committed signoff record."""

import json
import re
from pathlib import Path


MANIFESTS = Path(__file__).resolve().parents[1] / "manifests"


def test_readme_verdict_matches_record():
    readme = (MANIFESTS / "README.md").read_text(encoding="utf-8")
    record = json.loads((MANIFESTS / "sg13g2-lc-pll.signoff.json").read_text(encoding="utf-8"))
    t1_items = [item for item in record["items"] if item["tier"] == "T1"]

    verdict = re.search(r"\(items ([\d, ]+(?:and \d+)?) `met`, the rest `unmet` / ([^)]+)\)", readme)
    assert verdict, "The verdict of record must list the met items and unmet reasons"
    documented_met = {int(item_id) for item_id in re.findall(r"\d+", verdict[1])}
    documented_reasons = set(re.findall(r"`([a-z_]+)`", verdict[2]))

    assert documented_met == {item["id"] for item in t1_items if item["status"] == "met"}
    assert documented_reasons == {item["reason"] for item in t1_items if item["status"] == "unmet"}
    count = f'{record["t1_met_count"]} of {record["t1_item_count"]} T1 items met'
    assert count in readme.split("## Current verdict", 1)[1].split("\n\n", 2)[1]
