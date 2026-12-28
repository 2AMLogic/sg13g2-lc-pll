#!/usr/bin/env python3
"""Method-L linear phase-domain model of the integer-N LC PLL (spec section 4).

Linearized type-II, third-order charge-pump PLL of spec section 2 row 5:
series R1-C1, shunt C2, plus one extra unloaded RC pole (R3-C3).

    L(s) = I_cp * Kvco * Z(s) / (N * s)          (Kvco in Hz/V)
    Z(s) = (1 + s R1 C1) / (s (C1 + C2) (1 + s R1 C1 C2/(C1 + C2)))
           * 1 / (1 + s R3 C3)

This is the open-loop gain (I_cp/2pi A/rad) * Z * (2pi Kvco / s) / N written
with the 2pi factors cancelled. Stdlib + numpy only. No ngspice: this is the
model that method L defines; the circuit-level run is a later issue.

The three in-band terms (reference x N^2, PFD/CP x N^2, divider/prescaler) are
*inputs*, supplied by --noise-inputs. A term with no input is reported as missing
(JSON null and a name in missing_terms), never as 0.0, so a partial result cannot
be summed as if it were complete. The VCO input is a target (spec section 4), not
measured.

The operating point is an input too: --params takes a JSON file with one entry per
field of PARAM_FIELDS, and with no file it is this model's default (DEFAULT_PARAMS,
the ratified spec values). The two are read through the same check, so the output's
method.inputs always carries the values that were used and the source given for
each. A parameters file is complete or refused (ParamsError, naming the field):
every field is required, each with a non-empty source, and each value a finite
positive number. Format:

    {"N": {"value": 50, "source": "spec section 2 row 2 fallback, at 5.0 GHz"},
     "f_ref_hz": {"value": 100e6, "source": "spec section 2 row 2 fallback"},
     ... one entry for every field of PARAM_FIELDS, except f_out_hz, which is
         optional and must equal N * f_ref when given}

The estimator settings (the jitter band, the VCO target line, the temperature) are
not operating-point parameters: they stay the constants declared below.
"""
import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
FILTER_JSON = HERE / "loop-filter.json"

# The operating-point fields, in the order method.inputs states them. f_out_hz is
# derived (N * f_ref): a file may state it, and the model checks it, but need not.
PARAM_FIELDS = ("N", "f_ref_hz", "f_out_hz", "f_c_target_hz", "f_c_band_hz", "pm_min_deg",
                "icp_design_a", "icp_range_a", "kvco_design_hz_per_v", "kvco_range_hz_per_v",
                "kvco_grid_hz_per_v", "icp_grid_a")
# [lo, hi] fields; every other list field is a grid.
PAIR_FIELDS = ("f_c_band_hz", "icp_range_a", "kvco_range_hz_per_v")

# The default operating point: spec section 2 rows 1-3, 5, 6 and section 3, as the
# document --params takes (the value the model runs at, and the source of that value).
DEFAULT_PARAMS = {
    "N": {"value": 100, "source": "spec section 2 row 3"},
    "f_ref_hz": {"value": 50e6, "source": "spec section 2 row 2"},
    "f_out_hz": {"value": 5e9, "source": "spec section 2 row 1"},
    "f_c_target_hz": {"value": 1e6, "source": "spec section 2 row 5"},
    "f_c_band_hz": {"value": [0.5e6, 2.0e6], "source": "spec section 2 row 5"},
    "pm_min_deg": {"value": 45.0, "source": "spec section 2 row 5"},
    "icp_design_a": {"value": 200e-6, "source": "spec section 2 row 6"},
    "icp_range_a": {"value": [100e-6, 400e-6], "source": "spec section 2 row 6"},
    "kvco_design_hz_per_v": {"value": 480e6, "source": "spec section 3 (geometric mid)"},
    "kvco_range_hz_per_v": {"value": [381e6, 606e6], "source": "spec section 3"},
    "kvco_grid_hz_per_v": {"value": [381e6, 430e6, 480e6, 540e6, 606e6],
                           "source": "this model: grid across spec section 3 range"},
    "icp_grid_a": {"value": [100e-6, 150e-6, 200e-6, 300e-6, 400e-6],
                   "source": "this model: grid across spec section 2 row 6 range"},
}

