#!/usr/bin/env python3
"""Grade a `klt sim` report of divider_corner_{speed,count}.request.json and write the record.

Per run: windows are the intervals between consecutive rising FB edges (>= 4 edges needed; the first full window is the start-up window and is reported but not graded); clocks are rising CK edges in a
window, MC-high clocks are those where MC was high 0.3 ns before the edge (state from the MC rise/fall crossings);
N = 8 x clocks + MC-high (prescaler P = 8/9). The run passes if every window after the first gives the expected N = 8 M + A
(M, A decoded from the tie voltages in the run's params). A run that did not converge, whose crossing lists were truncated,
or that has fewer than 4 FB edges is never a pass: verdict FAIL if any converged run gives a wrong N, else INCOMPLETE
if any is not graded or the report has no corners, else PASS. The same rule combines the part verdicts into the headline.

    divider_corner_record.py --part NAME REPORT REQUEST [--part ...] --out-dir DIR --id ID [--commit SHA]
                              [--artifacts NAME DIR ...] [--baseline NAME REPORT ...]

Each --part carries the request file alongside its report because the record cites that
file's sha256 for the requested setup.

--artifacts NAME DIR is the directory klt installed part NAME's kept files into (`-o`, with `options.keep_artifacts`): every corner's rendered
deck must `pre_osdi` exactly the libraries its request declares, and each corner must have a nonblank ngspice log free of ignored model cards ("Unknown model type
... - ignored", the `scripts/lib-record.sh` rule a batch record could not apply while it kept no logs: issue #647). Every kept deck and log is
archived beside the record as <id>-<name>-artifacts.json.gz. --baseline NAME REPORT compares part NAME row by row with an archived report (JSON or
.json.gz) of the same grid by process, temperature, input frequency, M and A. A failed audit writes nothing.
"""
import argparse
import json
import re
import sys
from bisect import bisect_left, bisect_right
from collections import Counter
from math import inf, isfinite
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import record_util as ru  # noqa: E402  (verdict, append-only archive helpers, sim/record_util.py)

LEAD = 0.3e-9


def _code(p):
    bit = lambda k, n: sum((1 << i) for i in range(n) if float(p[f"{k}{i}v"]) > 1.65)
    return bit("m", 4), bit("a", 3)


def _meas(c, name):
    for m in c["measurements"]:
        if m["name"] == name:
            return m.get("crossings") or {}
    return {}


def _ordered(times):
    """True when a crossing series is finite and non-decreasing, so bisection can bound a window in it."""
    previous = -inf
    for t in times:
        if not isfinite(t) or t < previous:
            return False
        previous = t
    return True


def _mc_state_lookup(rise, fall):
    """Prepare repeated MC-state lookups on one corner: the (rise, fall) schedule is merged and sorted here, once,
    and every finite query bisects it. Because (x, 0) sorts before (x, 1), the last event at or before t is the rise
    when both switch at the same instant, exactly as the linear walk has it; a non-finite event time or query keeps that walk."""
    ev = sorted([(x, 1) for x in rise] + [(x, 0) for x in fall])
    init = 1 if (ev and ev[0][1] == 0) else 0   # first event a fall: MC started high

    def walk(t):
        state = init
        for x, s in ev:
            if x > t:
                break
            state = s
        return state

    if not all(isfinite(x) for x, _ in ev):
        return walk
    times = [x for x, _ in ev]

    def state_at(t):
        if not isfinite(t):
            return walk(t)
        i = bisect_right(times, t)
        return ev[i - 1][1] if i > 0 else init

    return state_at


def mc_high_at(rise, fall, t):
    return _mc_state_lookup(rise, fall)(t)


