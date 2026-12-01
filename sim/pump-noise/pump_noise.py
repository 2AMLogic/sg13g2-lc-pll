#!/usr/bin/env python3
"""The method-N charge-pump noise bench (DR-007 section 3, issue #253): the deck's analysis
steps and measurements, the `klt sim` report parser, the grader, the record writer and the
DR-007 section 3 conversion that turns one corner's four steering-state spectra into the
method-L model's `pfd_cp_x_N2` input. Stdlib only; run it with `python3 -I`.

Method N covers the **charge pump only**. The pump is current-steering, so each steering state
DR-007 section 3 names has a DC operating point and ngspice's small-signal `.noise` can be
taken about it, with the output held at V_ctrl by an ideal source:

    both  UP and DN asserted (the reset-overlap state of t_on in lock)
    up    UP only (the sourcing leg alone)          dn   DN only (the sinking leg alone)
    off   neither (both tails dumped)

The quantity is the pump's short-circuit output current noise at VOUT, read as an amplitude
density i_n in A/sqrt(Hz) through a 0 V sense and a 1 V/A CCVS (S_i = i_n^2). The units are
calibrated in every run against sqrt(4kTR) of a 1 kohm resistor at the run's temperature.

The grader refuses a corner whose calibration is off, whose legs are not both conducting beside
the residual (a small residual alone does not pass: the both-dumped state also reads small), or
whose asserted-state spectra read like the dumped state.

The conversion is DR-007 section 3, with I_eff, T_ref and the state durations as explicit,
sourced inputs; a corner without them is **missing, never 0.0**:

    S_phi,in(f) = [d_both S_both + d_up S_up + d_dn S_dn + d_off S_off] x (2 pi / I_eff)^2
    L_in(f)     = S_phi,in(f) / 2            dBc/Hz = 10 log10(L_in(f))

    python3 -I sim/pump-noise/pump_noise.py grade  --report REPORT.json[.gz]
    python3 -I sim/pump-noise/pump_noise.py record --dir RUN_DIR --id ID --stage debug|1|2 --out RECORD.md
    python3 -I sim/pump-noise/pump_noise.py convert --report REPORT.json[.gz] --inputs INPUTS.json \
        --corner CORNER_ID --out noise-inputs.json [--details conversion.json]
"""
import argparse
import gzip
import json
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SIM = HERE.parent
ROOT = SIM.parent
sys.path.insert(0, str(SIM))
import ngpin  # noqa: E402  (the simulator pin check, computed from the report and sim/pins.json)
import record_util as ru  # noqa: E402  (append-only guard, deterministic report archive)

# ---- the deck, as gen_requests.py renders it and as the parser expects the report to read.
# state -> (copy suffix, CCVS output node, bias source, steering (UP, DN) on the cp instance)
STATES = (
    ("both", "B", "nb", "IREF_B", ("hi", "hi")),
    ("up", "U", "nu", "IREF_U", ("hi", "lo")),
    ("dn", "D", "nd", "IREF_D", ("lo", "hi")),
    ("off", "Z", "nz", "IREF_Z", ("lo", "lo")),
)
STATE_NAMES = tuple(s[0] for s in STATES)
CAL = ("cal", "nrcal", "ICAL")           # the 1 kohm calibration through the unity VCVS
OP_STEP = "op"
RCAL_OHM = 1e3
UNIT_A = "A/sqrt(Hz)"
UNIT_V = "V/sqrt(Hz)"
VCTRL_NOMINAL_V = 1.65                   # the body's value; the request's variants axis overrides it
VCTRL_LIST_V = (1.65, 2.0)               # row 7's lower compliance edge, and the probe's point
VARIANT = {1.65: "vctrl_1p65", 2.0: "vctrl_2p00"}
IREF_A = 20e-6                           # I_cp ~ 200 uA, spec row 6 typical
IREF_SPICE = "%gu" % (IREF_A * 1e6)      # as the body writes it
CP_NETLIST = "design/netlist/cp.spice"

# ---- DR-007 section 5 field 4: `.noise`, 10 kHz-10 MHz, points per decade.
F_LO_HZ, F_HI_HZ, PTS_PER_DECADE = 1e4, 1e7, 10
NOISE_ARGS = "dec %d %g %g" % (PTS_PER_DECADE, F_LO_HZ, F_HI_HZ)
NOISE_ARGS_DISPLAY = "dec %d 1e%d 1e%d" % (PTS_PER_DECADE, round(math.log10(F_LO_HZ)), round(math.log10(F_HI_HZ)))

# ---- physical constants and grader bands. Every band states its basis where it is used.
K_B = 1.380649e-23                       # Boltzmann constant, J/K (exact, SI 2019)
C_TO_K = 273.15
CAL_REL_TOL = 1e-3                       # the debug run reads 6e-8 off; a wrong temperature or units is off by >= 12 %
CAL_TEMP_TOL_K = 1.0
LEG_MIN_A, LEG_MAX_A = 100e-6, 400e-6    # spec row 6 design range, the cp-dc C-grid limits
OFF_FRAC = 0.01                          # both-dumped: below 1 % of the smaller leg
RESIDUAL_FRAC = 0.02                     # both-asserted net vs the single-leg sum: within 2 % (row 7's band)
LIVE_FACTOR = 10.0                       # an asserted state reads >= 10 x the dumped state (20 dB)
TOTAL_REL_TOL = 0.05                     # ngspice's own band integral vs the trapezoid of the 31 points (0.2 % seen)
T_REF_S = 20e-9                          # 50 MHz reference, spec row 2
DURATION_SUM_REL_TOL = 1e-3
TERM = "pfd_cp_x_N2"
DURATIONS = ("both_s", "up_s", "dn_s", "off_s")  # the inputs file's keys, in STATE_NAMES order
SCOPE = "charge pump only; PFD edge jitter excluded (method T)"
DR = "DR-007 section 3"


def n_points():
    """Points on the decade grid, inclusive of both ends (31 at 10 per decade over three decades)."""
    return int(round(PTS_PER_DECADE * math.log10(F_HI_HZ / F_LO_HZ))) + 1


def freq_grid():
    """The swept frequencies, Hz: 10 kHz, 10^(4+k/10), ..., 10 MHz."""
    return [F_LO_HZ * 10.0 ** (k / PTS_PER_DECADE) for k in range(n_points())]


