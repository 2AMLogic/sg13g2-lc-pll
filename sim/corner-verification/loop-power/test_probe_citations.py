"""The #143 citation map must resolve abbreviated and generated run inputs to digests."""
import re
from pathlib import Path

import pytest


@pytest.mark.parametrize(("source", "requests"), [
    ("20261104-issue97-counter-state-clock-chain.md", (
        "state-97-a", "state-97-b", "probe-97-b", "clock-97-a", "clock-97-b", "state-97-c",
    )),
    ("20261105-issue97-fast-typ-125c-setup-phase.md", (
        "forcedprobe-97-SLOW-125-2.97", "forcedprobe-97-FAST-125-2.97", "forcedprobe-97-TYP-125-2.97",
    )),
])
def test_cited_probe_inputs_have_digests(source, requests):
    records = Path(__file__).with_name("records")
    record = (records / "20261231-issue143-generated-requests-removed.md").read_text()
    row, = (line for line in record.splitlines() if line.startswith(f"| `{source}` |"))
    cited = set(re.findall(r"`([^`]+)`", row.split("|")[2]))
    digests = set(re.findall(r"^[0-9a-f]{64}  request-(.+)\.json$", record, re.MULTILINE))
    assert cited == set(requests)
    assert cited <= digests