def grade_run(c):
    p = c.get("params") or {}
    m, a = _code(p)
    want = 8 * m + a
    row = {"corner": f"{c['process']}/{c['temperature_c']}C", "fin_mhz": float(p["fin"]) / 1e6, "m": m, "a": a, "want": want,
           "fb_edges": None, "first_n": None, "ck": None, "mc_hi": None, "n": None, "status": "not-graded", "why": ""}
    cr = {k: _meas(c, k) for k in ("ck_rise", "fb_rise", "mc_rise", "mc_fall")}
    if c["status"] not in ("pass", "fail") or any(not v for v in cr.values()):
        row["why"] = "did not converge" if c["status"] not in ("pass", "fail") else "no crossing data"
        return row
    if any(v.get("truncated") for v in cr.values()):
        row["why"] = "crossing list truncated"
        return row
    fb, ck = cr["fb_rise"]["times"], cr["ck_rise"]["times"]
    row["fb_edges"] = len(fb)
    if len(fb) < 4:
        row["why"] = "no toggle (fewer than 4 FB edges)"
        return row
    mc_high = _mc_state_lookup(cr["mc_rise"]["times"], cr["mc_fall"]["times"])
    ck_ordered = _ordered(ck)
    ns = []
    for x, y in zip(fb, fb[1:]):
        if ck_ordered and isfinite(x) and isfinite(y):
            lo = bisect_left(ck, x)
            e = ck[lo:bisect_left(ck, y, lo)]
        else:
            e = [t for t in ck if x <= t < y]
        hi = sum(1 for t in e if mc_high(t - LEAD))
        ns.append((8 * len(e) + hi, len(e), hi))
    row["first_n"] = ns[0][0]   # start-up window: the counter state at t = 0 is arbitrary (DC operating point); reported, not graded
    ns = ns[1:]
    row["ck"], row["mc_hi"] = ns[-1][1], ns[-1][2]
    row["n"] = ns[-1][0] if len({n for n, _, _ in ns}) == 1 else None
    row["status"] = "pass" if row["n"] == want else "FAIL"
    row["why"] = "" if row["n"] is not None else "window N inconsistent: " + ",".join(str(n) for n, _, _ in ns)
    return row


def _verdict(states):
    """One verdict rule for both levels (a row's status, a part's verdict): an ungraded row counts as INCOMPLETE."""
    return ru.verdict(states, ungraded=("INCOMPLETE", "not-graded"))


def grade(report):
    rows = [grade_run(c) for c in report["corners"]]
    return {"rows": rows, "verdict": _verdict([r["status"] for r in rows])}


IGNORED_MODEL = re.compile(r"Unknown model type .* - ignored")


def _lib(entry):
    """An `options.osdi_preload` entry's library name, whatever directory or `$VAR` prefix it carries (a string, or the `pdk_relative` object form)."""
    e = entry if isinstance(entry, str) else ((entry or {}).get("pdk_relative") or "")
    return Path(str(e).replace("\\", "/")).name


def _kept(name, files):
    """Look up a report path by corner directory and filename in the supplied artifact index."""
    if not name:
        return None
    p = Path(str(name))
    hits = files.get((p.parent.name, p.name), [])
    return hits[0] if len(hits) == 1 else None


def kept_files(root):
    """Index files inside ROOT, including layouts with an intermediate job directory."""
    root = Path(root).resolve()
    idx = {}
    for p in sorted(root.rglob("*")):
        if p.is_file() and p.resolve().is_relative_to(root):
            idx.setdefault((p.parent.name, p.name), []).append(p)
    return idx


def audit_run(c, files):
    """One report corner's kept deck and log: the sha256, text and `pre_osdi` libraries (by name, deck order) of its rendered deck, and the sha256, text and number of ignored-model-card lines
    of its ngspice log. A file klt did not keep stays None on every field, never an empty list or 0 lines, so a missing log cannot read as a clean one."""
    art = c.get("artifacts") or {}
    row = {"corner_id": c.get("corner_id"), "deck": None, "pre_osdi": None, "log": None, "ignored": None}
    deck, log = _kept(art.get("deck"), files), _kept(art.get("log"), files)
    if deck is not None:
        raw = deck.read_bytes()
        row["deck"], row["deck_text"] = ru.sha256_bytes(raw), raw.decode()
        row["pre_osdi"] = [Path(line.split(None, 1)[1].strip()).name for line in row["deck_text"].splitlines() if line.strip().startswith("pre_osdi ")]
    if log is not None:
        raw = log.read_bytes()
        row["log"], row["log_text"] = ru.sha256_bytes(raw), raw.decode()
        if row["log_text"].strip():
            row["ignored"] = sum(1 for line in row["log_text"].splitlines() if IGNORED_MODEL.search(line))
    return row


def audit(report, root, want):
    """A part's kept artifacts under ROOT, checked against WANT (its request's `options.osdi_preload`, by name): `rows` is audit_run per report
    corner; `ok` only when every corner kept both files, its deck preloads exactly WANT and its nonblank log holds no ignored model card."""
    files = kept_files(root)
    rows = [audit_run(c, files) for c in report["corners"]]
    clean = lambda r: None not in (r["deck"], r["log"]) and sorted(r["pre_osdi"]) == sorted(want) and r["ignored"] == 0   # noqa: E731
    return {"rows": rows, "ok": all(clean(r) for r in rows)}


