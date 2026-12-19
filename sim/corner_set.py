"""The spec C-grid corner set, in one place.

`spec/target-spec.md` §"How to read this file" says the corner set "is defined
once in §Corner set"; `spec/target-spec.md` §Corner set defines it. This module
is that one definition for the `klt sim` request generators: the stage-1 device
axes, the temperature axis, the stage-1 and stage-2 supplies, and the DR-004
`SLOW`/`TYP`/`FAST` bundles together with the corner `.lib` file and section
name each device family uses.

A generator states only which device families its circuit contains — the charge
pump holds HV MOS alone, the prescaler chain HBT plus poly resistors, the
loop-power body MOS + MIM + HBT — and keeps its own `models.pdk` string, lib
path prefix, shards, measurements and options. That string is the variant
directory name `ihp-sg13g2`, never the family alias `sg13g2`, which the batch
fleet refuses at submit while `klt sim --dry-run` reports it valid (#656);
`scripts/check_sim_request_pdk.py` guards the request files. Two shared
pieces do live here because every generator that uses them must stay in
lockstep: the MOS-only V_ctrl-variant grid both DR-007 section 3 benches
(sim/pfd, sim/pump-noise) sweep (`mos_vctrl_corners`), and the PSP103 OSDI
preload pair every HV-MOS request generator needs (`OSDI_PSP103` /
`osdi_preload`, so `psp103.osdi` and `psp103_nqs.osdi` cannot drift apart).

Several generators run under `python3 -I`, which does not put the script's own
directory on `sys.path`, so import this with an explicit entry (the pattern of
`layout/gen_integrated.py` and `scripts/gen_prescaler_vce_request.py`):

    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # the sim/ dir
    import corner_set  # noqa: E402
"""

# --- Stage 1: 135 model-grid points at V_STAGE1 (spec/target-spec.md §Corner set).
MOS = ["tt", "ss", "ff", "sf", "fs"]    # cornerMOShv.lib, 5 points
MIM = ["typ", "bcs", "wcs"]             # cornerCAP.lib, 3 points
HBT = ["typ", "bcs", "wcs"]             # cornerHBT.lib, 3 points (VCO + prescaler stage 1 use npn13G2v)

# --- Axes shared by both stages.
TEMPS = [-40, 27, 125]                  # degrees C (VCO row 11: -40 to +125)
V_STAGE1 = 3.3                          # nominal supply, V
V_STAGE2 = [2.97, 3.63]                 # the 18 stage-2 supply sub-corners' two rails, V

# --- Device family -> (corner .lib file name, .lib section-name prefix).
FAMILY = {
    "mos": ("cornerMOShv.lib", "mos_"),
    "mim": ("cornerCAP.lib", "cap_"),
    "hbt": ("cornerHBT.lib", "hbt_"),
    "res": ("cornerRES.lib", "res_"),
}

# PDK-relative prefix for those lib files. Pass an absolute prefix to the
# helpers below instead when a request needs absolute paths; either way it must
# end in the path separator.
LIB = "libs.tech/ngspice/models/"

# --- PSP103 OSDI preload shared by every HV-MOS request generator (issue #559).
# The PDK's MOS decks instantiate `pspnqs103va` cards alongside `psp103`, so
# `psp103.osdi` and `psp103_nqs.osdi` always travel together (issues #429, #451,
# #456, #466); `scripts/check_osdi_preload.py` guards that invariant.
OSDI_DIR = "$PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/"
OSDI_PSP103 = (
    OSDI_DIR + "psp103.osdi",
    OSDI_DIR + "psp103_nqs.osdi",
)


def osdi_preload(*extra):
    """A fresh `options.osdi_preload` list carrying OSDI_PSP103 plus any EXTRA
    OSDI paths or filenames (bare filenames like ``"r3_cmc.osdi"`` resolve under
    OSDI_DIR). Returns a new list so callers can safely append."""
    return list(OSDI_PSP103) + [e if "/" in e else OSDI_DIR + e for e in extra]

# --- DR-004 stage-2 bundles, in spec order. The "res" entry is the
# "poly-resistor corner of the grid point they are on" of
# spec/target-spec.md §Corner set (loop-side crossing); it reaches a request
# only for a circuit that asks for the "res" family.
BUNDLES = ["SLOW", "TYP", "FAST"]
BUNDLE = {
    "SLOW": {"mos": "ss", "mim": "wcs", "hbt": "wcs", "res": "wcs"},
    "TYP": {"mos": "tt", "mim": "typ", "hbt": "typ", "res": "typ"},
    "FAST": {"mos": "ff", "mim": "bcs", "hbt": "bcs", "res": "bcs"},
}


