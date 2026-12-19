#!/usr/bin/env python3
"""Plumbing shared by the `klt sim` corner-record writers, defined once (stdlib only).

The four writers (sim/prescaler-div89/div89_record.py, sim/prescaler-g1/vce_record.py,
sim/divider-elab/divider_corner_record.py, sim/cp-dc/icp_record.py) each grade a fleet report in
their own way but share this:

    import record_util as ru
    ru.verdict(states)                    # FAIL > INCOMPLETE > PASS; an empty collection is INCOMPLETE
    ru.section_of(block, "cornerHBT")     # the .lib section a request's process block names
    ru.request_corners(request)           # (blocks, temps, vddv, supplies) from a request's corner grid
    ru.ensure_new(rec, gz1, gz2)          # append-only check on every output path before any write
    ru.write_report_gz(gz, raw)           # deterministic archive: gzip level 9, mtime 0, no filename
    ru.sha256_bytes(data)

The two per-corner spectrum and timing benches (sim/pump-noise/pump_noise.py, sim/pfd/pfd_balance.py)
read the same report envelope and write the same shaped record, and share that here as well, so
a fix lands in both (a lost shard's null `fleet` slot once crashed only the copy it had not
reached). Each bench keeps its own `parse_corner` readings, `grade_corner` checks and corner block:

    run = ru.parse_report(rep, request, parse_corner, {"cp_sha256": "design/netlist/cp.spice"})
                                          # the run-level provenance, and the corners through the bench's
                                          # own parse_corner, each tagged with its sections and closure hashes
    ru.base_corner(c, "VCTRL")            # the report-corner fields both parse_corner start from (V_ctrl by its source)
    ru.corner_error(c)                    # CORNER_ERROR alone for a corner klt did not run; [] otherwise
    ru.process_sections(request)          # every .lib section a request names (the run script checks them)
    ru.add_grade_subparser(sub, cmd_grade)
    ru.add_record_subparser(sub, cmd_record, LABELS)
    ru.finish_record_args(a, ap, LABELS)  # label, scope note and dir_rel from --stage; --commit unless --replay
    ru.cmd_grade(a, name, parse_report, grade_run, corner_note)
    ru.cmd_record(a, name, provenance, grade_run, record_markdown)
    ru.record_provenance(a, parse_report, netlists, template, generator)
                                          # the run directory's provenance; refuses a netlist the report
                                          # does not hash, or hashes differently from the current file
    ru.bench_record_markdown(run, prov, verdicts, bench=..., method=..., corner_block=...)
                                          # the DR-007 section 5 run record both benches write: header, method, corners
    ru.g(x, fmt), ru.ua(x, fmt), ru.volts(x), ru.sha(path), ru.pins_line(run)

The request generators (sim/pfd/gen_pfd_corner_request.py, sim/pump-noise/gen_requests.py,
sim/divider-elab/gen_corner_requests.py) share the write / `--check` of the files they render:

    docs = gen.documents()                # {path: text}
    ru.write_generated(docs, ROOT)        # 0
    ru.check_generated(docs, ROOT, REGEN) # 0 when every file is current, 1 naming each stale one

Import it the way sim/ngpin.py is imported: `sys.path.insert(0, str(HERE.parent))`.
"""
import gzip
import hashlib
import json
import math
from pathlib import Path

import ngpin

SIM = Path(__file__).resolve().parent
ROOT = SIM.parent


def verdict(states, *, ungraded=("INCOMPLETE",)):
    """One verdict rule: a failure takes precedence, an empty collection or any member in `ungraded`
    is INCOMPLETE, and only a nonempty collection of passes is PASS."""
    states = list(states)
    if "FAIL" in states:
        return "FAIL"
    if not states or any(s in ungraded for s in states):
        return "INCOMPLETE"
    return "PASS"


def section_of(block, prefix):
    """The block's section name for the lib whose basename starts with `prefix`; None when it has none."""
    for s in block.get("sections") or []:
        if isinstance(s, dict) and s.get("section") and Path(str(s.get("lib", ""))).name.startswith(prefix):
            return s["section"]
    return None