# Sizing recipe (design choices, not spec values): zero a factor 4 below f_c,
# second pole a factor 4 above, extra RC pole a factor 8 above, R3 = R1.
ZERO_RATIO = 4.0
POLE2_RATIO = 4.0
POLE3_RATIO = 8.0

# Method-L jitter estimator (spec section 4).
JITTER_BAND_HZ = (10e3, 10e6)
JITTER_PTS_PER_DECADE = 30
VCO_PN_DBC_HZ_AT_1MHZ = -105.0
TEMP_K = 300.15  # 27 C
K_B = 1.380649e-23

# Spec section 4's three in-band contributions. Each is an *input* to this model
# (--noise-inputs), not a constant: a term with no input is missing, never 0.0.
NOISE_INPUT_TERMS = ("reference_x_N2", "pfd_cp_x_N2", "divider_prescaler")


class NoiseInputError(ValueError):
    """An unusable --noise-inputs file: unknown term, no source, or a bad table."""


class ParamsError(ValueError):
    """An unusable --params file: an unknown or missing field, no source, or a bad value."""


def _is_number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def _positive(where, field, x):
    if not _is_number(x) or x <= 0:
        raise ParamsError("%s%s: must be a finite positive number, got %r" % (where, field, x))
    return float(x)


def _check_pair(where, field, v):
    if not isinstance(v, list) or len(v) != 2:
        raise ParamsError("%s%s: must be a list [lo, hi] of two finite positive numbers, got %r" % (where, field, v))
    lo, hi = (_positive(where, field, x) for x in v)
    if not lo < hi:
        raise ParamsError("%s%s: must be [lo, hi] with lo < hi, got %r" % (where, field, v))
    return [lo, hi]


def _check_grid(where, field, v):
    if not isinstance(v, list) or not v:
        raise ParamsError("%s%s: must be a non-empty list of finite positive numbers, got %r" % (where, field, v))
    return [_positive(where, field, x) for x in v]


def validate_params(doc, where=""):
    """Check one operating-point document; returns its method.inputs entries, copied.

    `doc` maps each field of PARAM_FIELDS to {"value": ..., "source": ...}. Every field but
    f_out_hz is required; each source is a non-empty string (spec section 4: every input states
    its source); each value is a finite positive number, and each element of a list is too. N is
    a positive integer, a [lo, hi] field is two increasing numbers, and each design value is on
    its grid (the design I_cp is the gated point). Raises ParamsError naming the field.
    """
    where = "%s: " % where if where else ""
    if not isinstance(doc, dict):
        raise ParamsError("%smust be an object keyed by field name" % where)
    unknown = sorted(k for k in doc if k not in PARAM_FIELDS)
    if unknown:
        raise ParamsError("%sunknown field %s (known: %s)" % (
            where, ", ".join(repr(k) for k in unknown), ", ".join(PARAM_FIELDS)))
    out = {}
    for field in PARAM_FIELDS:
        if field not in doc:
            if field == "f_out_hz":
                continue
            raise ParamsError("%s%s: missing; a parameters file states every field but f_out_hz" % (where, field))
        spec = doc[field]
        if not isinstance(spec, dict):
            raise ParamsError("%s%s: must be an object with value and source, got %r" % (where, field, spec))
        if "value" not in spec:
            raise ParamsError("%s%s: missing 'value'" % (where, field))
        source = spec.get("source")
        if not isinstance(source, str) or not source.strip():
            raise ParamsError(
                "%s%s: a non-empty 'source' string is mandatory (every input states its source)" % (where, field))
        value = spec["value"]
        if field == "N":
            value = int(_positive(where, field, value))
            if value != spec["value"]:
                raise ParamsError("%s%s: must be a positive integer (the division ratio), got %r" % (where, field, spec["value"]))
        elif field in PAIR_FIELDS:
            value = _check_pair(where, field, value)
        elif isinstance(value, list):
            value = _check_grid(where, field, value)
        else:
            value = _positive(where, field, value)
        out[field] = {"value": value, "source": source}
    v = {k: e["value"] for k, e in out.items()}
    for design, grid in (("icp_design_a", "icp_grid_a"), ("kvco_design_hz_per_v", "kvco_grid_hz_per_v")):
        if v[design] not in v[grid]:
            raise ParamsError("%s%s: must be one of the %s values %r, since it is the design point the gate reads; got %r"
                              % (where, design, grid, v[grid], v[design]))
    f_out = v["N"] * v["f_ref_hz"]
    source = "N * f_ref"
    if "f_out_hz" in out:
        given = out["f_out_hz"]["value"]
        if not math.isclose(given, f_out, rel_tol=1e-12, abs_tol=0.0):
            raise ParamsError("%sf_out_hz: must equal N * f_ref = %r, got %r" % (where, f_out, given))
        source += "; " + out["f_out_hz"]["source"]
    out["f_out_hz"] = {"value": f_out, "source": source}
    return {k: out[k] for k in PARAM_FIELDS}


