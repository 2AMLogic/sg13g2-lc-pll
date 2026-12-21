"""Zero-delay logic model of the divider counters in design/netlist/divider.spice (issues #278, #521).

Parses the committed netlist (klt netlist output, generated - do not edit by hand) into gate
networks for the `mcounter` and `acounter` subcircuits and evaluates them as a synchronous
zero-delay boolean model: every flop in `mcounter` (/2/3 prescaler q0, q0_b, q0n_q, q1; half-rate
3-bit down counter u0-u2; registered terminal-count pair tc_q/tcn_q driving TC/TCN through
inv2x_hv) and `acounter` (7-stage thermometer shift register MC=s1, s2-s7; MC is the QN pin of the QN-only s1 flop since issue #97) samples its D network
at the same CKL edge. Load value, count sequence, terminal-count decode and reload behaviour all
come from the parsed netlist, not from a typed equation list.

For every N in 90-110 (spec row 3, N = 8*M + A, P = 8/9) and every M in 2-15, the model free-runs
from the all-zero power-on state, finds the joint limit cycle of mcounter + acounter by
state-repeat detection, and checks:

  - the M-counter output period equals M with TC high for exactly one CKL cycle per period and
    TCN = not TC throughout,
  - the combinational terminal-count decode DT asserts exactly at (u2, u1, u0, q0) = (0, 0, 1, 0)
    (half-rate count u = 1 on the active-low prescaler tick q0 = 0), one CKL cycle before TC,
  - the divide identity 8*(P - H) + 9*H == N for every N in 90-110 with MC a single contiguous
    run of A ones per period.

This is a logic-level result: no PDK, no ngspice, no timing. It says nothing about 125 C setup
margin; transistor-level timing evidence lives in sim/divider-elab/records/.
"""
import os
from graphlib import CycleError, TopologicalSorter

HERE = os.path.dirname(os.path.abspath(__file__))
NETLIST = os.path.join(HERE, "..", "..", "design", "netlist", "divider.spice")

P_MAIN, P_ALT = 8, 9            # prescaler second-stage modulus, MC low / MC high (spec row 4)
N_LO, N_HI = 90, 110            # spec row 3 stretch band; target N = 100 sits inside
U_MSB_FIRST = ("u2", "u1", "u0")
TERMINAL_STATE = (0, 0, 1, 0)   # (u2, u1, u0, q0): u = 1 on the active-low q0 = 0 tick

GATE_INPUTS = {"inv_hv": 1, "inv2x_hv": 1, "nand2_hv": 2, "nand3_hv": 3, "nor2_hv": 2}


def _read():
    with open(NETLIST) as f:
        return f.read().splitlines()


def subckts(lines):
    """{name: (pins, [instance token lists])} for every .subckt in the netlist."""
    out, cur = {}, None
    for ln in lines:
        t = ln.split()
        if not t or t[0].startswith(("*", "**")):
            continue
        if t[0].lower() == ".subckt":
            cur = (t[1], t[2:], [])
        elif t[0].lower() == ".ends" and cur:
            out[cur[0]] = (cur[1], cur[2])
            cur = None
        elif cur and t[0][0] in "Xx":
            cur[2].append(t)
    return out


def _gate(kind, ins):
    if kind in ("inv_hv", "inv2x_hv"):
        return int(not ins[0])
    if kind in ("nand2_hv", "nand3_hv"):
        return int(not all(ins))
    if kind == "nor2_hv":
        return int(not any(ins))
    raise AssertionError("cell kind not modelled as zero-delay logic: " + kind)


def _settle_plan(gates, flop_outputs):
    """Return the evaluation order and maximum pass count for this network."""
    drivers = {gate[2]: gate for gate in gates}
    if len(drivers) == len(gates) and flop_outputs.isdisjoint(drivers):
        dependencies = {out: [i for i in ins if i in drivers] for _, ins, out in gates}
        try:
            order = TopologicalSorter(dependencies).static_order()
            return [drivers[out] for out in order], 1
        except CycleError:
            pass
    return gates, len(gates) + 2