def f_index(f_hz):
    """Index of a decade-grid frequency in the spectrum (10 kHz -> 0, 1 MHz -> 20, 10 MHz -> 30)."""
    k = PTS_PER_DECADE * math.log10(f_hz / F_LO_HZ)
    i = int(round(k))
    if abs(k - i) > 1e-9 or not 0 <= i < n_points():
        raise ValueError("%g Hz is not on the %g-%g Hz, %d/decade grid" % (f_hz, F_LO_HZ, F_HI_HZ, PTS_PER_DECADE))
    return i


# ---------------------------------------------------------------------------------------------- request
def analysis_steps():
    """The `analysis_steps[]` of every pump-noise request: one op, then one `.noise` per state and
    for the calibration. The four states share one deck so the corner count is unchanged."""
    op = {"name": OP_STEP, "analysis": {"kind": "op", "args": ""}, "measurements": [
        {"name": "i_%s" % s, "expr": "i(VSENSE_%s)" % suf, "unit": "A"} for s, suf, _, _, _ in STATES]}
    steps = [op]
    for s, _, node, src, _ in STATES:
        steps.append({"name": s, "analysis": {"kind": "noise", "args": "v(%s) %s %s" % (node, src, NOISE_ARGS)},
                      "measurements": [{"name": "total", "expr": "onoise_total", "unit": "A"}]})
    steps.append({"name": CAL[0], "analysis": {"kind": "noise", "args": "v(%s) %s %s" % (CAL[1], CAL[2], NOISE_ARGS)},
                  "measurements": [{"name": "total", "expr": "onoise_total", "unit": "V"}]})
    return steps


def spectrum_measurement_name(state, k):
    return "%s_n%02d" % (state, k)


def spectrum_measurements():
    """The derived `measurements[]`: every spectrum point of every state, by `<step>.spectrum.` reference."""
    out = []
    for s, _, _, _, _ in STATES:
        out += [{"name": spectrum_measurement_name(s, k), "expr": "%s.spectrum.onoise_spectrum[%d]" % (s, k), "unit": UNIT_A}
                for k in range(n_points())]
    out += [{"name": spectrum_measurement_name(CAL[0], k), "expr": "%s.spectrum.onoise_spectrum[%d]" % (CAL[0], k), "unit": UNIT_V}
            for k in range(n_points())]
    return out


def process_sections(request):
    """Every `.lib` section name a request's `corners.process` asks for, bare or bundled. klt passes a
    bare name through opaquely, so a typo or a short corner name reaches the fleet and fails every
    corner at the `.lib` card; the run script checks each against the model library first."""
    out = []
    for p in (request.get("corners") or {}).get("process") or []:
        if isinstance(p, str):
            out.append(p)
        else:
            out += [e if isinstance(e, str) else e.get("section") for e in p.get("sections") or []]
    return [s for s in out if s]


def options(keep_artifacts):
    return {
        # 90 s per corner: the serial bound 90 x 36 + 120 s stays under the fleet's 3600 s whole-job ceiling
        # (a corner took 0.5 s of ngspice on the fleet in the debug run).
        "timeout_s": 90, "keep_artifacts": keep_artifacts, "stage_model_inputs": True,
        "ngspice_init": ["set ngbehavior=hsa", "unset sqrnoise"],
        "osdi_preload": ["$PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/psp103.osdi",
                         "$PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/psp103_nqs.osdi"],
    }


# ---------------------------------------------------------------------------------------------- parser
def load_report(path):
    """The klt report envelope at PATH, plain JSON or the .gz `--report-out` writes."""
    raw = Path(path).read_bytes()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw)


def _num(x):
    """x as a finite float, or None."""
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return None
    return float(x) if math.isfinite(x) else None


def _supply(corner, name):
    for k, v in (corner.get("supply_v") or {}).items():
        if str(k).lower() == name.lower():
            return _num(v)
    return None


def _closure_sha(env, suffix):
    """sha256 of the netlist-closure entry whose path ends with SUFFIX, or None."""
    for e in env.get("netlist_closure") or []:
        if str(e.get("path") or "").endswith(suffix):
            return e.get("sha256")
    return None


def job_ids(rep):
    """The fleet job id(s) a report records: `environment.remote.job_id`, or every shard's."""
    rem = (rep.get("environment") or {}).get("remote") or {}
    if isinstance(rem, dict):
        fleet = rem.get("fleet") or []
        ids = [f.get("job_id") for f in fleet if f.get("job_id")]
        ids += [rem.get("job_id")] if rem.get("job_id") else []
        return list(dict.fromkeys(ids))
    return []


def parse_corner(c):
    """One report corner as the grader and the record see it. Missing readings are None, never 0."""
    m = {x["name"]: x for x in c.get("measurements") or []}
    raw = {s: _num(m.get("%s.i_%s" % (OP_STEP, s), {}).get("value")) for s in STATE_NAMES}
    spec = {s: [_num(m.get(spectrum_measurement_name(s, k), {}).get("value")) for k in range(n_points())]
            for s in STATE_NAMES}
    spec[CAL[0]] = [_num(m.get(spectrum_measurement_name(CAL[0], k), {}).get("value")) for k in range(n_points())]
    return {
        "corner_id": c.get("corner_id", "?"),
        "process": c.get("process"),
        "sections": [],
        "temperature_c": _num(c.get("temperature_c")),
        "supply_v": dict(c.get("supply_v") or {}),
        "vctrl_v": _supply(c, "VCTRL"),
        "status": c.get("status"),
        "diagnostics": [{"severity": d.get("severity"), "code": d.get("code"), "message": d.get("message")}
                        for d in c.get("diagnostics") or [] if isinstance(d, dict)],
        "noise_representation": c.get("noise_representation"),
        "raw": raw,
        "i_up": raw["up"],
        "i_dn": -raw["dn"] if raw["dn"] is not None else None,
        "residual": raw["both"],
        "i_off": raw["off"],
        "spec": spec,
        "total": {s: _num(m.get("%s.total" % s, {}).get("value")) for s in STATE_NAMES + (CAL[0],)},
    }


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


def _sections(secs, process):
    name = str(process).lower() if process is not None else ""
    if name in secs:
        return [secs[name]]
    for key in sorted(secs):
        if key.endswith(name) or name.endswith(key):
            return [secs[key]]
    return [str(process)] if process is not None else []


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