class OperatingPoint:
    """The values the model runs at and the source given for each.

    `inputs` is the method.inputs entries for PARAM_FIELDS; `path` and `sha256` name the
    parameters file, and are None for the default.
    """

    def __init__(self, inputs, path=None, sha256=None):
        v = {k: e["value"] for k, e in inputs.items()}
        self.inputs = inputs
        self.path = path
        self.sha256 = sha256
        self.n_div = v["N"]
        self.f_ref_hz = v["f_ref_hz"]
        self.f_out_hz = v["f_out_hz"]
        self.f_c_target_hz = v["f_c_target_hz"]
        self.f_c_band_hz = tuple(v["f_c_band_hz"])
        self.pm_min_deg = v["pm_min_deg"]
        self.icp_design_a = v["icp_design_a"]
        self.icp_range_a = tuple(v["icp_range_a"])
        self.kvco_design_hz_per_v = v["kvco_design_hz_per_v"]
        self.kvco_range_hz_per_v = tuple(v["kvco_range_hz_per_v"])
        self.kvco_grid = list(v["kvco_grid_hz_per_v"])
        self.icp_grid = list(v["icp_grid_a"])

    @classmethod
    def default(cls):
        return cls(validate_params(DEFAULT_PARAMS))

    @classmethod
    def from_file(cls, path):
        try:
            raw = Path(path).read_bytes()
            doc = json.loads(raw)
        except (OSError, ValueError) as exc:
            raise ParamsError("%s: %s" % (path, exc))
        return cls(validate_params(doc, path), path, hashlib.sha256(raw).hexdigest())

    def cite(self):
        """Every value with its source, one line: for a record made at this operating point."""
        i = self.inputs

        def nums(field, scale, sep):
            return sep.join("%g" % (x / scale) for x in i[field]["value"])

        return "; ".join([
            "N = %d (%s)" % (self.n_div, i["N"]["source"]),
            "f_ref = %g MHz (%s)" % (self.f_ref_hz / 1e6, i["f_ref_hz"]["source"]),
            "f_out = %g GHz (%s)" % (self.f_out_hz / 1e9, i["f_out_hz"]["source"]),
            "f_c target %g MHz (%s)" % (self.f_c_target_hz / 1e6, i["f_c_target_hz"]["source"]),
            "f_c band %s MHz (%s)" % (nums("f_c_band_hz", 1e6, "-"), i["f_c_band_hz"]["source"]),
            "PM >= %g deg (%s)" % (self.pm_min_deg, i["pm_min_deg"]["source"]),
            "I_cp design %g uA (%s)" % (self.icp_design_a * 1e6, i["icp_design_a"]["source"]),
            "I_cp range %s uA (%s)" % (nums("icp_range_a", 1e-6, "-"), i["icp_range_a"]["source"]),
            "Kvco design %g MHz/V (%s)" % (self.kvco_design_hz_per_v / 1e6, i["kvco_design_hz_per_v"]["source"]),
            "Kvco range %s MHz/V (%s)" % (nums("kvco_range_hz_per_v", 1e6, "-"), i["kvco_range_hz_per_v"]["source"]),
            "Kvco grid %s MHz/V (%s)" % (nums("kvco_grid_hz_per_v", 1e6, "/"), i["kvco_grid_hz_per_v"]["source"]),
            "I_cp grid %s uA (%s)" % (nums("icp_grid_a", 1e-6, "/"), i["icp_grid_a"]["source"]),
        ])