def request_corners(request):
    """(blocks, temps, vddv, supplies) from a `klt sim` request's corner grid: the named process blocks,
    the temperatures, the `vddv` param axis as requested, and its sorted distinct values. An axis the
    request leaves empty comes back empty."""
    grid = (request or {}).get("corners") or {}
    blocks = [b for b in grid.get("process") or [] if isinstance(b, dict) and "name" in b]
    temps = list(grid.get("temperature_c") or [])
    vddv = list((grid.get("params") or {}).get("vddv") or [])
    return blocks, temps, vddv, sorted(set(vddv))


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def ensure_new(*paths):
    """Records are append-only: exit naming the first of `paths` that already exists. Call it with
    every output path before creating the output directory or writing anything, so a collision
    leaves no partial record behind."""
    for p in paths:
        if Path(p).exists():
            raise SystemExit("records are append-only: %s exists" % p)


def write_report_gz(gz_path, raw):
    """Archive the raw report bytes at `gz_path`; same bytes in, same bytes out (zeroed gzip header)."""
    Path(gz_path).write_bytes(gzip.compress(raw, 9, mtime=0))


# ---------------------------------------------------------------------------------------------- generated documents
def write_generated(docs, root):
    """Write every generated document {path: text}, naming each relative to ROOT; returns 0."""
    for path, text in docs.items():
        path.write_text(text)
        print("wrote %s" % path.relative_to(root))
    return 0


def check_generated(docs, root, regen_cmd):
    """A generator's `--check`: 0 when every generated document {path: text} is what is on disk, else 1,
    naming each missing or stale one and REGEN_CMD, the command that regenerates it. Writes nothing."""
    bad = 0
    for path, text in docs.items():
        cur = path.read_text() if path.is_file() else None
        if cur == text:
            print("ok   %s is current" % path.relative_to(root))
        else:
            bad += 1
            print("STALE %s: regenerate with %s" % (path.relative_to(root), regen_cmd))
    return 1 if bad else 0


# ---------------------------------------------------------------------------------------------- klt report reader
def load_report(path):
    """The klt report envelope at PATH, plain JSON or the .gz `--report-out` writes."""
    raw = Path(path).read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw)


def num(x):
    """x as a finite float, or None: a missing reading stays None all the way to the record, never 0."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def supply(corner, name):
    """One supply of a report corner by name, case-insensitive (VDD, VHI, VCTRL, VO): a finite float or None."""
    for k, v in (corner.get("supply_v") or {}).items():
        if str(k).lower() == name.lower():
            return num(v)
    return None


def closure_sha(env, suffix):
    """sha256 of the first `netlist_closure` entry whose path ends with SUFFIX and that carries a hash,
    or None. An entry without a sha256 proves nothing about its netlist and does not hide a hashed one."""
    for e in env.get("netlist_closure") or []:
        if str(e.get("path") or "").endswith(suffix) and e.get("sha256"):
            return e["sha256"]
    return None


def fleet(rem):
    """`environment.remote.fleet[]` without its null slots: a shard the fleet never launched, or lost,
    is a null entry at its own index (klt sim.md 'Fleet sharding'), not a dict with a job id."""
    return [f for f in (rem.get("fleet") or []) if isinstance(f, dict)]


def job_ids(rep):
    """The fleet job ids a report records, null-safe: every launched shard's, then `remote.job_id`."""
    rem = (rep.get("environment") or {}).get("remote") or {}
    if not isinstance(rem, dict):
        return []
    ids = [f.get("job_id") for f in fleet(rem) if f.get("job_id")]
    ids += [rem.get("job_id")] if rem.get("job_id") else []
    return list(dict.fromkeys(ids))