def parse_report(rep, request=None):
    """The run-level provenance of a report and its corners, parsed. With the request the corners
    came from, each corner's model sections are resolved from its process name."""
    env = rep.get("environment") or {}
    prov = rep.get("provenance") or {}
    rem = env.get("remote") or {}
    if not isinstance(rem, dict):
        rem = {}
    fleet = rem.get("fleet") or []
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
        "runner_klt_version": rem.get("runner_klt_version") or next((f.get("runner_klt_version") for f in fleet if f.get("runner_klt_version")), None),
        "client_klt_version": rem.get("client_klt_version") or prov.get("klt_version"),
        "instance_type": rem.get("instance_type") or ", ".join(str(f.get("instance_type")) for f in fleet if f.get("instance_type")) or None,
        "runner_compatibility": rem.get("runner_compatibility"),
        "netlist_sha256": env.get("netlist_sha256"),
        "cp_sha256": _closure_sha(env, CP_NETLIST),
        "models_lib_sha256": env.get("models_lib_sha256"),
        "pins_used": pins_used(rep),
        "pin_mismatches": pin_mismatches(rep),
    }
    secs = sections_map(request)
    run["corners"] = []
    for c in rep.get("corners") or []:
        pc = parse_corner(c)
        pc["sections"] = _sections(secs, pc["process"])
        pc["cp_sha256"] = run["cp_sha256"]
        run["corners"].append(pc)
    return run


# ---------------------------------------------------------------------------------------------- grader
def cal_expected(temperature_c):
    """sqrt(4 k_B T R) in V/sqrt(Hz) for the 1 kohm calibration at temperature_c."""
    return math.sqrt(4.0 * K_B * (temperature_c + C_TO_K) * RCAL_OHM)


def cal_temperature_fit(cal):
    """The temperature at which the 1 kohm resistor's 4kTR equals the mean squared reading, K."""
    vals = [v for v in cal if v is not None]
    if not vals:
        return None
    return sum(v * v for v in vals) / len(vals) / (4.0 * K_B * RCAL_OHM)


def _check_calibration(c, fails):
    cal = c["spec"][CAL[0]]
    t = c["temperature_c"]
    if c["noise_representation"] not in (None, "amplitude"):
        fails.append(("CALIBRATION_UNITS", "report says noise_representation = %r: the spectra are power densities, not amplitudes (sqrnoise?)" % c["noise_representation"]))
        return False
    if t is None or any(v is None or v <= 0 for v in cal):
        fails.append(("CALIBRATION_UNITS", "the 1 kohm calibration reading is missing or non-positive; the units of every other number are unfixed"))
        return False
    exp = cal_expected(t)
    worst = max(abs(v / exp - 1.0) for v in cal)
    if worst <= CAL_REL_TOL:
        return True
    power = exp * exp
    if all(abs(v / power - 1.0) <= CAL_REL_TOL for v in cal):
        fails.append(("CALIBRATION_UNITS", "the 1 kohm calibration reads %.6g, the POWER density 4kTR at %.2f K, not the amplitude density sqrt(4kTR) = %.6g V/sqrt(Hz): the other spectra are squared too (units not stated as read)" % (cal[f_index(1e4)], t + C_TO_K, exp)))
        return False
    t_fit = cal_temperature_fit(cal)
    if abs(t_fit - (t + C_TO_K)) > CAL_TEMP_TOL_K and max(abs(v / cal[0] - 1.0) for v in cal) <= CAL_REL_TOL:
        fails.append(("CALIBRATION_TEMPERATURE", "the 1 kohm calibration reads %.6g V/sqrt(Hz), i.e. 4kTR at %.2f K, but the corner is %.2f K (expected %.6g): calibration at the wrong temperature" % (cal[f_index(1e4)], t_fit, t + C_TO_K, exp)))
        return False
    fails.append(("CALIBRATION_MISMATCH", "the 1 kohm calibration is off sqrt(4kTR) at %.2f K (expected %.6g V/sqrt(Hz)) by up to %.3g %% over the band" % (t + C_TO_K, exp, worst * 100)))
    return False


def _check_spectra(c, fails):
    ok = True
    for s in STATE_NAMES + (CAL[0],):
        bad = [k for k, v in enumerate(c["spec"][s]) if v is None]
        if bad:
            fails.append(("SPECTRUM_INCOMPLETE", "%s: %d of %d spectrum points missing (first index %d)" % (s, len(bad), n_points(), bad[0])))
            ok = False
    return ok


def _check_legs(c, fails):
    i_up, i_dn, res, i_off = c["i_up"], c["i_dn"], c["residual"], c["i_off"]
    if i_up is None or i_dn is None or res is None or i_off is None:
        fails.append(("DC_INCOMPLETE", "the per-leg DC currents are missing (I_up %s, I_dn %s, residual %s, both-dumped %s)" % (i_up, i_dn, res, i_off)))
        return False
    legs_ok = True
    if not LEG_MIN_A <= i_up <= LEG_MAX_A:
        fails.append(("LEG_UP_LEVEL", "I_up = %+.4g A with UP asserted alone (expected %g to %g A, spec row 6 design range)%s"
                      % (i_up, LEG_MIN_A, LEG_MAX_A, ": the copy sinks, UP/DN polarity reversed?" if i_up < 0 else "")))
        legs_ok = False
    if not LEG_MIN_A <= i_dn <= LEG_MAX_A:
        fails.append(("LEG_DN_LEVEL", "I_dn = %+.4g A with DN asserted alone (expected %g to %g A, spec row 6 design range)%s"
                      % (i_dn, LEG_MIN_A, LEG_MAX_A, ": the copy sources, DN/UP polarity reversed?" if i_dn < 0 else "")))
        legs_ok = False
    # The residual is checked whatever the legs read: a reversed copy also breaks the sum.
    if abs(res - (i_up - i_dn)) > RESIDUAL_FRAC * min(abs(i_up), abs(i_dn)):
        fails.append(("RESIDUAL_CONSISTENT", "the both-asserted net current %.4g A differs from I_up - I_dn = %.4g A by more than 2 %% of the smaller leg" % (res, i_up - i_dn)))
    if legs_ok and abs(i_off) > OFF_FRAC * min(i_up, i_dn):
        fails.append(("OFF_STATE_DUMPED", "the neither-asserted copy reads %.4g A at VOUT (limit %g A, 1 %% of the smaller leg): its legs are not both dumped" % (i_off, OFF_FRAC * min(i_up, i_dn))))
    return legs_ok