def audit_faults(a, want):
    """What keeps an audit from `ok`, one line per offending corner (empty when it is ok): a file klt did not keep, a deck whose preload differs from the request's, a log with ignored cards."""
    out = []
    for r in a["rows"]:
        if r["deck"] is None or r["log"] is None:
            out.append("%s: klt kept no %s" % (r["corner_id"], " / ".join(k for k in ("deck", "log") if r[k] is None)))
            continue
        if sorted(r["pre_osdi"]) != sorted(want):
            out.append("%s: deck preloads %s, request declares %s" % (r["corner_id"], r["pre_osdi"], want))
        if r["ignored"] is None:
            out.append(f"{r['corner_id']}: empty ngspice.log")
        elif r["ignored"]:
            out.append("%s: %d ignored model card lines in ngspice.log" % (r["corner_id"], r["ignored"]))
    return out


def _audit_line(a, rec_id, name):
    rows = a["rows"]
    decks, logs = [r for r in rows if r["deck"] is not None], [r for r in rows if r["log"] is not None]
    pre = sorted({lib for r in decks for lib in r["pre_osdi"]})
    return (f"- **Model loading** ({len(decks)} kept decks, {len(logs)} kept ngspice logs, archived in `{rec_id}-{name}-artifacts.json.gz`): "
            f"every deck preloads {', '.join('`' + p + '`' for p in pre)}; {sum(r['ignored'] for r in logs)} `Unknown model type ... - ignored` lines in all logs.")


def _osdi_loaded(rep):
    """[(name, sha256 or None)] of the OSDI libraries the run loaded, as its report records them: on a batch report the runner's own preload
    (`environment.remote.runner_osdi_preload`), else the client's `environment.osdi_preload`, else the runner-resolved entries, which older runners name without a digest."""
    env = rep.get("environment") or {}
    rem = env.get("remote") if isinstance(env.get("remote"), dict) else {}
    for src in (rem.get("runner_osdi_preload"), env.get("osdi_preload"), env.get("osdi_preload_runner_resolved")):
        if src:
            return [(e.get("name") or Path(str(e.get("entry", "")).replace("\\", "/")).name, e.get("sha256")) for e in src]
    return []


def _staged_sources(rep):
    inputs = (rep.get("environment") or {}).get("staged_model_inputs") or []
    return [(entry["name"], entry["source_sha256"]) for entry in inputs if entry.get("source_sha256")]


def provenance(rep, baseline=None):
    """Report the run identity, coverage of the model pins, and agreement with the supplied archive."""
    run = ru.run_provenance(rep, {"divider": "design/netlist/divider.spice"})
    pins = json.loads((ru.SIM / "pins.json").read_text())
    osdi_pins = {Path(pins[k]["osdi"]).name: pins[k]["osdi_sha256"] for k in ("psp103", "psp103_nqs", "r3_cmc")}
    model_pins = pins["pdk"]["model_libs_sha256"]
    osdi = _osdi_loaded(rep)
    staged = _staged_sources(rep)
    matched = sum(model_pins.get(n) == h for n, h in staged)
    unpinned = sum(n not in model_pins for n, _ in staged)
    osdi_hashes = [(n, h) for n, h in osdi if h]
    osdi_matched = sum(osdi_pins.get(n) == h for n, h in osdi_hashes)
    coverage = [f"{matched} of {len(staged)} staged source hashes match `sim/pins.json` ({unpinned} unpinned)."
                if staged else "No staged source hashes recorded.",
                f"{osdi_matched} of {len(osdi_hashes)} OSDI digests match their pins."
                if osdi_hashes else "No OSDI digests recorded."]
    if baseline is not None and staged:
        archived = _staged_sources(baseline)
        common = sum((Counter(staged) & Counter(archived)).values())
        coverage.append(f"{common} of {len(staged)} staged source hashes match the archive by name and digest ({len(archived)} archived).")
    bad = list(run["pin_mismatches"]) + [(n, osdi_pins[n], h) for n, h in osdi_hashes if n in osdi_pins and h != osdi_pins[n]]
    if bad:
        coverage.append("**MISMATCH against `sim/pins.json`: %s.**" % "; ".join("%s pinned %s, ran %s" % b for b in bad))
    return ("- **Provenance**: job%s %s on %s; klt %s (client), %s (runner), %s; top deck sha256 `%s`, `design/netlist/divider.spice` sha256 `%s`; OSDI loaded, as the report "
            "records: %s. %s" % (
        "s" if len(run["job_ids"]) > 1 else "", ", ".join("`%s`" % j for j in run["job_ids"]) or "none recorded", ru.g(run["instance_type"], "%s"),
        ru.g(run["client_klt_version"], "%s"), ru.g(run["runner_klt_version"], "%s"), ru.g(run["runner_compatibility"], "%s"), ru.g(run["netlist_sha256"], "%s"),
        ru.g(run["divider"], "%s"), ", ".join("`%s` sha256 `%s`" % (n, h or "not recorded") for n, h in osdi) or "none recorded", " ".join(coverage)))