def sections_map(request):
    """{process name (lower case): 'cornerMOShv.lib mos_tt, ...'} from a request's `corners.process`
    (DR-007 section 5 field 2 names the model sections; the report carries only the corner's name,
    and klt shortens a shared prefix such as `mos_` when several sections are crossed)."""
    out = {}
    for p in ((request or {}).get("corners") or {}).get("process") or []:
        if isinstance(p, str):
            out[p.lower()] = p
        else:
            out[str(p.get("name", "")).lower()] = ", ".join(
                e if isinstance(e, str) else "%s %s" % (Path(str(e.get("lib", ""))).name, e.get("section"))
                for e in p.get("sections") or [])
    return out


def sections(secs, process):
    """A corner's model sections from its process name and a request's `sections_map`: the entry under
    that name, else the one entry of which it is a suffix (klt's shortened name), else the name itself."""
    name = str(process).lower() if process is not None else ""
    if name in secs:
        return [secs[name]]
    for key in sorted(secs):
        if key.endswith(name) or name.endswith(key):
            return [secs[key]]
    return [str(process)] if process is not None else []


def process_sections(request):
    """Every `.lib` section name a request's `corners.process` asks for, bare or bundled (DR-007 section 5
    field 2 names them). Nothing is checked here: the run script checks each against the model library
    before anything is submitted (`scripts/lib-klt-corners.sh`), because klt passes a bare name through
    opaquely and a typo or a short corner name would fail every corner at the `.lib` card."""
    out = []
    for p in ((request or {}).get("corners") or {}).get("process") or []:
        if isinstance(p, str):
            out.append(p)
        else:
            out += [e if isinstance(e, str) else e.get("section") for e in p.get("sections") or []]
    return [s for s in out if s]


def base_corner(c, vctrl_source):
    """The report-corner fields both benches' `parse_corner` start from: identity (a corner without an
    id is `?`), the process name (`parse_report` fills `sections` in), the point's temperature and
    supplies, V_ctrl read through the bench's own source name (VO on the pfd deck, VCTRL on the
    pump-noise deck), the status, and the diagnostics' (severity, code, message). A missing reading
    stays None, never 0."""
    return {
        "corner_id": c.get("corner_id", "?"), "process": c.get("process"), "sections": [],
        "temperature_c": num(c.get("temperature_c")), "supply_v": dict(c.get("supply_v") or {}),
        "vctrl_v": supply(c, vctrl_source), "status": c.get("status"),
        "diagnostics": [{"severity": d.get("severity"), "code": d.get("code"), "message": d.get("message")}
                        for d in c.get("diagnostics") or [] if isinstance(d, dict)],
    }


def corner_error(c):
    """[("CORNER_ERROR", message)] for a corner klt itself did not run to `pass` (its status, then the
    diagnostics' codes and first lines, cut at 160 characters; a diagnostic whose message is empty or
    absent contributes its code alone): the one check such a corner reports. []
    for a corner that ran, so a bench's `grade_corner` starts with `fails = corner_error(c)` and
    returns it at once when it is not empty."""
    if c["status"] == "pass":
        return []
    diags = "; ".join("%s %s" % (d["code"], ((d["message"] or "").splitlines() or [""])[0][:160]) for d in c["diagnostics"] if d["code"]) or "no diagnostics"
    return [("CORNER_ERROR", "klt reports status %s: %s" % (c["status"], diags))]


def pins_used(rep):
    """What the run actually loaded, by sha256: the model library, its staged includes (by source
    hash) and the OSDI binaries resolved on the runner. Each is (name, sha256 or None)."""
    env = rep.get("environment") or {}
    out = [("cornerMOShv.lib", env.get("models_lib_sha256"))]
    for e in env.get("staged_model_inputs") or []:
        if e.get("source_sha256"):
            out.append((e["name"], e["source_sha256"]))
    for e in env.get("osdi_preload_runner_resolved") or []:
        out.append((Path(str(e.get("entry", ""))).name, e.get("sha256")))
    return out