def _check_live(c, fails):
    off = c["spec"]["off"]
    if any(v is None for v in off):
        return
    for s in ("both", "up", "dn"):
        spec = c["spec"][s]
        if any(v is None for v in spec):
            continue
        dead = [k for k in range(n_points()) if not (spec[k] > 0 and spec[k] >= LIVE_FACTOR * off[k])]
        if dead:
            fails.append(("%s_STATE_LIVE" % s.upper(),
                          "S_%s is below %g x S_off at %d of %d points (first at index %d, %.4g against %.4g A/sqrt(Hz)): the %s copy reads like the dumped state%s"
                          % (s, LIVE_FACTOR, len(dead), n_points(), dead[0], spec[dead[0]], off[dead[0]], s,
                             " (both legs dumped in the 'both asserted' copy?)" if s == "both" else "")))


def _check_total(c, fails):
    """ngspice integrates each spectrum itself (`onoise_total`, an rms over the swept band). Its
    square against the trapezoid of the 31 reported points: a mismatch means the points read are
    not the spectrum the step produced."""
    for s in STATE_NAMES:
        tot, integ = c["total"][s], band_integral(c["spec"][s])
        if tot is None or not integ:
            continue
        if abs(tot * tot / integ - 1.0) > TOTAL_REL_TOL:
            fails.append(("TOTAL_INCONSISTENT", "%s: ngspice's onoise_total^2 = %.6g against %.6g A^2 from the 31 reported points (tolerance %g %%)" % (s, tot * tot, integ, TOTAL_REL_TOL * 100)))


def grade_corner(c):
    """The named checks a corner fails, as (code, message) pairs; empty means the corner is a result.
    A corner klt itself could not run reports CORNER_ERROR alone."""
    if c["status"] != "pass":
        diags = "; ".join("%s %s" % (d["code"], (d["message"] or "").splitlines()[0][:160]) for d in c["diagnostics"] if d["code"]) or "no diagnostics"
        return [("CORNER_ERROR", "klt reports status %s: %s" % (c["status"], diags))]
    fails = []
    cal_ok = _check_calibration(c, fails)
    spec_ok = _check_spectra(c, fails)
    legs_ok = _check_legs(c, fails)
    if cal_ok and spec_ok and legs_ok:
        _check_total(c, fails)
        _check_live(c, fails)
    return fails


def grade(run):
    """{corner_id: [(code, message), ...]} for every corner of a parsed run."""
    return {c["corner_id"]: grade_corner(c) for c in run["corners"]}


# ---------------------------------------------------------------------------------------------- derived numbers
def band_integral(spec, f=None):
    """integral of S df in A^2 over the swept band, S an amplitude density on the decade grid:
    trapezoid in log f with S interpolated as a power of f between points (exact for 1/f^a)."""
    f = f or freq_grid()
    pts = [(fi, si * si) for fi, si in zip(f, spec) if si is not None]
    if len(pts) < 2:
        return None
    total = 0.0
    for (f0, s0), (f1, s1) in zip(pts, pts[1:]):
        r = math.log(f1 / f0)
        a = math.log(s1 / s0) / r if s0 > 0 and s1 > 0 else 0.0
        if s0 <= 0 or s1 <= 0:
            seg = 0.5 * (s0 + s1) * (f1 - f0)
        elif abs(a + 1.0) < 1e-9:
            seg = s0 * f0 * r
        else:
            seg = s0 * f0 * (math.exp((a + 1.0) * r) - 1.0) / (a + 1.0)
        total += seg
    return total


def corner_summary(c):
    """The numbers the record prints per corner, next to the grader's verdict."""
    t = c["temperature_c"]
    cal = c["spec"][CAL[0]]
    exp = cal_expected(t) if t is not None else None
    idx = (f_index(1e4), f_index(1e5), f_index(1e6), f_index(1e7))
    return {
        "cal_expected": exp,
        "cal_max_rel_dev": max(abs(v / exp - 1.0) for v in cal) if exp and all(v is not None for v in cal) else None,
        "cal_temperature_fit_k": cal_temperature_fit(cal) if all(v is not None for v in cal) else None,
        "at": {s: [c["spec"][s][i] for i in idx] for s in STATE_NAMES + (CAL[0],)},
        "band_a2": {s: band_integral(c["spec"][s]) for s in STATE_NAMES},
        "live_min_ratio": {s: (min(x / y for x, y in zip(c["spec"][s], c["spec"]["off"])) if all(v is not None for v in c["spec"][s] + c["spec"]["off"]) and all(v > 0 for v in c["spec"]["off"]) else None) for s in ("both", "up", "dn")},
    }


# ---------------------------------------------------------------------------------------------- conversion
class InputError(ValueError):
    """An unusable charge-balance inputs file, or a corner it does not cover."""


def _positive(d, key, where):
    v = d.get(key)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
        raise InputError("%s: %s must be a positive number, got %r" % (where, key, v))
    return float(v)


def _source(d, where):
    s = d.get("source")
    if not isinstance(s, str) or not s.strip():
        raise InputError("%s: a non-empty 'source' string is mandatory (DR-007 section 5 field 6/7)" % where)
    return s