DEFAULT_OP = OperatingPoint.default()

# The default operating point's values, as the module constants the model and its callers read.
N_DIV = DEFAULT_OP.n_div
F_REF_HZ = DEFAULT_OP.f_ref_hz
F_OUT_HZ = DEFAULT_OP.f_out_hz
FC_TARGET_HZ = DEFAULT_OP.f_c_target_hz
FC_BAND_HZ = DEFAULT_OP.f_c_band_hz
PM_MIN_DEG = DEFAULT_OP.pm_min_deg
ICP_DESIGN_A = DEFAULT_OP.icp_design_a
ICP_RANGE_A = DEFAULT_OP.icp_range_a
KVCO_DESIGN_HZ_PER_V = DEFAULT_OP.kvco_design_hz_per_v
KVCO_RANGE_HZ_PER_V = DEFAULT_OP.kvco_range_hz_per_v
KVCO_GRID = DEFAULT_OP.kvco_grid
ICP_GRID = DEFAULT_OP.icp_grid


def _op(op):
    return DEFAULT_OP if op is None else op


def load_noise_inputs(path):
    """Read the optional in-band noise-input file; {} when no path is given.

    Format (one entry per term of NOISE_INPUT_TERMS, all optional):

        {"pfd_cp_x_N2": {"ssb_dbc_per_hz": [[f_hz, dBc/Hz], ...],
                         "source": "where this number comes from"}}

    Each table is single-sideband phase noise **referred to the PFD input**
    (spec section 4: "reference x N^2, PFD/CP input-referred noise x N^2";
    budget line "-138 dBc/Hz referred to the PFD input"). `source` is mandatory:
    spec section 4 requires every input to state its source. Raises
    NoiseInputError on an unknown term name, a missing source or a bad table.
    """
    if not path:
        return {}
    try:
        doc = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise NoiseInputError("%s: %s" % (path, exc))
    if not isinstance(doc, dict):
        raise NoiseInputError("%s: top level must be an object keyed by term name" % path)
    out = {}
    for name, spec in doc.items():
        if name not in NOISE_INPUT_TERMS:
            raise NoiseInputError("unknown term %r (known: %s)" % (name, ", ".join(NOISE_INPUT_TERMS)))
        if not isinstance(spec, dict):
            raise NoiseInputError("%s: must be an object with ssb_dbc_per_hz and source" % name)
        source = spec.get("source")
        if not isinstance(source, str) or not source.strip():
            raise NoiseInputError(
                "%s: a non-empty 'source' string is mandatory (spec section 4: every input states its source)" % name)
        table = spec.get("ssb_dbc_per_hz")
        if not isinstance(table, list) or not table:
            raise NoiseInputError("%s: 'ssb_dbc_per_hz' must be a non-empty list of [f_hz, dBc/Hz] pairs" % name)
        pts = []
        for row in table:
            ok = (isinstance(row, (list, tuple)) and len(row) == 2
                  and all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in row))
            if not ok:
                raise NoiseInputError(
                    "%s: each ssb_dbc_per_hz entry must be [f_hz, dBc/Hz] finite numbers, got %r" % (name, row))
            if row[0] <= 0:
                raise NoiseInputError("%s: f_hz must be > 0 (the table is interpolated over log f), got %r" % (name, row[0]))
            pts.append([float(row[0]), float(row[1])])
        if any(pts[i][0] >= pts[i + 1][0] for i in range(len(pts) - 1)):
            raise NoiseInputError("%s: ssb_dbc_per_hz must be strictly increasing in f_hz" % name)
        out[name] = {"ssb_dbc_per_hz": pts, "source": source}
    return out


def _interp_ssb_dbc(table, f_hz):
    """dBc/Hz at f: linear in dB over log f, held flat beyond the end points."""
    fs = np.array([p[0] for p in table], dtype=float)
    db = np.array([p[1] for p in table], dtype=float)
    if fs.size == 1:  # a single point is a flat floor
        return np.full(np.shape(f_hz), db[0], dtype=float)
    return np.interp(np.log(np.asarray(f_hz, dtype=float)), np.log(fs), db)


