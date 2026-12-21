# Stage-2 C-grid submission at `9eb9ce5`

All 18 corners are **inconclusive**. The batch client could not upload the netlist. No worker launched, so there are no transient results, convergence diagnostics, feedback edges or fleet ngspice version to compare with the pin of 47.

The request used the schematic netlists at `9eb9ce5e10e61f298051f88e9c0483fd66a84edf`. It drives the real prescaler at 5.0 GHz with the M/A divider set to N = 100. The rails, drive common mode and 50 µA reference ramp over 3 ns. After 40 ns the bench times rising crossings 1 through 4 of FB at 1.65 V. The stage-2 pass window is 58.5–61.5 ns for the three periods together, or 19.5–20.5 ns per period on average.

```sh
cd sim/corner-verification/loop-power
python3 -BI make_requests.py --res-stage2
klt sim request-stage2-res.json --backend batch --max-units-per-job 1 \
  --max-concurrent-jobs 6 --timeout-s 2400 --wait-for-capacity 600 \
  --format json --report-out stage2-report.json -o stage2-artifacts
```

The generated request has SHA-256 `c9c0f30e24ca24783c80a35110d1d07ba70cb71975430cd0957b2fc86891882b`. It includes the bundle-specific resistor sections and `r3_cmc.osdi`. The transient is `4p 120n 0 4p`, with an 80 ns observation window. The batch client's input closure included `design/netlist/prescaler.spice` (`add4d3b39706242e478f9c4f23a7d7352a63ec877af45d953eb68eba0d78e6ca`) and `design/netlist/divider.spice` (`f3ff0cd810385e360b4a9a89a63bde330dcf252837da953618981ec48258bc64`).

| Process | Temperature (°C) | Client job ID at 2.970 V | Client job ID at 3.630 V |
|---|---:|---|---|
| SLOW | −40 | `klt-sim-e865f376934b` | `klt-sim-3ccd605c4bab` |
| SLOW | 27 | `klt-sim-28de169c6797` | `klt-sim-e58e3d754735` |
| SLOW | 125 | `klt-sim-8077d455263f` | `klt-sim-e34f83e9edaf` |
| TYP | −40 | `klt-sim-aafca8b4a745` | `klt-sim-27818e418d93` |
| TYP | 27 | `klt-sim-6f272e71c444` | `klt-sim-2f2819e1832a` |
| TYP | 125 | `klt-sim-d61e61545e5e` | `klt-sim-0cbed224322c` |
| FAST | −40 | `klt-sim-a78bc6c72da6` | `klt-sim-d200c12e56a7` |
| FAST | 27 | `klt-sim-ac1cbcd56050` | `klt-sim-469038bdae2a` |
| FAST | 125 | `klt-sim-8c1fc3bc19fb` | `klt-sim-856988de6284` |

Each ID was assigned locally. The sharded report returned `lost_shard` for all 18 because the worker session lacked the AWS CLI. Every shard had null submission and launch timestamps. After installing the CLI, a single-corner retry at TYP/125 °C/3.630 V (`klt-sim-3314ede80fb9`) reached the upload step and stopped with `The config profile (batch-runner-submit) could not be found`.

The full grid still requires a host runtime with the `batch-runner-submit` profile. Once it runs, use the worker logs and FB crossings to classify any suspect corners and repeat them singly. A missed fourth edge needs a longer observation or an edge trace before it can support a circuit diagnosis.
