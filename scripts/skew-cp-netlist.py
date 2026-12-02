#!/usr/bin/env python3
"""Write the charge-pump negative-control netlist to stdout after validating both edits."""

import argparse
import re
import sys


def widen_pmos(code, line, device):
    # The generated four-terminal PMOS cards have simple name=value parameters.
    # Consume the whole parameter list so an unfamiliar separator cannot hide a width.
    header = re.match(r"\s*\S+(?:\s+\S+){4}\s+sg13_hv_pmos\b", code, re.IGNORECASE)
    if not header:
        raise ValueError(f"unexpected PMOS instance on cp_leg_p {device}")
    code = code.rstrip()
    assignment = re.compile(r"\s+(\w+)\s*=\s*([\w.+-]+)")
    pos = header.end()
    widths = []
    while pos < len(code):
        match = assignment.match(code, pos)
        if not match:
            raise ValueError(f"unsupported parameters on cp_leg_p {device}")
        if match[1].lower() == "w":
            widths.append(match)
        pos = match.end()
    if len(widths) != 1 or widths[0][2] != "3.8u":
        raise ValueError(f"expected exactly one w=3.8u on cp_leg_p {device}")
    start, end = widths[0].span(2)
    return line[:start] + "4.6u" + line[end:]


def skew_netlist(lines):
    targets = {"XM1", "XM2"}
    edited = set()
    in_leg = found_leg = False
    device = None
    for i, line in enumerate(lines):
        code = re.split(r"(?<!\S)\$|;|//", line, maxsplit=1)[0]
        fields = code.split()
        if not fields or fields[0].startswith(("*", "#")):
            continue
        if device and fields[0].startswith("+"):
            raise ValueError(f"unsupported continuation on cp_leg_p {device}")
        device = None
        if fields[0].lower() == ".subckt":
            in_leg = len(fields) > 1 and fields[1].lower() == "cp_leg_p"
            if in_leg and found_leg:
                raise ValueError("duplicate .subckt cp_leg_p")
            found_leg = found_leg or in_leg
        elif fields[0].lower() == ".ends":
            in_leg = False
        elif in_leg and fields[0].upper() in targets:
            device = fields[0].upper()
            if device in edited:
                raise ValueError(f"duplicate {device} in cp_leg_p")
            lines[i] = widen_pmos(code, line, device)
            edited.add(device)
    if edited != targets:
        raise ValueError(f"missing {', '.join(sorted(targets - edited))} in cp_leg_p")
    return "".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("netlist")
    args = parser.parse_args()
    try:
        with open(args.netlist, encoding="utf-8", newline="") as source:
            sys.stdout.write(skew_netlist(source.readlines()))
    except (OSError, ValueError) as exc:
        sys.exit(f"{args.netlist}: {exc}")