def _ssb_input_summary(table):
    """One-line description of an in-band input, for the method block."""
    plane = "SSB phase noise referred to the PFD input, shaped by N^2 |L/(1+L)|^2"
    if len(table) == 1:
        return "%s; flat floor at %.1f dBc/Hz" % (plane, table[0][1])
    return "%s; %d-point table over %.4g-%.4g Hz, linear in dB over log f, flat beyond the end points" % (
        plane, len(table), table[0][0], table[-1][0])


def jitter_label(missing_terms):
    """The completeness label every jitter value carries, from the missing list."""
    tail = "VCO input is target, not measured"
    if missing_terms:
        return "method L, partial: no input for %s (reported missing, not zero); %s" % (
            ", ".join(missing_terms), tail)
    return "method L, all five section 4 terms supplied; %s" % tail


def open_loop(f_hz, flt, icp_a, kvco_hz_per_v, op=None):
    """Complex open-loop gain L(j 2 pi f) at the operating point's N."""
    op = _op(op)
    s = 2j * math.pi * np.asarray(f_hz, dtype=float)
    r1, c1, c2, r3, c3 = (flt[k] for k in ("r1_ohm", "c1_f", "c2_f", "r3_ohm", "c3_f"))
    ceq = c1 * c2 / (c1 + c2)
    z1 = (1 + s * r1 * c1) / (s * (c1 + c2) * (1 + s * r1 * ceq))
    return icp_a * kvco_hz_per_v * z1 / (1 + s * r3 * c3) / (op.n_div * s)


def phase_margin_deg(f_hz, flt):
    """PM from the factor phases (no unwrap): the 1/s^2 integrators give -180."""
    w = 2 * math.pi * f_hz
    r1, c1, c2, r3, c3 = (flt[k] for k in ("r1_ohm", "c1_f", "c2_f", "r3_ohm", "c3_f"))
    ceq = c1 * c2 / (c1 + c2)
    return math.degrees(
        math.atan(w * r1 * c1) - math.atan(w * r1 * ceq) - math.atan(w * r3 * c3)
    )


def unity_gain_hz(flt, icp_a, kvco_hz_per_v, op=None, lo=1e3, hi=1e9):
    """Unity-gain crossing of |L| by bisection on log f (|L| falls monotonically)."""
    def mag(f):
        return abs(open_loop(f, flt, icp_a, kvco_hz_per_v, op))
    if mag(lo) < 1 or mag(hi) > 1:
        return float("nan")
    llo, lhi = math.log(lo), math.log(hi)
    for _ in range(200):
        mid = 0.5 * (llo + lhi)
        if mag(math.exp(mid)) > 1:
            llo = mid
        else:
            lhi = mid
    return math.exp(0.5 * (llo + lhi))


def _shape(r1, op):
    """Filter with the zero/pole frequencies pinned relative to f_c, given R1."""
    wc = 2 * math.pi * op.f_c_target_hz
    c1 = ZERO_RATIO / (wc * r1)
    ceq = 1 / (POLE2_RATIO * wc * r1)
    c2 = ceq * c1 / (c1 - ceq)
    r3 = r1
    c3 = 1 / (POLE3_RATIO * wc * r3)
    return {"r1_ohm": r1, "c1_f": c1, "c2_f": c2, "r3_ohm": r3, "c3_f": c3}


def size_filter(op=None):
    """Type-II recipe at f_c = the operating point's f_c target; R1 solved so the exact |L| = 1 there."""
    op = _op(op)
    fc, icp_a, kvco_hz_per_v = op.f_c_target_hz, op.icp_design_a, op.kvco_design_hz_per_v

    def mag(r1):
        return abs(open_loop(fc, _shape(r1, op), icp_a, kvco_hz_per_v, op))
    lo, hi = 100.0, 1e6  # ohm; |L| rises with R1
    for _ in range(200):
        mid = math.sqrt(lo * hi)
        if mag(mid) < 1:
            lo = mid
        else:
            hi = mid
    return _shape(math.sqrt(lo * hi), op)