def lib_path(family, lib=LIB):
    """FAMILY's corner .lib path under the prefix LIB.

    lib_path("mos") == "libs.tech/ngspice/models/cornerMOShv.lib"
    """
    return lib + FAMILY[family][0]


def section(family, corner):
    """FAMILY's .lib section name at the short corner name CORNER.

    section("mos", "tt") == "mos_tt"
    """
    return FAMILY[family][1] + corner


def sections(families, lib=LIB, **corners):
    """A request's `corners.process[].sections` list for FAMILIES, in that order.

    FAMILIES names the device families the circuit contains (keys of FAMILY);
    each needs its short corner name as a keyword. Extra keywords are ignored,
    so a caller may pass a family it only sometimes asks for:

        sections(["mos", "mim", "hbt"], mos="ss", mim="wcs", hbt="wcs")
    """
    return [{"lib": lib_path(f, lib), "section": section(f, corners[f])} for f in families]


def bundle(name, families):
    """The short corner names of FAMILIES for DR-004 bundle NAME, in that order.

    bundle("SLOW", ("mos", "mim", "hbt")) == ["ss", "wcs", "wcs"]
    """
    return [BUNDLE[name][f] for f in families]


def bundle_sections(name, families, lib=LIB):
    """sections() for DR-004 bundle NAME ("SLOW" / "TYP" / "FAST")."""
    return sections(families, lib=lib, **{f: BUNDLE[name][f] for f in families})


def bundle_corners(family):
    """FAMILY's short corner names across SLOW / TYP / FAST, in spec order.

    bundle_corners("mos") == ["ss", "tt", "ff"]
    """
    return [BUNDLE[b][family] for b in BUNDLES]


# --- The MOS-only V_ctrl-variant grid the two DR-007 section 3 benches sweep: sim/pfd (the PFD
# charge-vs-delay bench) and sim/pump-noise (the method-N charge-pump noise bench) pair corner for
# corner on (process, temperature, VDD, V_ctrl), so the grid is stated once here. Both hold HV MOS
# alone, so the MIM and HBT axes of the 135-point grid do not touch them; V_ctrl is a `corners.variants`
# axis, a stated parameter (gate G4 open), never the VCO's lock point.
STAGES = {"request-stage1.json": 1, "request-stage2.json": 2, "request-debug.json": "debug"}
VCTRL_LIST_V = (1.65, 2.0)              # row 7's lower compliance edge, and the probe's point
VARIANT = {1.65: "vctrl_1p65", 2.0: "vctrl_2p00"}


def mos_vctrl_corners(stage, *, rails, vctrl_source, supply_waveforms=None):
    """The `corners` object of that grid for STAGE (1, 2 or 'debug'): the debug point (mos_tt, 27 C,
    V_STAGE1, V_ctrl = 2.0 V); stage 1 = MOS x TEMPS at V_STAGE1; stage 2 = the SLOW / TYP / FAST MOS
    bundles x TEMPS x V_STAGE2; every stage-1 and stage-2 point at each VCTRL_LIST_V variant. The bench
    names what is its own: RAILS, the supply pins that move as one rail (in insertion order);
    VCTRL_SOURCE, the ideal source holding the pump's output at V_ctrl; SUPPLY_WAVEFORMS, if any, the
    logic sources klt rescales with the rail (`corners.supply_waveforms`).

        mos_vctrl_corners(1, rails=("VDD", "VHI"), vctrl_source="VCTRL")
    """
    supplies = {r: ([V_STAGE1] if stage in (1, "debug") else list(V_STAGE2)) for r in rails}
    if stage == "debug":
        cs = {"process": [section("mos", "tt")], "supply_v": supplies, "temperature_c": [27],
              "variants": [{"name": VARIANT[2.0], "sources": {vctrl_source: 2.0}}]}
    else:
        cs = {"supply_v": supplies, "temperature_c": list(TEMPS),
              "variants": [{"name": VARIANT[v], "sources": {vctrl_source: v}} for v in VCTRL_LIST_V]}
        if stage == 1:
            # the .lib section names (mos_tt, ...), not the short corner names MOS carries
            cs["process"] = [section("mos", m) for m in MOS]
        else:
            cs["process"] = [{"name": b, "sections": [section("mos", BUNDLE[b]["mos"])]} for b in BUNDLES]
    if supply_waveforms:
        cs["supply_waveforms"] = list(supply_waveforms)
    return cs


def unit_count(cs):
    """The units of a `corners` object: process x VDD rail x temperature, times its variants when it has
    that axis. Stage 1 = 5 x 1 x 3 x 2 = 30, stage 2 = 3 x 2 x 3 x 2 = 36, the debug point 1."""
    n = len(cs["process"]) * len(cs["supply_v"]["VDD"]) * len(cs["temperature_c"])
    return n * len(cs["variants"]) if "variants" in cs else n
