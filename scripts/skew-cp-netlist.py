#!/usr/bin/env python3
"""Write the charge-pump negative-control netlist to stdout after validating both edits."""

import argparse
import re
import sys


def skew_netlist(lines):
    targets = {"XM1", "XM2"}
    edited = set()
    in_leg = found_leg = False
    for i, line in enumerate(lines):
        code = re.split(r"[$;]|//", line, maxsplit=1)[0]
        fields = code.split()
        if not fields:
            continue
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
            widths = list(re.finditer(r"(?<!\S)w=(\S*)", code, flags=re.IGNORECASE))
            if len(widths) != 1 or widths[0].group(1) != "3.8u":
                raise ValueError(f"expected exactly one w=3.8u on cp_leg_p {device}")
            start, end = widths[0].span(1)
            lines[i] = line[:start] + "4.6u" + line[end:]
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