def check_point(f_c_hz, pm_deg, op=None):
    """Spec row 5 gate at the operating point's band and PM bound; returns the violated bounds (empty = pass)."""
    op = _op(op)
    bad = []
    lo, hi = op.f_c_band_hz
    if not (lo <= f_c_hz <= hi):  # NaN fails too
        bad.append("f_c outside [%.1f, %.1f] MHz" % (lo / 1e6, hi / 1e6))
    if not pm_deg >= op.pm_min_deg:
        bad.append("PM < %.0f deg" % op.pm_min_deg)
    return bad


def _trapz_logf(f, y):
    """Trapezoid of y df on a log-f grid: integrate y*f over ln f."""
    g = y * f
    return float(np.sum(0.5 * (g[1:] + g[:-1]) * np.diff(np.log(f))))


def jitter(flt, icp_a, kvco_hz_per_v, noise_inputs=None, op=None):
    """Method-L rms jitter: VCO target line + R1 noise + any supplied in-band term.

    L(f) = S_phi/2 (single-sideband, dBc/Hz linear). sigma_phi^2 = 2 int L df.
    A term of NOISE_INPUT_TERMS with no entry in noise_inputs is reported as None
    in sigma_phi_sq_rad2_by_term and named in missing_terms; it is never 0.0.
    """
    op = _op(op)
    noise_inputs = noise_inputs or {}
    decades = math.log10(JITTER_BAND_HZ[1] / JITTER_BAND_HZ[0])
    f = np.logspace(
        math.log10(JITTER_BAND_HZ[0]), math.log10(JITTER_BAND_HZ[1]),
        int(round(decades * JITTER_PTS_PER_DECADE)) + 1,
    )
    s = 2j * math.pi * f
    loop = open_loop(f, flt, icp_a, kvco_hz_per_v, op)
    err = np.abs(1 / (1 + loop)) ** 2  # high-pass seen by the VCO

    l_vco = 10 ** (VCO_PN_DBC_HZ_AT_1MHZ / 10) * (1e6 / f) ** 2 * err

    r1, c1, c2, r3, c3 = (flt[k] for k in ("r1_ohm", "c1_f", "c2_f", "r3_ohm", "c3_f"))
    # R1 voltage source in the series R1-C1 branch, C2 across it, CP open (unloaded).
    vx = (1 / (s * c2)) / (1 / (s * c2) + r1 + 1 / (s * c1))
    t_r1 = vx / (1 + s * r3 * c3)
    l_r1 = 0.5 * 4 * K_B * TEMP_K * r1 * np.abs(t_r1) ** 2 * (kvco_hz_per_v / f) ** 2 * err

    terms = {"vco_target_line": l_vco, "r1_thermal": l_r1}
    # In-band terms: an SSB table referred to the PFD input, shaped to the output by
    # N^2 |L/(1+L)|^2 (spec section 4 "reference x N^2, PFD/CP input-referred x N^2").
    cl = np.abs(loop / (1 + loop)) ** 2
    for name in NOISE_INPUT_TERMS:
        spec = noise_inputs.get(name)
        if spec is not None:
            l_in = 10 ** (_interp_ssb_dbc(spec["ssb_dbc_per_hz"], f) / 10)
            terms[name] = l_in * op.n_div ** 2 * cl
    var = {k: 2 * _trapz_logf(f, v) for k, v in terms.items()}
    sigma_phi = math.sqrt(sum(var.values()))
    by_term = {"vco_target_line": var["vco_target_line"], "r1_thermal": var["r1_thermal"]}
    for name in NOISE_INPUT_TERMS:
        by_term[name] = var.get(name)  # None -> JSON null: no input, NOT zero noise
    return {
        "jitter_rms_s": sigma_phi / (2 * math.pi * op.f_out_hz),
        "sigma_phi_rad": sigma_phi,
        "sigma_phi_sq_rad2_by_term": by_term,
        "missing_terms": [k for k in NOISE_INPUT_TERMS if k not in terms],
    }