def _key(r):
    return r["corner"], r["fin_mhz"], r["m"], r["a"]


def compare(new, old):
    """Graded rows of a rerun (NEW) against an archived report's (OLD), matched in order by process, temperature, input frequency, M and A: how many
    rerun rows matched, how many of those hold the same status and N, the changed rows as (key, archived row, rerun row), and the keys left on either side."""
    o = {}
    for r in old:
        o.setdefault(_key(r), []).append(r)
    changed, matched, only_new = [], 0, []
    for r in new:
        k = _key(r)
        if not o.get(k):
            only_new.append(k)
            continue
        q = o[k].pop(0)
        matched += 1
        if (q["status"], q["n"]) != (r["status"], r["n"]):
            changed.append((k, q, r))
    return {"matched": matched, "agree": matched - len(changed), "changed": changed,
            "only_new": only_new, "only_old": [_key(q) for qs in o.values() for q in qs]}


def _comparison_section(parts, baselines):
    """The comparison section for parts that carry an archived report, BASELINES [(name, path, report)]: a summary line per part, then one row
    per verdict that moved."""
    out = ["## Comparison with the archived reports", "",
           "Rows matched by grid, process, temperature, input frequency, M and A; a verdict is the row's status and N. Archived: "
           + ", ".join("`%s` (%s)" % (p.name, name) for name, p, _ in baselines) + ".", ""]
    moved = []
    for name, p, old in baselines:
        g = next(g for n, g, _, _ in parts if n == name)
        c = compare(g["rows"], grade(old)["rows"])
        agree = "%d verdict%s agree%s" % (c["agree"], "" if c["agree"] == 1 else "s", "s" if c["agree"] == 1 else "")
        out += [f"**{name}: {c['matched']} of {len(g['rows'])} rerun rows matched, {agree}, {len(c['changed'])} changed, "
                f"{len(c['only_new'])} only in the rerun, {len(c['only_old'])} only in the archive.**", ""]
        moved += [(name, k, o, r) for k, o, r in c["changed"]]
    if moved:
        out += ["| grid | corner | fin (MHz) | M | A | archived | rerun | N archived | N rerun |", "|---|---|---|---|---|---|---|---|---|"]
        out += ["| %s | %s | %g | %d | %d | %s | %s | %s | %s |" % (name, k[0], k[1], k[2], k[3], o["status"], r["status"], o["n"], r["n"])
                for name, k, o, r in moved]
        out.append("")
    return out


def archive(rep, a, want):
    """What `<id>-<name>-artifacts.json.gz` holds, as JSON: the fleet jobs, the preload the request declares, and `audit`'s rows -- every kept deck and ngspice log with its sha256 and text."""
    return {"jobs": ru.job_ids(rep), "osdi_preload": want, "corners": a["rows"]}