def pin_mismatches(rep, pins_path=None):
    """[(name, pinned sha256, sha256 the run used)] for every model library / OSDI binary whose
    recorded hash is not the one `sim/pins.json` pins. An entry the report names without a hash
    is not a mismatch (a local run's PDK is pin-checked by scripts/lib-pdk.sh instead); the
    record states such a hash as not recorded."""
    pins_path = pins_path or (SIM / "pins.json")
    try:
        pins = json.loads(Path(pins_path).read_text())
    except (OSError, ValueError):
        return [("sim/pins.json", "unreadable", None)]
    want = dict(pins["pdk"]["model_libs_sha256"])
    for key in ("psp103", "psp103_nqs", "r3_cmc"):
        want[Path(pins[key]["osdi"]).name] = pins[key]["osdi_sha256"]
    bad = []
    for name, got in pins_used(rep):
        if name in want and got is not None and got != want[name]:
            bad.append((name, want[name], got))
    return bad


def run_provenance(rep, closure):
    """The run-level provenance of a report: what klt ran, on which engine, host and fleet jobs, what
    it loaded (pins), and the netlists it is about. `closure` is {key: netlist path suffix}: each key
    gets the sha256 the report's `netlist_closure` records for that netlist (`closure_sha`), or None."""
    env = rep.get("environment") or {}
    prov = rep.get("provenance") or {}
    rem = env.get("remote") or {}
    if not isinstance(rem, dict):
        rem = {}
    fl = fleet(rem)
    backend = env.get("backend")
    if isinstance(backend, dict):
        backend = backend.get("resolved")
    run = {
        "schema_version": rep.get("schema_version"),
        "status": rep.get("status"),
        "corner_count": rep.get("corner_count"),
        "job_ids": job_ids(rep),
        "backend": backend or ("batch" if rem else None),
        "engine_version": env.get("engine_version"),
        "engine_host": env.get("engine_host"),
        "runner_klt_version": rem.get("runner_klt_version") or next((f.get("runner_klt_version") for f in fl if f.get("runner_klt_version")), None),
        "client_klt_version": rem.get("client_klt_version") or prov.get("klt_version"),
        "instance_type": rem.get("instance_type") or ", ".join(str(f.get("instance_type")) for f in fl if f.get("instance_type")) or None,
        "runner_compatibility": rem.get("runner_compatibility"),
        "netlist_sha256": env.get("netlist_sha256"),
    }
    for key, suffix in closure.items():
        run[key] = closure_sha(env, suffix)
    run["models_lib_sha256"] = env.get("models_lib_sha256")
    run["pins_used"] = pins_used(rep)
    run["pin_mismatches"] = pin_mismatches(rep)
    return run


def parse_report(rep, request, parse_corner, closure):
    """The run-level provenance of a report and its corners, parsed: every report corner through the
    bench's `parse_corner`, then tagged with its model sections (resolved from its process name by
    the request's `corners.process`) and with the run's closure hashes."""
    run = run_provenance(rep, closure)
    secs = sections_map(request)
    run["corners"] = []
    for c in rep.get("corners") or []:
        pc = parse_corner(c)
        pc["sections"] = sections(secs, pc["process"])
        for key in closure:
            pc[key] = run[key]
        run["corners"].append(pc)
    return run


# ---------------------------------------------------------------------------------------------- record formatting
def sha(path):
    """sha256 of the file at PATH, or None when there is no such file."""
    p = Path(path)
    return sha256_bytes(p.read_bytes()) if p.is_file() else None


def g(x, fmt="%.6g"):
    """x through FMT, or `n/a` when it is None: a missing reading is never printed as a number."""
    return "n/a" if x is None else fmt % x


def ua(x, fmt="%.2f"):
    """x in uA through FMT, or `n/a` when it is None."""
    return "n/a" if x is None else fmt % (x * 1e6)


def volts(x):
    """Volts with at least one decimal: 2.0, 1.65."""
    t = ("%.3f" % x).rstrip("0")
    return t + "0" if t.endswith(".") else t