def sweep(flt, noise_inputs=None, op=None):
    """f_c, PM and jitter at every (Kvco, I_cp) grid point of the operating point."""
    op = _op(op)
    noise_inputs = noise_inputs or {}
    points = []
    for icp in op.icp_grid:
        for kvco in op.kvco_grid:
            f_c = unity_gain_hz(flt, icp, kvco, op)
            pm = phase_margin_deg(f_c, flt)
            j = jitter(flt, icp, kvco, noise_inputs, op)
            points.append({
                "kvco_hz_per_v": kvco,
                "icp_a": icp,
                "f_c_hz": f_c,
                "pm_deg": pm,
                "jitter_rms_s": j["jitter_rms_s"],
                "sigma_phi_rad": j["sigma_phi_rad"],
                "sigma_phi_sq_rad2_by_term": j["sigma_phi_sq_rad2_by_term"],
                "missing_terms": j["missing_terms"],
                "jitter_label": jitter_label(j["missing_terms"]),
                "gated": icp == op.icp_design_a,
                "violations": check_point(f_c, pm, op),
            })
    return points


def method_block(noise_inputs=None, op=None):
    """The method record: every input with its value and the source it was given."""
    op = _op(op)
    noise_inputs = noise_inputs or {}
    missing = [k for k in NOISE_INPUT_TERMS if k not in noise_inputs]
    lo, hi = op.f_c_band_hz
    method = {
        "method": "L (linear phase-domain model), spec/target-spec.md section 4",
        "jitter_label": jitter_label(missing),
        "missing_terms": missing,
        "model": "L(s) = I_cp*Kvco*Z(s)/(N*s); Z = (R1-C1 || C2) then unloaded R3-C3 low-pass",
        "assumptions": [
            "R3-C3 is an unloaded RC after the first stage (no loading of C2 node by R3)",
            "R3 = R1 by sizing choice; R3 thermal noise is not included",
            "first-order: no in-loop peaking beyond L(s), no sampling-time effects, no CP nonlinearity",
            "supply/substrate coupling into the tank is not modelled (graded post-layout)",
            "the three in-band terms are taken at one reference plane, the PFD input, and shaped"
            " to the output by N^2 |L/(1+L)|^2; for divider/prescaler that plane is a reading of"
            " spec section 4 ('divider/prescaler jitter'), which does not fix one (#252)",
            "a term with no input is missing, not zero: its true contribution is unknown",
        ],
        "inputs": {
            **{k: op.inputs[k] for k in PARAM_FIELDS},
            "vco_phase_noise": {
                "value": "1/f^2 line through %.0f dBc/Hz @ 1 MHz" % VCO_PN_DBC_HZ_AT_1MHZ,
                "source": "spec section 4 / sg13g2-vco row 4 TARGET; target, not measured",
            },
            "r1_thermal_noise": {"value": "4kT*R1, T = %.2f K" % TEMP_K, "source": "spec section 4"},
            **{
                name: {
                    "value": _ssb_input_summary(noise_inputs[name]["ssb_dbc_per_hz"]),
                    "ssb_dbc_per_hz": noise_inputs[name]["ssb_dbc_per_hz"],
                    "source": noise_inputs[name]["source"],
                }
                for name in NOISE_INPUT_TERMS if name in noise_inputs
            },
        },
        "estimator": {
            "band_hz": list(JITTER_BAND_HZ),
            "points_per_decade": JITTER_PTS_PER_DECADE,
            "integration": "trapezoid on log f",
            "sigma_phi_sq": "2 * integral L(f) df",
            "sigma_t": "sigma_phi / (2 pi f_out)",
        },
        "gate": "exit non-zero if any Kvco in the design range at I_cp = %g uA has f_c outside %s MHz"
                " or PM < %g deg; other grid points are reported and flagged, not gated"
                % (op.icp_design_a * 1e6, json.dumps([lo / 1e6, hi / 1e6]), op.pm_min_deg),
    }
    if op.path is not None:
        method["params"] = {"path": op.path, "sha256": op.sha256}
    return method