def load_inputs(path):
    """The per-corner charge-balance inputs of the conversion (issue #519 produces them):

        {"t_ref_s": 20e-9,
         "corners": [{"corner_id": "<klt corner_id>", "vctrl_v": 2.0,
                      "i_eff": {"value_a": 183e-6, "source": "...", "tau0_ps": 945},
                      "durations": {"both_s": 3e-10, "up_s": 0.0, "dn_s": 1e-10, "off_s": 1.96e-8,
                                    "source": "..."}}]}

    `i_eff` is dQ/dtau at tau_0 and the corner's lock V_ctrl, in A, with its source record; or
    DR-007's stated approximation `{"design_icp_a": 200e-6, "error_bound_factor": (I_cp/I_eff)^2,
    "source": ...}`. The durations are the UP/DN overlap and the UP-only, DN-only and off
    intervals at charge balance; each counts once and together they make one T_ref."""
    try:
        doc = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise InputError("%s: %s" % (path, exc))
    if not isinstance(doc, dict) or not isinstance(doc.get("corners"), list):
        raise InputError("%s: top level must be an object with a 'corners' list" % path)
    t_ref = _positive(doc, "t_ref_s", path)
    out = {}
    for e in doc["corners"]:
        where = "%s: corner %r" % (path, (e or {}).get("corner_id") if isinstance(e, dict) else e)
        if not isinstance(e, dict) or not isinstance(e.get("corner_id"), str) or not e["corner_id"]:
            raise InputError("%s: needs a string 'corner_id' (the klt corner_id of the bench record)" % where)
        ie = e.get("i_eff")
        if not isinstance(ie, dict):
            raise InputError("%s: 'i_eff' must be an object" % where)
        src = _source(ie, where + " i_eff")
        if "value_a" in ie:
            i_eff = {"mode": "bench_extracted", "value_a": _positive(ie, "value_a", where + " i_eff"), "source": src,
                     "tau0_ps": ie.get("tau0_ps")}
        elif "design_icp_a" in ie:
            bound = ie.get("error_bound_factor")
            if isinstance(bound, bool) or not isinstance(bound, (int, float)) or not math.isfinite(bound) or bound < 1.0:
                raise InputError("%s: the design-I_cp approximation needs 'error_bound_factor' = (I_cp/I_eff)^2 >= 1 from the sweep" % where)
            i_eff = {"mode": "design_icp_approx", "value_a": _positive(ie, "design_icp_a", where + " i_eff"),
                     "error_bound_factor": float(bound), "source": src}
        else:
            raise InputError("%s: 'i_eff' needs 'value_a' (dQ/dtau) or 'design_icp_a' with 'error_bound_factor'" % where)
        du = e.get("durations")
        if not isinstance(du, dict):
            raise InputError("%s: 'durations' must be an object" % where)
        dsrc = _source(du, where + " durations")
        d = {}
        for key in DURATIONS:
            v = du.get(key)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
                raise InputError("%s: durations.%s must be a non-negative number of seconds, got %r" % (where, key, v))
            d[key] = float(v)
        if abs(sum(d.values()) - t_ref) > DURATION_SUM_REL_TOL * t_ref:
            raise InputError("%s: the durations sum to %.6g s, not T_ref = %.6g s (each counts once; tolerance %g %%)"
                             % (where, sum(d.values()), t_ref, DURATION_SUM_REL_TOL * 100))
        vctrl = e.get("vctrl_v")
        if isinstance(vctrl, bool) or not isinstance(vctrl, (int, float)) or not math.isfinite(vctrl):
            raise InputError("%s: 'vctrl_v' must be a number (the lock V_ctrl the inputs were taken at)" % where)
        out[e["corner_id"]] = {"t_ref_s": t_ref, "vctrl_v": float(vctrl), "i_eff": i_eff, "durations": d, "durations_source": dsrc}
    return out


def convert(spec, i_eff_a, durations_s, t_ref_s):
    """DR-007 section 3 for one corner: spec is {state: [i_n in A/sqrt(Hz)]}; durations_s is
    {state: seconds}. Returns (S_phi,in [rad^2/Hz], L_in [1/Hz], L_in [dBc/Hz])."""
    duty = {s: durations_s[s] / t_ref_s for s in STATE_NAMES}
    k = (2.0 * math.pi / i_eff_a) ** 2
    s_phi = [k * sum(duty[s] * spec[s][i] * spec[s][i] for s in STATE_NAMES) for i in range(n_points())]
    l_in = [v / 2.0 for v in s_phi]
    return s_phi, l_in, [10.0 * math.log10(v) for v in l_in]


def noise_inputs(corner, inp, bench_source):
    """The `NOISE_INPUTS` document for one corner: only `pfd_cp_x_N2`, with the source the model
    echoes back. bench_source names the bench record. Raises InputError when the inputs do not
    fit the corner (V_ctrl mismatch); the caller handles a corner with no inputs at all."""
    if abs(inp["vctrl_v"] - corner["vctrl_v"]) > 1e-9:
        raise InputError("corner %s ran at V_ctrl = %s V, its inputs at %s V: not the same operating point"
                         % (corner["corner_id"], corner["vctrl_v"], inp["vctrl_v"]))
    ie, du = inp["i_eff"], inp["durations"]
    s_phi, l_in, dbc = convert(corner["spec"], ie["value_a"], {s: du[k] for s, k in zip(STATE_NAMES, DURATIONS)}, inp["t_ref_s"])
    approx = ("design I_cp stands in for I_eff as a stated approximation; input-referred error bounded by (I_cp/I_eff)^2 = %.4g"
              % ie["error_bound_factor"]) if ie["mode"] == "design_icp_approx" else "I_eff = dQ/dtau at tau_0"
    source = ("%s; method N per %s, %s; %s = %.6g A from %s; durations both/up/dn/off = %s s from %s; "
              "T_ref = %g ns; V_ctrl = %g V; simulated, not measured; first-order estimate, its flicker part an upper bound (DR-007 Limits)"
              % (bench_source, DR, SCOPE, approx, ie["value_a"], ie["source"],
                 "/".join("%.4g" % du[k] for k in DURATIONS), inp["durations_source"],
                 inp["t_ref_s"] * 1e9, inp["vctrl_v"]))
    table = [[f, d] for f, d in zip(freq_grid(), dbc)]
    return {TERM: {"ssb_dbc_per_hz": table, "source": source}}, {
        "corner_id": corner["corner_id"], "term": TERM, "source": source, "t_ref_s": inp["t_ref_s"],
        "i_eff": ie, "durations_s": du, "duty": {s: du[k] / inp["t_ref_s"] for s, k in zip(STATE_NAMES, DURATIONS)},
        "f_hz": freq_grid(), "s_phi_in_rad2_per_hz": s_phi, "l_in_per_hz": l_in, "l_in_dbc_per_hz": dbc,
    }


def find_corner(run, corner_id):
    for c in run["corners"]:
        if c["corner_id"] == corner_id:
            return c
    raise InputError("no corner %r in the report (have: %s)" % (corner_id, ", ".join(c["corner_id"] for c in run["corners"]) or "none"))


# ---------------------------------------------------------------------------------------------- record
def _sha(path):
    p = Path(path)
    return ru.sha256_bytes(p.read_bytes()) if p.is_file() else None


def _g(x, fmt="%.6g"):
    return "n/a" if x is None else fmt % x


def _ua(x):
    return "n/a" if x is None else "%.4f" % (x * 1e6)


def _v(x):
    """Volts with at least one decimal: 2.0, 1.65."""
    t = ("%.3f" % x).rstrip("0")
    return t + "0" if t.endswith(".") else t