def grade(run, grade_corner):
    """{corner_id: [(code, message), ...]} for every corner of a parsed run, through the bench's grader."""
    return {c["corner_id"]: grade_corner(c) for c in run["corners"]}


def pins_line(run):
    """The record's statement of what the run loaded against `sim/pins.json` (field 9)."""
    used = list(dict.fromkeys(run["pins_used"]))
    bad = run["pin_mismatches"]
    if not used:
        return "The report records no hash of the model library or OSDI binaries it loaded: **the pins are unchecked for this run**."
    text = "Loaded, as recorded in the report: " + ", ".join("`%s` sha256 `%s`" % (n, h or "not recorded") for n, h in used) + "."
    return text + (" **MISMATCH against `sim/pins.json`: %s.**" % "; ".join("%s pinned %s, ran %s" % b for b in bad) if bad
                   else " Each is the hash `sim/pins.json` pins.")


def bench_record_markdown(run, prov, verdicts, *, bench, result_tag, result_tail="", netlist_bullet, status_detail="",
                          pre_method=None, method, template, generator, corner_block):
    """The run record the two DR-007 section 3 benches write (sim/pfd/pfd_balance.py,
    sim/pump-noise/pump_noise.py): the run header, the bench's METHOD, and `## Corners` with one block per
    corner, `---`-separated. Every number is stated simulated, never measured, and V_ctrl a stated
    parameter, whatever the bench. The bench supplies what is its own: BENCH, its name in the heading;
    RESULT_TAG, the Result line's description of what the run produces; RESULT_TAIL, a sentence between
    the bold Result sentence and the scope note ("" for none); NETLIST_BULLET, its rendered netlist line
    (sha256 as the report's `netlist_closure` records them); STATUS_DETAIL, what its klt status line adds
    after the corner count; PRE_METHOD, `f(first corner) -> line or None`, rendered on `--tables full`
    between the header and the method (the pfd bench's nominal comparison); METHOD; TEMPLATE and GENERATOR,
    the repo-relative paths the Request bullet names; and CORNER_BLOCK, `f(c, fails, tables) -> lines`
    for one corner."""
    n = len(run["corners"])
    n_pass = sum(1 for v in verdicts.values() if not v)
    jobs = ", ".join("`%s`" % j for j in run["job_ids"]) or "none recorded"
    pins_bad = " **The run did not load the pinned PDK files (see PDK / OSDI pins): not a result.**" if run["pin_mismatches"] else ""
    eng = ngpin.engine(run["engine_version"]) if run["engine_version"] else "not reported"
    pin = ngpin.verdict(run["engine_version"]) if run["engine_version"] else "pin not checked: no `engine_version` in the report"
    head = [
        "# %s run %s: %s" % (bench, prov["id"], prov["label"]),
        "",
        "**Result (%s; simulated, not measured; no spec row graded): %d of %d corners pass the grader%s. Batch job%s %s.** %s%s" % (
            result_tag, n_pass, n, "" if n_pass == n else " (%d fail: %s)" % (n - n_pass, ", ".join(sorted(cid for cid, v in verdicts.items() if v)) or "none"),
            "s" if len(run["job_ids"]) > 1 else "", jobs, (result_tail + " " + prov["scope_note"]) if result_tail else prov["scope_note"], pins_bad),
        "",
        "- **V_ctrl is a stated parameter, not the VCO's graded lock point (gate G4, `sg13g2-vco`, open): until G4 closes no number here is a C-grid grade.** V_ctrl list run: %s." % (
            ", ".join(volts(v) + " V" for v in sorted({c["vctrl_v"] for c in run["corners"] if c["vctrl_v"] is not None})) or "unrecorded"),
        "- **Request**: `%s` sha256 `%s`; circuit body `%s` sha256 `%s`, rendered from `%s` sha256 `%s` by `%s` sha256 `%s`; `klt sim` report `%s`." % (
            prov["request"], prov["request_sha256"], prov["body"], prov["body_sha256"], template, prov["template_sha256"], generator, prov["generator_sha256"], prov["report"]),
        netlist_bullet,
        "- **Simulator (DR-007 section 5 field 9)**: %s on the %s, `engine_host` %s, instances %s; pin check: %s. klt %s (client), runner klt %s." % (
            eng, run["backend"] or "backend not recorded", g(run["engine_host"], "%s"), g(run["instance_type"], "%s"), pin,
            g(run["client_klt_version"], "%s"), g(run["runner_klt_version"], "%s")),
        "- **PDK / OSDI pins (what the run loaded, against `sim/pins.json`)**: %s" % pins_line(run),
        "- **Commit**: `%s` of this repository%s. Run on %s at %s." % (prov["commit"], " (replayed from the saved report; not recorded there)" if prov.get("replay") else "", prov["host"], prov["date"]),
        "- **klt status**: %s, %s corner(s) reported.%s" % (g(run["status"], "%s"), g(run["corner_count"], "%s"), status_detail),
        "",
    ]
    if pre_method and prov["tables"] == "full" and run["corners"]:
        extra = pre_method(run["corners"][0])
        if extra:
            head += [extra, ""]
    head += [method, "## Corners", ""]
    body = []
    for c in run["corners"]:
        body += corner_block(c, verdicts[c["corner_id"]], prov["tables"])
        body += ["---", ""]
    return "\n".join(head + body[:-2]).rstrip("\n") + "\n"