def run(flt, noise_inputs=None, op=None):
    op = _op(op)
    noise_inputs = noise_inputs or {}
    points = sweep(flt, noise_inputs, op)
    gated = [p for p in points if p["gated"]]
    f_c = unity_gain_hz(flt, op.icp_design_a, op.kvco_design_hz_per_v, op)
    return {
        "method": method_block(noise_inputs, op),
        "loop_filter": flt,
        "design_point": {
            "kvco_hz_per_v": op.kvco_design_hz_per_v,
            "icp_a": op.icp_design_a,
            "f_c_hz": f_c,
            "pm_deg": phase_margin_deg(f_c, flt),
        },
        "points": points,
        "flagged_outside_spec_not_gated": [
            {"kvco_hz_per_v": p["kvco_hz_per_v"], "icp_a": p["icp_a"], "violations": p["violations"]}
            for p in points if p["violations"] and not p["gated"]
        ],
        "gate_pass": not any(p["violations"] for p in gated),
        "gate_violations": [
            {"kvco_hz_per_v": p["kvco_hz_per_v"], "icp_a": p["icp_a"], "violations": p["violations"]}
            for p in gated if p["violations"]
        ],
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", help="write results JSON here")
    ap.add_argument("--filter", help="loop-filter JSON (default: the committed design, %s)" % FILTER_JSON)
    ap.add_argument("--write-filter", action="store_true",
                    help="re-derive the design filter and write it to --filter; with --params, --filter must be"
                         " given: the committed design is not overwritten for another operating point")
    ap.add_argument("--params", help="operating-point JSON: every field of %s (f_out_hz optional) as"
                                     " {value, source}; default: this model's constants" % ", ".join(PARAM_FIELDS))
    ap.add_argument("--noise-inputs", help="JSON file of in-band SSB phase-noise tables referred to the PFD "
                                            "input (%s), each with a mandatory source; a term with no entry is "
                                            "reported as missing, never as a 0.0" % ", ".join(NOISE_INPUT_TERMS))
    args = ap.parse_args(argv)

    if args.write_filter and args.params and not args.filter:
        print("loop_model: --write-filter with --params needs --filter: it will not overwrite the committed %s"
              " for another operating point" % FILTER_JSON, file=sys.stderr)
        return 2

    try:
        op = OperatingPoint.from_file(args.params) if args.params else DEFAULT_OP
    except ParamsError as exc:
        print("loop_model: --params: %s" % exc, file=sys.stderr)
        return 2

    try:
        noise_inputs = load_noise_inputs(args.noise_inputs)
    except NoiseInputError as exc:
        print("loop_model: --noise-inputs: %s" % exc, file=sys.stderr)
        return 2

    filter_path = Path(args.filter) if args.filter else FILTER_JSON
    if args.write_filter:
        flt = size_filter(op)
        doc = {
            "design_point": {"n": op.n_div, "f_ref_hz": op.f_ref_hz, "f_c_hz": op.f_c_target_hz,
                             "kvco_hz_per_v": op.kvco_design_hz_per_v, "icp_a": op.icp_design_a},
            "topology": "series R1-C1, shunt C2, unloaded R3-C3 pole; spec section 2 row 5",
            "sizing": {"zero_ratio": ZERO_RATIO, "pole2_ratio": POLE2_RATIO, "pole3_ratio": POLE3_RATIO, "r3": "R1"},
            **flt,
        }
        filter_path.write_text(json.dumps(doc, indent=2) + "\n")
    flt = {k: v for k, v in json.loads(filter_path.read_text()).items()
           if k in ("r1_ohm", "c1_f", "c2_f", "r3_ohm", "c3_f")}

    res = run(flt, noise_inputs, op)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(res, indent=2, allow_nan=True) + "\n")
    missing = res["method"]["missing_terms"]
    tag = ("L, partial, missing " + ", ".join(missing)) if missing else "L, all five terms"
    for p in res["points"]:
        mark = "" if not p["violations"] else ("  GATE FAIL: " if p["gated"] else "  flagged: ") + "; ".join(p["violations"])
        print("Kvco %3.0f MHz/V  Icp %3.0f uA  f_c %.3f MHz  PM %5.1f deg  jitter %.3f ps (%s)%s" % (
            p["kvco_hz_per_v"] / 1e6, p["icp_a"] * 1e6, p["f_c_hz"] / 1e6, p["pm_deg"], p["jitter_rms_s"] * 1e12, tag, mark))
    if not res["gate_pass"]:
        print("GATE FAIL: design-range point(s) at I_cp = %g uA violate spec row 5" % (op.icp_design_a * 1e6),
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