METHOD = """## Method (stated next to every number below; DR-007 section 3, fields per DR-007 section 5)

- **Block and netlist (field 1)**: the charge pump alone, `design/netlist/cp.spice` (checked current against `design/cp.sch` by `design/netlist.sh --check` before a fresh run), instantiated four times, once per steering state, unmodified.
- **Corner (field 2)**: HV MOS corner of `cornerMOShv.lib` (the pump holds HV MOS only, so the MIM and HBT axes of the grid do not touch it), temperature, and supply VDD = VHI.
- **Operating point (field 3)**: each copy's output held at V_ctrl by an ideal source through a noiseless 0 V sense; IREF = 20 uA per copy. `both` = UP and DN asserted (the reset-overlap state of t_on in lock), `up` = UP alone, `dn` = DN alone, `off` = neither (both tails dumped). The per-leg DC currents I_up (UP alone) and I_dn (DN alone), the both-asserted net current (the residual) and the both-dumped current are read in the same deck, corner and run. The grader requires each leg in 100-400 uA (spec row 6 design range), the dumped state below 1 % of the smaller leg, and the residual within 2 % of I_up - I_dn: a small residual on its own does not establish the steering state.
- **Analysis (field 4)**: ngspice `.noise`, 10 kHz to 10 MHz, 10 points per decade (31 points), one analysis per state in one deck, linearised about the DC operating point of that state.
- **Quantity and units (field 5)**: `onoise_spectrum` at the output of a 1 V/A CCVS fed by the 0 V sense in series with the ideal V_ctrl source, i.e. the pump's short-circuit output current noise i_n at VOUT, an **amplitude** density in A/sqrt(Hz); S_i = i_n^2. Calibrated in every run against a 1 kohm resistor read through a noiseless unity VCVS: it must give sqrt(4kTR) at the run's temperature (4.0714e-09 V/sqrt(Hz) at 27 C), not 4kTR. A corner whose calibration is off by more than 0.1 % is not a result.
- **Grader**: `sim/pump-noise/pump_noise.py`; the tripped check is named. Besides the calibration and the DC checks, each asserted state's spectrum must exceed 10 x the dumped state's at every point (a leg carrying its tail current to VOUT against a node that sees gate leakage only; the probe's both-asserted floor is above 1e-11 A/sqrt(Hz)).
- **Conversion (field 6) and the source of the durations (field 7)**: NOT APPLIED in this record. DR-007 section 3's `S_phi,in = [d_both S_both + d_up S_up + d_dn S_dn + d_off S_off] x (2 pi / I_eff)^2` needs I_eff = dQ/dtau at tau_0 and the state durations at charge balance, per corner; no record states them yet (issue #519). `pfd_cp_x_N2` is therefore **missing** for every corner here, never 0. `pump_noise.py convert` applies it once an inputs file exists.
- **Excluded (field 8)**: the PFD's own edge jitter (method T on the PFD), the loop filter (the method-L model applies the shaping; R1's thermal noise is its own model term), and the divider/prescaler (method T-div, #88). A `pfd_cp_x_N2` from this bench is a **floor**.
- **Simulator and pins (field 9)**: stated per run in the header. **Field 10**: every number here is **simulated, not measured**.
- **Not a grade**: V_ctrl is a stated parameter per corner, not the VCO's graded lock point (gate G4 open); until G4 closes no number here is a C-grid grade, and no spec row is graded. Method N is a first-order estimate whose flicker part is an upper bound (DR-007 Limits); `.noise` about the operating point ignores the switching transients at the edges of the window.
"""


def _corner_block(c, fails, summ, tables):
    t = c["temperature_c"]
    sup = ", ".join("%s = %.3f V" % (k, v) for k, v in c["supply_v"].items() if str(k).lower() != "vctrl")
    vstr = _g(c["vctrl_v"], "%.3f")
    head = "### %s" % c["corner_id"]
    verdict = "PASS" if not fails else "FAIL: " + ", ".join(code for code, _ in fails)
    L = [head, "", "**Grader: %s.** `pfd_cp_x_N2`: missing (no I_eff / duration record, #519). Simulated, not measured; not a C-grid grade until gate G4 closes." % verdict, ""]
    for code, msg in fails:
        L.append("- **%s**: %s" % (code, msg))
    L += [
        "1. Block: charge pump, `design/netlist/cp.spice` sha256 `%s`." % _g(c.get("cp_sha256"), "%s"),
        "2. Corner: %s; %s C; %s." % (" / ".join(c["sections"]) or _g(c["process"], "%s"), _g(t, "%g"), (sup + " (VDD and VHI as one rail)") if sup else "supply unrecorded"),
        "3. Operating point: four copies, outputs held at V_ctrl = %s V, IREF = 20 uA. I_up (UP alone) = %s uA; I_dn (DN alone) = %s uA; residual (both asserted, read directly) = %s uA; both-dumped = %s A." % (vstr, _ua(c["i_up"]), _ua(c["i_dn"]), _ua(c["residual"]), _g(c["i_off"])),
        "4. Analysis: ngspice `.noise`, 10 kHz to 10 MHz, 10 points per decade (31 points; `%s`), one analysis per state, linearised about that state's DC operating point." % NOISE_ARGS_DISPLAY,
        "5. Quantity: `onoise_spectrum` = i_n at VOUT, A/sqrt(Hz) (amplitude density). Calibration: 1 kohm reads %s V/sqrt(Hz) at 10 kHz against sqrt(4kTR) = %s at %.2f K; largest deviation over the band %s; the reading is 4kTR at %s K." % (
            _g(summ["at"]["cal"][0]), _g(summ["cal_expected"]), t + C_TO_K if t is not None else float("nan"),
            _g(None if summ["cal_max_rel_dev"] is None else summ["cal_max_rel_dev"] * 100, "%.2e") + (" %" if summ["cal_max_rel_dev"] is not None else ""),
            _g(summ["cal_temperature_fit_k"], "%.2f")),
        "6. Conversion inputs: none on record (see Method). Spectra i_n at 10 kHz / 100 kHz / 1 MHz / 10 MHz, A/sqrt(Hz): S_both %s; S_up %s; S_dn %s; S_off %s. Band integral of S_i df, 10 kHz-10 MHz (A^2): both %s, up %s, dn %s, off %s." % (
            " / ".join(_g(v, "%.4g") for v in summ["at"]["both"]), " / ".join(_g(v, "%.4g") for v in summ["at"]["up"]),
            " / ".join(_g(v, "%.4g") for v in summ["at"]["dn"]), " / ".join(_g(v, "%.4g") for v in summ["at"]["off"]),
            _g(summ["band_a2"]["both"], "%.4g"), _g(summ["band_a2"]["up"], "%.4g"), _g(summ["band_a2"]["dn"], "%.4g"), _g(summ["band_a2"]["off"], "%.4g")),
        "7. Source of the durations: none (#519).",
        "8. Excluded: the PFD's edge-jitter term (method T), the loop filter, the divider/prescaler (method T-div, #88).",
        "9. Simulator, job and pins: see the run header.",
        "10. Simulated, not measured.",
    ]
    if tables == "full":
        L += ["", "| f (Hz) | S_both | S_up | S_dn | S_off (A/sqrt(Hz)) | calibration (V/sqrt(Hz)) |", "|---|---|---|---|---|---|"]
        for k, f in enumerate(freq_grid()):
            L.append("| %.10g | %s | %s | %s | %s | %s |" % (f, _g(c["spec"]["both"][k], "%.6e"), _g(c["spec"]["up"][k], "%.6e"),
                                                           _g(c["spec"]["dn"][k], "%.6e"), _g(c["spec"]["off"][k], "%.6e"), _g(c["spec"]["cal"][k], "%.6e")))
    L.append("")
    return L


