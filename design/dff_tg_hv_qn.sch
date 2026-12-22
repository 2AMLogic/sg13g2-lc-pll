v {xschem version=3.4.8RC file_version=1.3
sg13g2-lc-pll :: dff_tg_hv_qn -- the pinned sg13g2-pll dff_tg_hv (verbatim topology and devices) with the slave inverter output SB brought out as QN (Q-bar), issue #97.
QN is the node that already drives XBQ; it is a tap, not an added device. Local variant, not a fork of the pin. Used to take a flop complement directly off the flop instead of through a separate inverter: issue #97 did this for mcounter bit 2 (one inverter delay off the clock -> q2 -> q2n -> a2 -> D2 route), and the issue #199 retiming extended it to every count bit of both counters and to the M-counter's remaining borrow flags. Users: mcounter XQ0-XQ3 (q0n-q3n) and XFB2, XFB3 (b2n, b3n); acounter XQ0-XQ2 (s0n-s2n). The pinned dff_tg_hv is still used directly for the other five flops: mcounter XFT, XFTN, XFT2; acounter XQM; divider XFB.
}
G {}
K {}
V {}
S {}
E {}
C {inv_hv.sym} 0 -400 0 0 {name=XICLK }
C {lab_pin.sym} -40 -400 0 0 {name=l1 lab=CLK}
C {lab_pin.sym} 40 -400 0 0 {name=l2 lab=CLKB}
C {lab_pin.sym} -20 -440 0 0 {name=l3 lab=VDD}
C {lab_pin.sym} 20 -360 0 0 {name=l4 lab=VSS}
C {inv_hv.sym} 150 -400 0 0 {name=XICKBB }
C {lab_pin.sym} 110 -400 0 0 {name=l49 lab=CLKB}
C {lab_pin.sym} 190 -400 0 0 {name=l50 lab=CKBB}
C {lab_pin.sym} 130 -440 0 0 {name=l51 lab=VDD}
C {lab_pin.sym} 170 -360 0 0 {name=l52 lab=VSS}
C {tgate_hv.sym} 300 0 0 0 {name=XTG1 }
C {lab_pin.sym} 260 -40 0 0 {name=l5 lab=D}
C {lab_pin.sym} 340 0 0 0 {name=l6 lab=M}
C {lab_pin.sym} 260 0 0 0 {name=l7 lab=CLKB}
C {lab_pin.sym} 260 40 0 0 {name=l8 lab=CKBB}
C {lab_pin.sym} 280 -120 0 0 {name=l9 lab=VDD}
C {lab_pin.sym} 320 120 0 0 {name=l10 lab=VSS}
C {inv_hv.sym} 600 0 0 0 {name=XIM }
C {lab_pin.sym} 560 0 0 0 {name=l11 lab=M}
C {lab_pin.sym} 640 0 0 0 {name=l12 lab=MB}
C {lab_pin.sym} 580 -40 0 0 {name=l13 lab=VDD}
C {lab_pin.sym} 620 40 0 0 {name=l14 lab=VSS}
C {inv_hv.sym} 750 0 0 0 {name=XIMF }
C {lab_pin.sym} 710 0 0 0 {name=l41 lab=MB}
C {lab_pin.sym} 790 0 0 0 {name=l42 lab=MFB}
C {lab_pin.sym} 730 -40 0 0 {name=l43 lab=VDD}
C {lab_pin.sym} 770 40 0 0 {name=l44 lab=VSS}
C {tgate_hv.sym} 900 0 0 0 {name=XTGFBM }
C {lab_pin.sym} 860 -40 0 0 {name=l15 lab=MFB}
C {lab_pin.sym} 940 0 0 0 {name=l16 lab=M}
C {lab_pin.sym} 860 0 0 0 {name=l17 lab=CKBB}
C {lab_pin.sym} 860 40 0 0 {name=l18 lab=CLKB}
C {lab_pin.sym} 880 -120 0 0 {name=l19 lab=VDD}
C {lab_pin.sym} 920 120 0 0 {name=l20 lab=VSS}
C {tgate_hv.sym} 1200 0 0 0 {name=XTG2 }
C {lab_pin.sym} 1160 -40 0 0 {name=l21 lab=M}
C {lab_pin.sym} 1240 0 0 0 {name=l22 lab=S}
C {lab_pin.sym} 1160 0 0 0 {name=l23 lab=CKBB}
C {lab_pin.sym} 1160 40 0 0 {name=l24 lab=CLKB}
C {lab_pin.sym} 1180 -120 0 0 {name=l25 lab=VDD}
C {lab_pin.sym} 1220 120 0 0 {name=l26 lab=VSS}
C {inv_hv.sym} 1500 0 0 0 {name=XIS }
C {lab_pin.sym} 1460 0 0 0 {name=l27 lab=S}
C {lab_pin.sym} 1540 0 0 0 {name=l28 lab=QN}
C {lab_pin.sym} 1480 -40 0 0 {name=l29 lab=VDD}
C {lab_pin.sym} 1520 40 0 0 {name=l30 lab=VSS}
C {inv_hv.sym} 1650 0 0 0 {name=XISF }
C {lab_pin.sym} 1610 0 0 0 {name=l45 lab=QN}
C {lab_pin.sym} 1690 0 0 0 {name=l46 lab=SFB}
C {lab_pin.sym} 1630 -40 0 0 {name=l47 lab=VDD}
C {lab_pin.sym} 1670 40 0 0 {name=l48 lab=VSS}
C {tgate_hv.sym} 1800 0 0 0 {name=XTGFBS }
C {lab_pin.sym} 1760 -40 0 0 {name=l31 lab=SFB}
C {lab_pin.sym} 1840 0 0 0 {name=l32 lab=S}
C {lab_pin.sym} 1760 0 0 0 {name=l33 lab=CLKB}
C {lab_pin.sym} 1760 40 0 0 {name=l34 lab=CKBB}
C {lab_pin.sym} 1780 -120 0 0 {name=l35 lab=VDD}
C {lab_pin.sym} 1820 120 0 0 {name=l36 lab=VSS}
C {inv_hv.sym} 2100 0 0 0 {name=XBQ }
C {lab_pin.sym} 2060 0 0 0 {name=l37 lab=QN}
C {lab_pin.sym} 2140 0 0 0 {name=l38 lab=Q}
C {lab_pin.sym} 2080 -40 0 0 {name=l39 lab=VDD}
C {lab_pin.sym} 2120 40 0 0 {name=l40 lab=VSS}
C {ipin.sym} -250 0 0 0 {name=p1 lab=D}
C {ipin.sym} -250 -400 0 0 {name=p2 lab=CLK}
C {opin.sym} 2350 0 0 0 {name=p3 lab=Q}
C {opin.sym} 2350 -60 0 0 {name=p6 lab=QN}
C {iopin.sym} -250 -700 0 0 {name=p4 lab=VDD}
C {iopin.sym} -250 700 0 0 {name=p5 lab=VSS}