# ---------------------------------------------------------------------------------------------- grade and record commands
def record_provenance(a, parse_report, netlists, template, generator):
    """What `record` states about where a run came from: the run directory's request, body and report
    (their paths as written into the record, and sha256), the commit, and -- unless --replay, which
    has no current file to claim -- the current sha256 of every netlist the result is about.
    `netlists` is [(run key, repo-relative path, the file as the refusal names it, what a result is
    about)]. A fresh record is refused (SystemExit) when the report's `netlist_closure` records no
    sha256 for one of them, or one other than the current file's: a missing hash is never written as
    `n/a` beside a result. Returns (run, prov)."""
    d = Path(a.dir).resolve()
    request = json.loads((d / "request.json").read_text()) if (d / "request.json").is_file() else None
    run = parse_report(load_report(d / a.report), request)
    replay = bool(a.replay)
    now = dict.fromkeys(n[0] for n in netlists)    # None: a replay has no current file to claim
    if replay:
        commit = a.commit or "unrecorded"
    else:
        commit = a.commit
        for key, path, described, about in netlists:
            now[key] = sha(ROOT / path)
            if run[key] is None or now[key] is None or now[key] != run[key]:
                raise SystemExit("the report's %s sha256 %s is not the %s (%s): not a result about %s" % (Path(path).name, run[key], described, now[key], about))
    prov = {
        "id": a.id, "label": a.label, "scope_note": a.scope_note, "commit": commit, "replay": replay,
        "host": a.host, "date": a.date, "tables": a.tables,
        "request": "%s/%s" % (a.dir_rel, "request.json"), "request_sha256": sha(d / "request.json"),
        "body": "%s/%s" % (a.dir_rel, "body.cir"), "body_sha256": sha(d / "body.cir"),
        "template_sha256": sha(template), "generator_sha256": sha(generator),
        "report": "%s/%s" % (a.dir_rel, a.report),
    }
    for key, digest in now.items():
        prov[key + "_now"] = digest                        # cp_sha256 -> cp_sha256_now: the current file's hash
    return run, prov