def _pins_line(run):
    """The record's statement of what the run loaded against `sim/pins.json` (field 9)."""
    used = list(dict.fromkeys(run["pins_used"]))
    bad = run["pin_mismatches"]
    if not used:
        return "The report records no hash of the model library or OSDI binaries it loaded: **the pins are unchecked for this run**."
    text = "Loaded, as recorded in the report: " + ", ".join("`%s` sha256 `%s`" % (n, h or "not recorded") for n, h in used) + "."
    return text + (" **MISMATCH against `sim/pins.json`: %s.**" % "; ".join("%s pinned %s, ran %s" % b for b in bad) if bad
                   else " Each is the hash `sim/pins.json` pins.")


def record_markdown(run, prov, verdicts):
    """The run's record: header, the method, one block per corner with the ten DR-007 section 5 fields."""
    n = len(run["corners"])
    n_pass = sum(1 for v in verdicts.values() if not v)
    jobs = ", ".join("`%s`" % j for j in run["job_ids"]) or "none recorded"
    pins_bad = " **The run did not load the pinned PDK files (see PDK / OSDI pins): not a result.**" if run["pin_mismatches"] else ""
    eng = ngpin.engine(run["engine_version"]) if run["engine_version"] else "not reported"
    pin = ngpin.verdict(run["engine_version"]) if run["engine_version"] else "pin not checked: no `engine_version` in the report"
    head = [
        "# pump-noise run %s: %s" % (prov["id"], prov["label"]),
        "",
        "**Result (method N, DR-007 section 3, charge pump only; simulated, not measured; no spec row graded): %d of %d corners pass the grader%s. Batch job%s %s.** Every corner's `pfd_cp_x_N2` is **missing**, never 0: the conversion has no I_eff or duration record yet (#519). %s" % (
            n_pass, n, "" if n_pass == n else " (%d fail: %s)" % (n - n_pass, ", ".join(sorted(cid for cid, v in verdicts.items() if v)) or "none"),
            "s" if len(run["job_ids"]) > 1 else "", jobs, prov["scope_note"]) + pins_bad,
        "",
        "- **V_ctrl is a stated parameter, not the VCO's graded lock point (gate G4, `sg13g2-vco`, open): until G4 closes no number here is a C-grid grade.** V_ctrl list run: %s." % (", ".join(_v(v) + " V" for v in sorted({c["vctrl_v"] for c in run["corners"] if c["vctrl_v"] is not None})) or "unrecorded"),
        "- **Request**: `%s` sha256 `%s`; circuit body `%s` sha256 `%s`, rendered from `sim/pump-noise/pump_noise.spice.tmpl` sha256 `%s` by `sim/pump-noise/gen_requests.py` sha256 `%s`; `klt sim` report `%s`." % (
            prov["request"], prov["request_sha256"], prov["body"], prov["body_sha256"], prov["template_sha256"], prov["generator_sha256"], prov["report"]),
        "- **Netlist**: `design/netlist/cp.spice` sha256 as recorded in the report's `netlist_closure`: `%s`%s." % (
            _g(run["cp_sha256"], "%s"), "" if prov.get("replay") else " (current file `%s`)" % _g(prov.get("cp_sha256_now"), "%s")),
        "- **Simulator (DR-007 section 5 field 9)**: %s on the %s, `engine_host` %s; pin check: %s. klt %s (client), runner klt %s." % (
            eng, run["backend"] or "backend not recorded", _g(run["engine_host"], "%s"), pin,
            _g(run["client_klt_version"], "%s"), _g(run["runner_klt_version"], "%s")),
        "- **PDK / OSDI pins (what the run loaded, against `sim/pins.json`)**: %s" % _pins_line(run),
        "- **Commit**: `%s` of this repository%s. Run on %s at %s." % (prov["commit"], " (replayed from the saved report; not recorded there)" if prov.get("replay") else "", prov["host"], prov["date"]),
        "- **klt status**: %s, %s corner(s) reported." % (_g(run["status"], "%s"), _g(run["corner_count"], "%s")),
        "",
        METHOD,
        "## Corners",
        "",
    ]
    body = []
    for c in run["corners"]:
        body += _corner_block(c, verdicts[c["corner_id"]], corner_summary(c), prov["tables"])
        body.append("---")
        body.append("")
    return "\n".join(head + body[:-2]).rstrip("\n") + "\n"


def _record_provenance(a):
    d = Path(a.dir).resolve()
    rep_path = d / a.report
    request = json.loads((d / "request.json").read_text()) if (d / "request.json").is_file() else None
    run = parse_report(load_report(rep_path), request)
    replay = bool(a.replay)
    pins = json.loads((SIM / "pins.json").read_text())
    osdi = ", ".join("`%s` sha256 `%s` (pinned in `sim/pins.json`)" % (pins[k]["osdi"], pins[k]["osdi_sha256"]) for k in ("psp103", "psp103_nqs"))
    if replay:
        commit = a.commit or "unrecorded"
        cp_now = None
    else:
        commit = a.commit
        cp_now = _sha(ROOT / CP_NETLIST)
        if cp_now != run["cp_sha256"]:
            raise SystemExit("the report's cp.spice sha256 %s is not the committed design/netlist/cp.spice (%s): not a result about this netlist" % (run["cp_sha256"], cp_now))
    prov = {
        "id": a.id, "label": a.label, "scope_note": a.scope_note, "commit": commit, "replay": replay,
        "host": a.host, "date": a.date, "tables": a.tables, "cp_sha256_now": cp_now,
        "request": "%s/%s" % (a.dir_rel, "request.json"), "request_sha256": _sha(d / "request.json"),
        "body": "%s/%s" % (a.dir_rel, "body.cir"), "body_sha256": _sha(d / "body.cir"),
        "template_sha256": _sha(HERE / "pump_noise.spice.tmpl"), "generator_sha256": _sha(HERE / "gen_requests.py"),
        "report": "%s/%s" % (a.dir_rel, a.report), "pins": osdi,
    }
    return run, prov