def render(parts, rec_id, commit, audits=None, baselines=None):
    audits = audits or {}
    archived = {name: rep for name, _, rep in baselines or []}
    out = [f"# divider corner check {rec_id}", ""]
    allrows = [r for _, g, _, _ in parts for r in g["rows"]]
    verdict = _verdict([g["verdict"] for _, g, _, _ in parts])
    out += [f"**Result (simulated, not measured): **{verdict}**: {sum(r['status']=='pass' for r in allrows)} of {len(allrows)} runs divide to the expected N; "
            f"{sum(r['status']=='FAIL' for r in allrows)} wrong, {sum(r['status']=='not-graded' for r in allrows)} not graded.**", ""]
    out += ["- **Scope**: the real divider chain (`cml2cmos` + counters, 3-bit `acounter`, `design/netlist/divider.spice`), 3.3 V. Each part below names its request and sha256 for the requested setup; that part's table is the observed coverage. Not covered: supply other than 3.3 V, the real prescaler driving the converter (ideal 0.4 Vpp sine at 3.18 V common mode instead), layout, noise, Monte Carlo, N codes other than those listed.",
            "- **Method**: `klt sim` corner requests (`gen_corner_requests.py`), batch fleet; tran with crossing measurements of `xd.ck`, `fb` and `mc` at 1.65 V; N = 8 x clocks + MC-high clocks per FB window (MC sampled 0.3 ns before each CK edge), required equal to 8 M + A on every window after the first (the first full window is start-up, shown but not graded; VDD, IREF and the input common mode ramp from 0 V over 3 ns and the sine starts at the end of the ramp), >= 4 FB edges.",
            f"- **Commit**: `{commit}` of this repository", ""]
    for name, g, rep, req in parts:
        env, rem = rep["environment"], rep["environment"].get("remote", {})
        out += [f"## {name}", "", f"Request `{req.name}` sha256 `{ru.sha256_bytes(req.read_bytes())}`; `ngspice-{env.get('engine_version')}`, job `{rem.get('job_id')}`, {rem.get('instance_type')}, {rem.get('lifecycle')}; verdict **{g['verdict']}**.",
                provenance(rep, archived.get(name))]
        if name in audits:
            out.append(_audit_line(audits[name], rec_id, name))
        out += ["", "| corner | fin (MHz) | M | A | FB edges | first window N (start-up, not graded) | CK/window | MC-high | N | expected N | result |", "|---|---|---|---|---|---|---|---|---|---|---|"]
        for r in g["rows"]:
            out.append("| %s | %g | %d | %d | %s | %s | %s | %s | %s | %d | %s%s |" % (r["corner"], r["fin_mhz"], r["m"], r["a"], r["fb_edges"], r["first_n"], r["ck"], r["mc_hi"],
                       r["n"], r["want"], r["status"], (": " + r["why"]) if r["why"] else ""))
        out.append("")
    if baselines:
        out += _comparison_section(parts, baselines)
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--part", action="append", nargs=3, metavar=("NAME", "REPORT", "REQUEST"), required=True)
    ap.add_argument("--artifacts", action="append", nargs=2, metavar=("NAME", "DIR"), default=[])
    ap.add_argument("--baseline", action="append", nargs=2, metavar=("NAME", "REPORT"), default=[])
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--id", required=True)
    ap.add_argument("--commit", default="unknown")
    a = ap.parse_args(argv)
    for flag, pairs in (("--artifacts", a.artifacts), ("--baseline", a.baseline)):
        unknown = [name for name, _ in pairs if name not in [n for n, _, _ in a.part]]
        if unknown:
            ap.error(f"{flag} names no --part: {', '.join(unknown)}")
    rec = Path(a.out_dir) / f"{a.id}-corners.md"
    gzs = [Path(a.out_dir) / f"{a.id}-{name}-klt-report.json.gz" for name, _, _ in a.part]
    arcs = {name: Path(a.out_dir) / f"{a.id}-{name}-artifacts.json.gz" for name, _ in a.artifacts}
    ru.ensure_new(rec, *gzs, *arcs.values())
    raws = [Path(rep).read_bytes() for _, rep, _ in a.part]
    parts, wants = [], {}
    for (name, _, req), raw in zip(a.part, raws):
        r = json.loads(raw)
        parts.append((name, grade(r), r, Path(req)))
        wants[name] = [_lib(e) for e in (json.loads(Path(req).read_text()).get("options") or {}).get("osdi_preload") or []]
    by_name = {p[0]: p for p in parts}
    audits, faults = {}, []
    for name, root in a.artifacts:
        audits[name] = audit(by_name[name][2], root, wants[name])
        faults += [f"{name} {f}" for f in audit_faults(audits[name], wants[name])]
    if faults:
        print("model-loading audit failed; nothing written:\n  " + "\n  ".join(faults), file=sys.stderr)
        return 1
    baselines = [(name, Path(path), ru.load_report(path)) for name, path in a.baseline]
    record = render(parts, a.id, a.commit, audits, baselines)
    Path(a.out_dir).mkdir(parents=True, exist_ok=True)
    for gz, raw in zip(gzs, raws):
        ru.write_report_gz(gz, raw)
    for name, _ in a.artifacts:
        ru.write_report_gz(arcs[name], json.dumps(archive(by_name[name][2], audits[name], wants[name]), indent=1, sort_keys=True).encode())
    rec.write_text(record)
    print(rec, [g["verdict"] for _, g, _, _ in parts])
    return 0


if __name__ == "__main__":
    sys.exit(main())