def cmd_grade(a, name, parse_report, grade_run, corner_note=None):
    """`grade`: every corner of the report on its own line (PASS, or FAIL and its codes, then the
    bench's `corner_note(c)` if it has one), the summary line, and with --json the parsed run and the
    verdicts. Exit 1 when a corner fails, a pin mismatches or the report holds no corner."""
    request = json.loads(Path(a.request).read_text()) if a.request else None
    run = parse_report(load_report(a.report), request)
    verdicts = grade_run(run)
    for c in run["corners"]:
        fails = verdicts[c["corner_id"]]
        print("%s: %s%s" % (c["corner_id"], "PASS" if not fails else "FAIL " + " ".join(code for code, _ in fails),
                            corner_note(c) if corner_note else ""))
    n_fail = sum(1 for x in verdicts.values() if x)
    print("%s: %d corners, %d pass, %d fail; jobs %s; pin mismatches %d" % (name, len(run["corners"]), len(run["corners"]) - n_fail, n_fail, ", ".join(run["job_ids"]) or "none", len(run["pin_mismatches"])))
    if a.json:
        Path(a.json).write_text(json.dumps({"run": run, "verdicts": verdicts}, indent=1, default=str) + "\n")
    return 1 if n_fail or run["pin_mismatches"] or not run["corners"] else 0


def cmd_record(a, name, provenance, grade_run, record_markdown):
    """`record`: the run's provenance and corners, graded; the record goes to --out (append-only: it
    must not exist) and every corner's verdict is printed. Exit 1 when a corner fails or a pin mismatches."""
    run, prov = provenance(a)
    verdicts = grade_run(run)
    out = Path(a.out)
    ensure_new(out)
    out.write_text(record_markdown(run, prov, verdicts))
    print("record: %s" % out)
    for c in run["corners"]:
        fails = verdicts[c["corner_id"]]
        print("  %s: %s" % (c["corner_id"], "PASS" if not fails else "FAIL " + " ".join(code for code, _ in fails)))
    n_fail = sum(1 for x in verdicts.values() if x)
    if run["pin_mismatches"]:
        print("%s: pin mismatch: %s" % (name, "; ".join("%s pinned %s, ran %s" % b for b in run["pin_mismatches"])))
    return 1 if n_fail or run["pin_mismatches"] else 0


def add_grade_subparser(sub, fn):
    """The `grade` subcommand the two benches share: the report, the request it came from, --json."""
    g = sub.add_parser("grade", help="grade every corner of a klt report; exit 1 if any fails")
    g.add_argument("--report", required=True)
    g.add_argument("--request", help="the request the report came from (resolves each corner's model sections)")
    g.add_argument("--json", help="also write the parsed run and verdicts here")
    g.set_defaults(fn=fn)
    return g


def add_record_subparser(sub, fn, labels):
    """The `record` subcommand the two benches share: the run directory, the record's id, stage and
    provenance (--commit unless --replay), and --out. `labels` is the bench's {stage: (label, scope note)}."""
    r = sub.add_parser("record", help="grade a run directory and write its append-only record (.md)")
    r.add_argument("--dir", required=True, help="the run directory holding request.json, body.cir and the report")
    r.add_argument("--report", default="report.json.gz")
    r.add_argument("--id", required=True)
    r.add_argument("--stage", required=True, choices=sorted(labels))
    r.add_argument("--commit", help="COMMIT or COMMIT-dirty (required unless --replay)")
    r.add_argument("--host", default="an unrecorded host")
    r.add_argument("--date", default="an unrecorded time")
    r.add_argument("--dir-rel", help="the run directory as written into the record (default: as given)")
    r.add_argument("--tables", choices=("summary", "full"), default="summary")
    r.add_argument("--replay", action="store_true", help="rebuild from the saved request and report alone")
    r.add_argument("--out", required=True)
    r.set_defaults(fn=fn)
    return r


def finish_record_args(a, ap, labels):
    """After parse_args, for the `record` subcommand only: the stage's label and scope note, the run
    directory as written into the record when --dir-rel is not given, and the one refusal --commit is
    there for (a fresh record states its commit; a replay has none to state)."""
    if a.stage not in labels:
        ap.error("unknown stage")
    a.label, a.scope_note = labels[a.stage]
    a.dir_rel = a.dir_rel or a.dir
    if not a.replay and not a.commit:
        ap.error("--commit is required unless --replay")
