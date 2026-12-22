#!/usr/bin/env python3
"""Write the single-unit trace requests of the hot-corner stall next to this script.

  gen_hot_trace_requests.py [PDK_ROOT]

The three 60 ns requests use the ramped-start divider_corner.cir from #198 with M=12, A=4. They cover
the three units issue #199 names - SLOW/125C at 625 MHz and at 687.5 MHz, TYP/125C at 687.5 MHz - and
retain the ASCII waveform.raw. (The #197 trace ran the first and third of these for 30 ns, one
terminal count each; 60 ns holds three M = 12 output periods, so `trace_raw.py` can show `TC` and
`FB` rising every M cycles.) Pass the local PDK root to generate the OSDI paths. For example, from
this directory run

  klt sim hot_trace_slow125_625.request.json --backend local -o OUT --pdk-root PDK_ROOT
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gen_corner_requests as g

root = sys.argv[1] if len(sys.argv) > 1 else str(Path.home() / "share/pdk")
# (file stem, process, params index: 0 = 625 MHz, 1 = 687.5 MHz)
UNITS = (("slow125_625", "SLOW", 0), ("slow125_687", "SLOW", 1), ("typ125_687", "TYP", 1))
for name, proc, case in UNITS:
    r = g.build()["divider_corner_speed.request.json"]
    r["corners"]["process"] = [p for p in r["corners"]["process"] if p["name"] == proc]
    r["corners"]["temperature_c"] = [125]
    r["corners"]["params"] = {k: v[case:case + 1] for k, v in r["corners"]["params"].items()}
    r["analysis"]["args"] = "20p 60n 0 20p"
    r["options"].update(keep_artifacts=True, waveforms=True, timeout_s=300)
    r["options"]["osdi_preload"] = [p.replace("$PDK_ROOT", root) for p in r["options"]["osdi_preload"]]
    out = Path(__file__).resolve().parent / f"hot_trace_{name}.request.json"
    out.write_text(json.dumps(r, indent=2) + "\n")
    print("wrote", out.name)