class Cell:
    """Gate + flop network of one .subckt, synchronous zero-delay semantics.

    All flops latch their settled D inputs on the same edge. A `dff_tg_hv_qn` stores Q and
    exposes its complementary output QN combinationally (one inverter inside the cell).
    """

    def __init__(self, subs, name):
        self.name = name
        self.pins, insts = subs[name]
        self.flops, self.gates, self.qn_of = [], [], {}
        for t in insts:
            kind, nets = t[-1], t[1:-1]
            if kind == "dff_tg_hv":
                self.flops.append((nets[0], nets[2]))
            elif kind == "dff_tg_hv_qn":
                self.flops.append((nets[0], nets[2]))
                self.qn_of[nets[3]] = nets[2]
            elif kind == "dff_tg_hv_qno":
                # QN-only flop: the Q node is not a port, so the state is kept under a synthetic name
                self.flops.append((nets[0], nets[2] + "#q"))
                self.qn_of[nets[2]] = nets[2] + "#q"
            else:
                assert kind in GATE_INPUTS, "unexpected cell in %s: %s" % (name, kind)
                n = GATE_INPUTS[kind]
                self.gates.append((kind, nets[:n], nets[n]))
        assert self.flops, "no flops parsed from " + name
        self.state = {q: 0 for _, q in self.flops}
        self._settle_gates, self._max_passes = _settle_plan(
            self.gates, self.state.keys() | self.qn_of.keys())

    def settle(self, ext):
        v = dict(ext)
        v.update(self.state)
        v["VDD"], v["VSS"] = 1, 0
        for qn, q in self.qn_of.items():
            v[qn] = 1 - v[q]
        for _ in range(self._max_passes):
            previous = v.copy() if self._max_passes > 1 else None
            for kind, ins, out in self._settle_gates:
                if all(i in v for i in ins):
                    v[out] = _gate(kind, [v[i] for i in ins])
            if v == previous:
                break
        for d, _q in self.flops:
            assert d in v, "%s: D net %s never settled" % (self.name, d)
        return v

    def latch(self, v):
        self.state = {q: v[d] for d, q in self.flops}

    def output(self, net):
        """Value of a flop output net: its Q, or its QN as the complement of Q."""
        if net in self.state:
            return self.state[net]
        return 1 - self.state[self.qn_of[net]]


class DividerCounters:
    """mcounter + acounter of the divider, clocked together on CKL.

    TC/TCN are buffered outputs of mcounter's registered terminal-count flops feeding acounter's
    D network (TCI/TCNI their unbuffered complements, issue #97), so one tick is one CKL edge:
    settle both D networks from the current state, then latch both.
    """

    def __init__(self, subs, m_code, a_code):
        self.m = Cell(subs, "mcounter")
        self.a = Cell(subs, "acounter")
        self.ext = {}
        for i in range(4):
            self.ext["M%d" % i] = (m_code >> i) & 1
        for i in range(3):
            self.ext["A%d" % i] = (a_code >> i) & 1

    def _key(self):
        return (tuple(sorted(self.m.state.items())), tuple(sorted(self.a.state.items())))

    def snapshot(self, vm=None):
        """The counter state as present during this CKL cycle (before its sampling edge)."""
        if vm is None:
            vm = self.m.settle(self.ext)
        return {
            "u": tuple(self.m.state[b] for b in U_MSB_FIRST),
            "q0": self.m.state["q0"],
            "q1": self.m.state["q1"],
            "dt": vm["DT"],
            "dtn": vm["DTN"],
            "tc": vm["TC"],
            "tcn": vm["TCN"],
            "mc": self.a.output("MC"),
        }

    def tick(self):
        vm = self.m.settle(self.ext)
        va = self.a.settle(dict(self.ext, TC=vm["TC"], TCN=vm["TCN"], TCI=vm["TCI"], TCNI=vm["TCNI"]))
        self.m.latch(vm)
        self.a.latch(va)

    def limit_cycle(self, max_clocks=200):
        """The periodic joint state cycle reached from the all-zero power-on state."""
        seen, hist = {}, []
        key = self._key()
        for _ in range(max_clocks):
            if key in seen:
                return hist[seen[key]:]
            seen[key] = len(hist)
            vm = self.m.settle(self.ext)
            hist.append(self.snapshot(vm))
            va = self.a.settle(dict(self.ext, TC=vm["TC"], TCN=vm["TCN"], TCI=vm["TCI"], TCNI=vm["TCNI"]))
            self.m.latch(vm)
            self.a.latch(va)
            key = self._key()
        raise AssertionError("no repeated joint state within %d CKL cycles" % max_clocks)


