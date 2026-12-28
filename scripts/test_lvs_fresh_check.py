"""The synthetic LVS freshness fixtures (#413, #419), run through the unmodified checker CLI.

Standard library only -- this interpreter and a scratch directory -- so the PDK-free PR harness
runs it under pytest (scripts/ci-harness.sh) and scripts/test-layout-top.sh runs it as a script on
its own Python, scored as one check. The scan of the shipped layout/lvs tree against the shipped
stream stays in scripts/test-layout-top.sh.

Every case builds a fresh tree and changes ONE report (the non-report case adds one file), so a
fresh sibling sits beside the bad one: a checker that silently skipped the bad report would accept
a tree the case demands a named refusal for, or count one report too few where the case demands
both. Every control writes its bytes out directly: none edits a shipped report, so none depends on
how klt serialises one.

    python3 -I scripts/test_lvs_fresh_check.py
"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CHECKER = Path(__file__).resolve().parent / "lvs_fresh_check.py"
TOP = "layout/lvs/top.lvs.json"
CELL = "layout/lvs/cells/lcpll_cp/lcpll_cp.lvs.json"
# The checker compares each pin with the stream digest it is given and reads no stream, so any
# digest distinct from the stale one serves. The stale one is the digest #413 was found with.
STREAM = "1" * 64
STALE = "90fecb47625c46ee680def5c9dd0b8afabb5e15310468f464d1d32fb779c91db"


def envelope(pin):
    """A report reduced to the two fields the checker reads (`layout`, `environment.layout_sha256`)
    plus `schema_version` and `engine`, the two the byte-level controls below corrupt."""
    return (
        b'{"schema_version": 3, "engine": "klayout", '
        b'"layout": {"scope": "repo", "path": "layout/top.gds"}, '
        b'"environment": {"layout_sha256": "' + pin.encode() + b'"}}\n'
    )


FRESH = envelope(STREAM)
# One change each, written as bytes: no control depends on how a JSON writer serialises a report.
RELATIVE_REPORT = FRESH.replace(
    b'"layout": {"scope": "repo", "path": "layout/top.gds"}', b'"layout": "../top.gds"'
)
NO_HASH_REPORT = FRESH.replace(b'{"layout_sha256": "' + STREAM.encode() + b'"}', b"{}")
LEADING_ZERO_REPORT = FRESH.replace(b'"schema_version": 3', b'"schema_version": 01')
BAD_UTF8_REPORT = FRESH.replace(b'"engine": "klayout"', b'"engine": "\xff"')

NOT_JSON = "is not valid JSON; refusing"
TWO_REPORTS = f"lvs-fresh: 2 committed report(s) pin the shipped stream {STREAM}"

# (case, top report, cell report, the report the refusal must name, the rest of its refusal line)
REFUSED = [
    ("stale-hash", FRESH, envelope(STALE), CELL,
     f"pins layout sha256 {STALE} != stream {STREAM}; refusing"),
    ("missing-hash", FRESH, NO_HASH_REPORT, CELL,
     "records no environment.layout_sha256; refusing"),
    ("not-json", FRESH, b"{ this is not json", CELL, NOT_JSON),
    ("empty", b"", FRESH, TOP, "is empty; refusing"),
    ("whitespace-only", b"\n   \n", FRESH, TOP, "is empty; refusing"),
    ("two-documents", FRESH + b"\n{}\n", FRESH, TOP, NOT_JSON + " (Extra data"),
    ("leading-zero", LEADING_ZERO_REPORT, FRESH, TOP, NOT_JSON),
    ("invalid-utf8", BAD_UTF8_REPORT, FRESH, TOP, NOT_JSON),
] + [
    (f"standalone-{token}", token.encode(), FRESH, TOP, NOT_JSON)
    for token in ("01", "NaN", "Infinity", "-Infinity")
]

# (case, top report, cell report, further (path, bytes) files beside them)
ACCEPTED = [
    # The other recorded shape of the layout input: a report-relative string. The exact count
    # asserts the rewritten report was still counted (2, not 1).
    ("relative-input", RELATIVE_REPORT, FRESH, ()),
    # A valid envelope that is not a report is skipped without changing the count.
    ("non-report", FRESH, FRESH, (("layout/lvs/not-a-report.lvs.json", b"{}"),)),
]


class LVSFreshFixtures(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)

    def tree(self, case, top, cell, *others):
        """A scratch repo for `case` holding exactly those two reports, byte for byte, plus
        `others`; returns its root."""
        root = self.scratch / case
        for rel, data in [(TOP, top), (CELL, cell), *others]:
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(data)
        return root

    def check(self, root):
        """The checker's exit status and merged output, run isolated as test-layout-top.sh runs it."""
        done = subprocess.run(
            [sys.executable, "-I", str(CHECKER), str(root), STREAM], capture_output=True
        )
        return done.returncode, (done.stdout + done.stderr).decode("utf-8", "replace")

    def test_refused_naming_the_offending_report(self):
        for case, top, cell, report, diagnostic in REFUSED:
            with self.subTest(case=case):
                root = self.tree(case, top, cell)
                rc, out = self.check(root)
                refusal = f"lvs-fresh: {(root / report).resolve()} {diagnostic}"
                if rc == 0 or refusal not in out:
                    self.fail(
                        f"{case}: expected a refusal containing {refusal!r}; "
                        f"got rc={rc}: {out.strip()!r}"
                    )

    def test_accepted_counting_exactly_two_reports(self):
        for case, top, cell, others in ACCEPTED:
            with self.subTest(case=case):
                root = self.tree(case, top, cell, *others)
                rc, out = self.check(root)
                self.assertEqual(
                    (rc, out.rstrip("\n")),
                    (0, TWO_REPORTS),
                    f"{case}: expected rc=0 and {TWO_REPORTS!r}",
                )


if __name__ == "__main__":
    unittest.main()