def cmd_grade(a):
    request = json.loads(Path(a.request).read_text()) if a.request else None
    run = parse_report(load_report(a.report), request)
    verdicts = grade(run)
    for c in run["corners"]:
        v = verdicts[c["corner_id"]]
        print("%s: %s" % (c["corner_id"], "PASS" if not v else "FAIL " + " ".join(code for code, _ in v)))
    n_fail = sum(1 for v in verdicts.values() if v)
    print("pump-noise: %d corners, %d pass, %d fail; jobs %s; pin mismatches %d" % (len(run["corners"]), len(run["corners"]) - n_fail, n_fail, ", ".join(run["job_ids"]) or "none", len(run["pin_mismatches"])))
    if a.json:
        Path(a.json).write_text(json.dumps({"run": run, "verdicts": verdicts}, indent=1, default=str) + "\n")
    return 1 if n_fail or run["pin_mismatches"] or not run["corners"] else 0


def cmd_record(a):
    run, prov = _record_provenance(a)
    verdicts = grade(run)
    out = Path(a.out)
    ru.ensure_new(out)
    out.write_text(record_markdown(run, prov, verdicts))
    print("record: %s" % out)
    for c in run["corners"]:
        v = verdicts[c["corner_id"]]
        print("  %s: %s" % (c["corner_id"], "PASS" if not v else "FAIL " + " ".join(code for code, _ in v)))
    n_fail = sum(1 for v in verdicts.values() if v)
    if run["pin_mismatches"]:
        print("pump-noise: pin mismatch: %s" % "; ".join("%s pinned %s, ran %s" % b for b in run["pin_mismatches"]))
    return 1 if n_fail or run["pin_mismatches"] else 0


def cmd_convert(a):
    run = parse_report(load_report(a.report))
    corner = find_corner(run, a.corner)
    inputs = load_inputs(a.inputs)
    if a.corner not in inputs:
        print("pump-noise convert: corner %s: %s is MISSING, not 0: no I_eff / duration record for it in %s (issue #519); nothing written" % (a.corner, TERM, a.inputs), file=sys.stderr)
        return 3
    fails = grade_corner(corner)
    if fails or run["pin_mismatches"]:
        print("pump-noise convert: corner %s fails the grader (%s): its spectra are not a result; nothing written" % (
            a.corner, ", ".join([code for code, _ in fails] + ["PIN_MISMATCH %s" % b[0] for b in run["pin_mismatches"]])), file=sys.stderr)
        return 2
    doc, details = noise_inputs(corner, inputs[a.corner], a.bench_source)
    Path(a.out).write_text(json.dumps(doc, indent=1) + "\n")
    print("%s: %s %s -> %s" % (a.corner, TERM, details["source"][:80], a.out))
    if a.details:
        Path(a.details).write_text(json.dumps(details, indent=1) + "\n")
    return 0


LABELS = {"debug": ("debug corner (nominal, V_ctrl = 2.0 V)", "One corner through `klt sim`: the committed debug run that precedes any C-grid submission."),
          "1": ("C-grid stage 1", "Stage 1 = MOS {tt, ss, ff, sf, fs} x T {-40, 27, 125} C at 3.300 V, each at V_ctrl {1.65, 2.0} V: the pump holds HV MOS only, so the MIM and HBT axes of the 135-point grid do not touch it. Submitted with `klt sim --backend batch --wait-for-capacity 600`; nothing ran locally."),
          "2": ("C-grid stage 2", "Stage 2 = SLOW / TYP / FAST (mos_ss / mos_tt / mos_ff for this netlist) x T {-40, 27, 125} C x supply {2.970, 3.630} V, each at V_ctrl {1.65, 2.0} V. Submitted with `klt sim --backend batch --wait-for-capacity 600`; nothing ran locally.")}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("grade", help="grade every corner of a klt report; exit 1 if any fails")
    g.add_argument("--report", required=True)
    g.add_argument("--request", help="the request the report came from (resolves each corner's model sections)")
    g.add_argument("--json", help="also write the parsed run and verdicts here")
    g.set_defaults(fn=cmd_grade)
    r = sub.add_parser("record", help="grade a run directory and write its append-only record (.md)")
    r.add_argument("--dir", required=True, help="the run directory holding request.json, body.cir and the report")
    r.add_argument("--report", default="report.json.gz")
    r.add_argument("--id", required=True)
    r.add_argument("--stage", required=True, choices=sorted(LABELS))
    r.add_argument("--commit", help="COMMIT or COMMIT-dirty (required unless --replay)")
    r.add_argument("--host", default="an unrecorded host")
    r.add_argument("--date", default="an unrecorded time")
    r.add_argument("--dir-rel", help="the run directory as written into the record (default: as given)")
    r.add_argument("--tables", choices=("summary", "full"), default="summary")
    r.add_argument("--replay", action="store_true", help="rebuild from the saved request and report alone")
    r.add_argument("--out", required=True)
    r.set_defaults(fn=cmd_record)
    c = sub.add_parser("convert", help="DR-007 section 3 conversion for one corner -> NOISE_INPUTS JSON")
    c.add_argument("--report", required=True)
    c.add_argument("--inputs", required=True, help="the charge-balance inputs file (see load_inputs)")
    c.add_argument("--corner", required=True, help="the klt corner_id")
    c.add_argument("--bench-source", required=True, help="names the bench record (path under sim/pump-noise/records/)")
    c.add_argument("--out", required=True)
    c.add_argument("--details", help="also write the conversion's inputs and S_phi / L tables here")
    c.set_defaults(fn=cmd_convert)
    a = ap.parse_args(argv)
    if a.fn is cmd_record:
        if a.stage not in LABELS:
            ap.error("unknown stage")
        a.label, a.scope_note = LABELS[a.stage]
        a.dir_rel = a.dir_rel or a.dir
        if not a.replay and not a.commit:
            ap.error("--commit is required unless --replay")
    try:
        return a.fn(a)
    except InputError as exc:
        print("pump-noise: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