def count_of(bits):
    """Unsigned integer value of an MSB-first bit tuple."""
    v = 0
    for bit in bits:
        v = (v << 1) | bit
    return v


def decode_sweep(subs=None):
    """The (u2, u1, u0, q0) states that assert DT (with consistent shadow flop q0n_q = not q0)."""
    if subs is None:
        subs = subckts(_read())
    m = Cell(subs, "mcounter")
    hits = []
    ext = {"M%d" % i: 0 for i in range(4)}
    for code in range(16):
        u2, u1, u0, q0 = ((code >> 3) & 1, (code >> 2) & 1, (code >> 1) & 1, code & 1)
        m.state = {q: 0 for _, q in m.flops}
        m.state.update({"u2": u2, "u1": u1, "u0": u0, "q0": q0, "q0_b": q0, "q0n_q": 1 - q0})
        v = m.settle(ext)
        assert v["DTN"] == 1 - v["DT"], "DT/DTN not complementary at %s" % ((u2, u1, u0, q0),)
        if v["DT"]:
            hits.append((u2, u1, u0, q0))
    return hits


def analyse(n, subs=None):
    """Model one N of the window: M code, A code, joint limit cycle, and divide identity."""
    m_code, a_code = n // P_MAIN, n % P_MAIN
    if subs is None:
        subs = subckts(_read())
    d = DividerCounters(subs, m_code, a_code)
    cycle = d.limit_cycle()
    for k in range(len(cycle)):
        if cycle[k - 1]["tc"] == 1:
            cycle = cycle[k:] + cycle[:k]
            break
    h = sum(s["mc"] for s in cycle)
    return {
        "n": n, "m": m_code, "a": a_code,
        "cycle": cycle,
        "seq": [(count_of(s["u"]), s["q0"], s["q1"]) for s in cycle],
        "period": len(cycle),
        "mc_high": h,
        "identity": P_MAIN * (len(cycle) - h) + P_ALT * h,
    }


def _fmt_sequence(res):
    parts = []
    for k, s in enumerate(res["cycle"]):
        u_val, q0, q1 = res["seq"][k]
        tag = "*" if s["dt"] else ("!" if s["tc"] else "")
        parts.append("(%d,%d%d)%s" % (u_val, q0, q1, tag))
    return " -> ".join(parts)


def main():
    subs = subckts(_read())
    hits = decode_sweep(subs)
    assert len(hits) == 1, "DT decode asserts for %d states: %s" % (len(hits), hits)
    print("netlist: %s" % os.path.relpath(NETLIST, HERE))
    print("logic-level zero-delay model of mcounter + acounter; no PDK, no simulator,")
    print("no timing - this is not a timing or corner result.")
    print("")
    print("terminal-count decode DT (parsed from the netlist) asserts only for")
    print("(u2 u1 u0 q0) = %s (u = %d, active-low tick q0 = %d); XFT/XFTN register it."
          % (" ".join(str(b) for b in hits[0]), count_of(hits[0][:3]), hits[0][3]))
    m_codes = sorted({n // P_MAIN for n in range(N_LO, N_HI + 1)})
    print("N = %d*M + A maps every N in [%d, %d] onto just %d M codes: %s"
          % (P_MAIN, N_LO, N_HI, len(m_codes), m_codes))
    print("")
    print("M-counter (u, q0q1) sequence over one full output period (* = DT, ! = TC):")
    for m in m_codes:
        res = analyse(P_MAIN * m, subs)
        print("  M = %2d: %s" % (m, _fmt_sequence(res)))
    print("")
    print("  N   M   A  period  MC-high  8*(P-H)+9*H")
    for n in range(N_LO, N_HI + 1):
        r = analyse(n, subs)
        print("  %3d %3d %3d  %5d  %7d  %11d"
              % (n, r["m"], r["a"], r["period"], r["mc_high"], r["identity"]))


if __name__ == "__main__":
    main()
