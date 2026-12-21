v {xschem version=3.4.8RC file_version=1.3
sg13g2-lc-pll :: acounter -- swallow counter (issue #521): 7-stage thermometer shift register (MC = s1, s2..s7; all 0 in idle). Static logic decodes A[2:0] into thermometer bits t1..t7 (t[k] = 1 iff A >= k). On TC = 1, each stage loads t[k] regardless of pre-state; on TC = 0, each stage shifts s[k+1] -> s[k] and s7 -> 0, holding MC high for exactly A contiguous CKL cycles (N = 8*M + A, A in [0, 7]). Eliminates the NAND3 dynamic fall path of the binary A-counter: every dynamic path uses only two-input NAND2/NOR2 gates with fanout = 1 on every shift stage. Pinned dff_tg_hv / nand / nor / inv cells. Issue #97 (modulus-control race): the MC stage is a dff_tg_hv_qno (no Q inverter) whose D network is the dual NOR-NOR form of D1 (l1a = TCNI nor t1n, l1b = TCI nor s2n, D1N = l1a nor l1b = not D1), and MC is its QN, one inverter earlier than the old Q; TCI and TCNI are the mcounter's unbuffered complement flags (this path skips the inv2x_hv buffers), s2n is the QN of the s2 stage and t1n the static complement of t1, so the D path stays two gate levels deep.
}
G {}
K {}
V {}
S {}
E {}
C {dff_tg_hv_qno.sym} 0 0 0 0 {name=XS1}
C {lab_pin.sym} -40 -20 0 0 {name=l1 lab=D1N}
C {lab_pin.sym} -40 20 0 0 {name=l2 lab=CK}
C {lab_pin.sym} 40 -30 2 0 {name=l3a lab=MC}
C {lab_pin.sym} -20 -80 0 0 {name=l4 lab=VDD}
C {lab_pin.sym} 20 80 2 0 {name=l5 lab=VSS}
C {dff_tg_hv_qn.sym} 700 0 0 0 {name=XS2}
C {lab_pin.sym} 660 -20 0 0 {name=l6 lab=D2}
C {lab_pin.sym} 660 20 0 0 {name=l7 lab=CK}
C {lab_pin.sym} 740 0 2 0 {name=l8 lab=s2}
C {lab_pin.sym} 740 -30 2 0 {name=l8a lab=s2n}
C {lab_pin.sym} 680 -80 0 0 {name=l9 lab=VDD}
C {lab_pin.sym} 720 80 2 0 {name=l10 lab=VSS}
C {dff_tg_hv.sym} 1400 0 0 0 {name=XS3}
C {lab_pin.sym} 1360 -20 0 0 {name=l11 lab=D3}
C {lab_pin.sym} 1360 20 0 0 {name=l12 lab=CK}
C {lab_pin.sym} 1440 0 2 0 {name=l13 lab=s3}
C {lab_pin.sym} 1380 -80 0 0 {name=l14 lab=VDD}
C {lab_pin.sym} 1420 80 2 0 {name=l15 lab=VSS}
C {dff_tg_hv.sym} 2100 0 0 0 {name=XS4}
C {lab_pin.sym} 2060 -20 0 0 {name=l16 lab=D4}
C {lab_pin.sym} 2060 20 0 0 {name=l17 lab=CK}
C {lab_pin.sym} 2140 0 2 0 {name=l18 lab=s4}
C {lab_pin.sym} 2080 -80 0 0 {name=l19 lab=VDD}
C {lab_pin.sym} 2120 80 2 0 {name=l20 lab=VSS}
C {dff_tg_hv.sym} 2800 0 0 0 {name=XS5}
C {lab_pin.sym} 2760 -20 0 0 {name=l21 lab=D5}
C {lab_pin.sym} 2760 20 0 0 {name=l22 lab=CK}
C {lab_pin.sym} 2840 0 2 0 {name=l23 lab=s5}
C {lab_pin.sym} 2780 -80 0 0 {name=l24 lab=VDD}
C {lab_pin.sym} 2820 80 2 0 {name=l25 lab=VSS}
C {dff_tg_hv.sym} 3500 0 0 0 {name=XS6}
C {lab_pin.sym} 3460 -20 0 0 {name=l26 lab=D6}
C {lab_pin.sym} 3460 20 0 0 {name=l27 lab=CK}
C {lab_pin.sym} 3540 0 2 0 {name=l28 lab=s6}
C {lab_pin.sym} 3480 -80 0 0 {name=l29 lab=VDD}
C {lab_pin.sym} 3520 80 2 0 {name=l30 lab=VSS}
C {dff_tg_hv.sym} 0 400 0 0 {name=XS7}
C {lab_pin.sym} -40 380 0 0 {name=l31 lab=D7}
C {lab_pin.sym} -40 420 0 0 {name=l32 lab=CK}
C {lab_pin.sym} 40 400 2 0 {name=l33 lab=s7}
C {lab_pin.sym} -20 320 0 0 {name=l34 lab=VDD}
C {lab_pin.sym} 20 480 2 0 {name=l35 lab=VSS}
C {inv_hv.sym} 700 400 0 0 {name=XNA0}
C {lab_pin.sym} 660 400 0 0 {name=l36 lab=A0}
C {lab_pin.sym} 740 400 2 0 {name=l37 lab=a0n}
C {lab_pin.sym} 680 360 0 0 {name=l38 lab=VDD}
C {lab_pin.sym} 720 440 2 0 {name=l39 lab=VSS}
C {inv_hv.sym} 1400 400 0 0 {name=XNA1}
C {lab_pin.sym} 1360 400 0 0 {name=l40 lab=A1}
C {lab_pin.sym} 1440 400 2 0 {name=l41 lab=a1n}
C {lab_pin.sym} 1380 360 0 0 {name=l42 lab=VDD}
C {lab_pin.sym} 1420 440 2 0 {name=l43 lab=VSS}
C {inv_hv.sym} 2100 400 0 0 {name=XNA2}
C {lab_pin.sym} 2060 400 0 0 {name=l44 lab=A2}
C {lab_pin.sym} 2140 400 2 0 {name=l45 lab=a2n}
C {lab_pin.sym} 2080 360 0 0 {name=l46 lab=VDD}
C {lab_pin.sym} 2120 440 2 0 {name=l47 lab=VSS}
C {nand3_hv.sym} 2800 400 0 0 {name=XT1}
C {lab_pin.sym} 2760 360 0 0 {name=l48 lab=a2n}
C {lab_pin.sym} 2760 400 0 0 {name=l49 lab=a1n}
C {lab_pin.sym} 2760 440 0 0 {name=l50 lab=a0n}
C {lab_pin.sym} 2840 400 2 0 {name=l51 lab=t1}
C {lab_pin.sym} 2780 280 0 0 {name=l52 lab=VDD}
C {lab_pin.sym} 2820 520 2 0 {name=l53 lab=VSS}
C {nand2_hv.sym} 3500 400 0 0 {name=XT2}
C {lab_pin.sym} 3460 380 0 0 {name=l54 lab=a2n}
C {lab_pin.sym} 3460 420 0 0 {name=l55 lab=a1n}
C {lab_pin.sym} 3540 400 2 0 {name=l56 lab=t2}
C {lab_pin.sym} 3480 320 0 0 {name=l57 lab=VDD}
C {lab_pin.sym} 3520 480 2 0 {name=l58 lab=VSS}
C {nand2_hv.sym} 0 800 0 0 {name=XT3A}
C {lab_pin.sym} -40 780 0 0 {name=l59 lab=A1}
C {lab_pin.sym} -40 820 0 0 {name=l60 lab=A0}
C {lab_pin.sym} 40 800 2 0 {name=l61 lab=a10n}
C {lab_pin.sym} -20 720 0 0 {name=l62 lab=VDD}
C {lab_pin.sym} 20 880 2 0 {name=l63 lab=VSS}
C {nand2_hv.sym} 700 800 0 0 {name=XT3}
C {lab_pin.sym} 660 780 0 0 {name=l64 lab=a2n}
C {lab_pin.sym} 660 820 0 0 {name=l65 lab=a10n}
C {lab_pin.sym} 740 800 2 0 {name=l66 lab=t3}
C {lab_pin.sym} 680 720 0 0 {name=l67 lab=VDD}
C {lab_pin.sym} 720 880 2 0 {name=l68 lab=VSS}
C {nor2_hv.sym} 1400 800 0 0 {name=XT5A}
C {lab_pin.sym} 1360 780 0 0 {name=l69 lab=A1}
C {lab_pin.sym} 1360 820 0 0 {name=l70 lab=A0}
C {lab_pin.sym} 1440 800 2 0 {name=l71 lab=a10r}
C {lab_pin.sym} 1380 720 0 0 {name=l72 lab=VDD}
C {lab_pin.sym} 1420 880 2 0 {name=l73 lab=VSS}
C {nor2_hv.sym} 2100 800 0 0 {name=XT5}
C {lab_pin.sym} 2060 780 0 0 {name=l74 lab=a2n}
C {lab_pin.sym} 2060 820 0 0 {name=l75 lab=a10r}
C {lab_pin.sym} 2140 800 2 0 {name=l76 lab=t5}
C {lab_pin.sym} 2080 720 0 0 {name=l77 lab=VDD}
C {lab_pin.sym} 2120 880 2 0 {name=l78 lab=VSS}
C {nand2_hv.sym} 2800 800 0 0 {name=XT6A}
C {lab_pin.sym} 2760 780 0 0 {name=l79 lab=A2}
C {lab_pin.sym} 2760 820 0 0 {name=l80 lab=A1}
C {lab_pin.sym} 2840 800 2 0 {name=l81 lab=t6n}
C {lab_pin.sym} 2780 720 0 0 {name=l82 lab=VDD}
C {lab_pin.sym} 2820 880 2 0 {name=l83 lab=VSS}
C {inv_hv.sym} 3500 800 0 0 {name=XT6}
C {lab_pin.sym} 3460 800 0 0 {name=l84 lab=t6n}
C {lab_pin.sym} 3540 800 2 0 {name=l85 lab=t6}
C {lab_pin.sym} 3480 760 0 0 {name=l86 lab=VDD}
C {lab_pin.sym} 3520 840 2 0 {name=l87 lab=VSS}
C {nand3_hv.sym} 0 1200 0 0 {name=XT7N}
C {lab_pin.sym} -40 1160 0 0 {name=l88 lab=A2}
C {lab_pin.sym} -40 1200 0 0 {name=l89 lab=A1}
C {lab_pin.sym} -40 1240 0 0 {name=l90 lab=A0}
C {lab_pin.sym} 40 1200 2 0 {name=l91 lab=t7n}
C {lab_pin.sym} -20 1080 0 0 {name=l92 lab=VDD}
C {lab_pin.sym} 20 1320 2 0 {name=l93 lab=VSS}
C {nor2_hv.sym} 700 1200 0 0 {name=XD7}
C {lab_pin.sym} 660 1180 0 0 {name=l94 lab=TCN}
C {lab_pin.sym} 660 1220 0 0 {name=l95 lab=t7n}
C {lab_pin.sym} 740 1200 2 0 {name=l96 lab=D7}
C {lab_pin.sym} 680 1120 0 0 {name=l97 lab=VDD}
C {lab_pin.sym} 720 1280 2 0 {name=l98 lab=VSS}
C {inv_hv.sym} 4200 1200 0 0 {name=XNT1}
C {lab_pin.sym} 4160 1200 0 0 {name=l125 lab=t1}
C {lab_pin.sym} 4240 1200 2 0 {name=l127 lab=t1n}
C {lab_pin.sym} 4180 1160 0 0 {name=l128 lab=VDD}
C {lab_pin.sym} 4220 1240 2 0 {name=l129 lab=VSS}
C {nor2_hv.sym} 1400 1200 0 0 {name=XL1A}
C {lab_pin.sym} 1360 1180 0 0 {name=l99 lab=TCNI}
C {lab_pin.sym} 1360 1220 0 0 {name=l100 lab=t1n}
C {lab_pin.sym} 1440 1200 2 0 {name=l101 lab=l1a}
C {lab_pin.sym} 1380 1120 0 0 {name=l102 lab=VDD}
C {lab_pin.sym} 1420 1280 2 0 {name=l103 lab=VSS}
C {nor2_hv.sym} 2100 1200 0 0 {name=XL1B}
C {lab_pin.sym} 2060 1180 0 0 {name=l104 lab=TCI}
C {lab_pin.sym} 2060 1220 0 0 {name=l105 lab=s2n}
C {lab_pin.sym} 2140 1200 2 0 {name=l106 lab=l1b}
C {lab_pin.sym} 2080 1120 0 0 {name=l107 lab=VDD}
C {lab_pin.sym} 2120 1280 2 0 {name=l108 lab=VSS}
C {nor2_hv.sym} 2800 1200 0 0 {name=XL1Y}
C {lab_pin.sym} 2760 1180 0 0 {name=l109 lab=l1a}
C {lab_pin.sym} 2760 1220 0 0 {name=l110 lab=l1b}
C {lab_pin.sym} 2840 1200 2 0 {name=l111 lab=D1N}
C {lab_pin.sym} 2780 1120 0 0 {name=l112 lab=VDD}
C {lab_pin.sym} 2820 1280 2 0 {name=l113 lab=VSS}
C {nand2_hv.sym} 3500 1200 0 0 {name=XL2A}
C {lab_pin.sym} 3460 1180 0 0 {name=l114 lab=TC}
C {lab_pin.sym} 3460 1220 0 0 {name=l115 lab=t2}
C {lab_pin.sym} 3540 1200 2 0 {name=l116 lab=l2a}
C {lab_pin.sym} 3480 1120 0 0 {name=l117 lab=VDD}
C {lab_pin.sym} 3520 1280 2 0 {name=l118 lab=VSS}
C {nand2_hv.sym} 0 1600 0 0 {name=XL2B}
C {lab_pin.sym} -40 1580 0 0 {name=l119 lab=TCN}
C {lab_pin.sym} -40 1620 0 0 {name=l120 lab=s3}
C {lab_pin.sym} 40 1600 2 0 {name=l121 lab=l2b}
C {lab_pin.sym} -20 1520 0 0 {name=l122 lab=VDD}
C {lab_pin.sym} 20 1680 2 0 {name=l123 lab=VSS}
C {nand2_hv.sym} 700 1600 0 0 {name=XL2Y}
C {lab_pin.sym} 660 1580 0 0 {name=l124 lab=l2a}
C {lab_pin.sym} 660 1620 0 0 {name=l125 lab=l2b}
C {lab_pin.sym} 740 1600 2 0 {name=l126 lab=D2}
C {lab_pin.sym} 680 1520 0 0 {name=l127 lab=VDD}
C {lab_pin.sym} 720 1680 2 0 {name=l128 lab=VSS}
C {nand2_hv.sym} 1400 1600 0 0 {name=XL3A}
C {lab_pin.sym} 1360 1580 0 0 {name=l129 lab=TC}
C {lab_pin.sym} 1360 1620 0 0 {name=l130 lab=t3}
C {lab_pin.sym} 1440 1600 2 0 {name=l131 lab=l3a}
C {lab_pin.sym} 1380 1520 0 0 {name=l132 lab=VDD}
C {lab_pin.sym} 1420 1680 2 0 {name=l133 lab=VSS}
C {nand2_hv.sym} 2100 1600 0 0 {name=XL3B}
C {lab_pin.sym} 2060 1580 0 0 {name=l134 lab=TCN}
C {lab_pin.sym} 2060 1620 0 0 {name=l135 lab=s4}
C {lab_pin.sym} 2140 1600 2 0 {name=l136 lab=l3b}
C {lab_pin.sym} 2080 1520 0 0 {name=l137 lab=VDD}
C {lab_pin.sym} 2120 1680 2 0 {name=l138 lab=VSS}
C {nand2_hv.sym} 2800 1600 0 0 {name=XL3Y}
C {lab_pin.sym} 2760 1580 0 0 {name=l139 lab=l3a}
C {lab_pin.sym} 2760 1620 0 0 {name=l140 lab=l3b}
C {lab_pin.sym} 2840 1600 2 0 {name=l141 lab=D3}
C {lab_pin.sym} 2780 1520 0 0 {name=l142 lab=VDD}
C {lab_pin.sym} 2820 1680 2 0 {name=l143 lab=VSS}
C {nand2_hv.sym} 3500 1600 0 0 {name=XL4A}
C {lab_pin.sym} 3460 1580 0 0 {name=l144 lab=TC}
C {lab_pin.sym} 3460 1620 0 0 {name=l145 lab=A2}
C {lab_pin.sym} 3540 1600 2 0 {name=l146 lab=l4a}
C {lab_pin.sym} 3480 1520 0 0 {name=l147 lab=VDD}
C {lab_pin.sym} 3520 1680 2 0 {name=l148 lab=VSS}
C {nand2_hv.sym} 0 2000 0 0 {name=XL4B}
C {lab_pin.sym} -40 1980 0 0 {name=l149 lab=TCN}
C {lab_pin.sym} -40 2020 0 0 {name=l150 lab=s5}
C {lab_pin.sym} 40 2000 2 0 {name=l151 lab=l4b}
C {lab_pin.sym} -20 1920 0 0 {name=l152 lab=VDD}
C {lab_pin.sym} 20 2080 2 0 {name=l153 lab=VSS}
C {nand2_hv.sym} 700 2000 0 0 {name=XL4Y}
C {lab_pin.sym} 660 1980 0 0 {name=l154 lab=l4a}
C {lab_pin.sym} 660 2020 0 0 {name=l155 lab=l4b}
C {lab_pin.sym} 740 2000 2 0 {name=l156 lab=D4}
C {lab_pin.sym} 680 1920 0 0 {name=l157 lab=VDD}
C {lab_pin.sym} 720 2080 2 0 {name=l158 lab=VSS}
C {nand2_hv.sym} 1400 2000 0 0 {name=XL5A}
C {lab_pin.sym} 1360 1980 0 0 {name=l159 lab=TC}
C {lab_pin.sym} 1360 2020 0 0 {name=l160 lab=t5}
C {lab_pin.sym} 1440 2000 2 0 {name=l161 lab=l5a}
C {lab_pin.sym} 1380 1920 0 0 {name=l162 lab=VDD}
C {lab_pin.sym} 1420 2080 2 0 {name=l163 lab=VSS}
C {nand2_hv.sym} 2100 2000 0 0 {name=XL5B}
C {lab_pin.sym} 2060 1980 0 0 {name=l164 lab=TCN}
C {lab_pin.sym} 2060 2020 0 0 {name=l165 lab=s6}
C {lab_pin.sym} 2140 2000 2 0 {name=l166 lab=l5b}
C {lab_pin.sym} 2080 1920 0 0 {name=l167 lab=VDD}
C {lab_pin.sym} 2120 2080 2 0 {name=l168 lab=VSS}
C {nand2_hv.sym} 2800 2000 0 0 {name=XL5Y}
C {lab_pin.sym} 2760 1980 0 0 {name=l169 lab=l5a}
C {lab_pin.sym} 2760 2020 0 0 {name=l170 lab=l5b}
C {lab_pin.sym} 2840 2000 2 0 {name=l171 lab=D5}
C {lab_pin.sym} 2780 1920 0 0 {name=l172 lab=VDD}
C {lab_pin.sym} 2820 2080 2 0 {name=l173 lab=VSS}
C {nand2_hv.sym} 3500 2000 0 0 {name=XL6A}
C {lab_pin.sym} 3460 1980 0 0 {name=l174 lab=TC}
C {lab_pin.sym} 3460 2020 0 0 {name=l175 lab=t6}
C {lab_pin.sym} 3540 2000 2 0 {name=l176 lab=l6a}
C {lab_pin.sym} 3480 1920 0 0 {name=l177 lab=VDD}
C {lab_pin.sym} 3520 2080 2 0 {name=l178 lab=VSS}
C {nand2_hv.sym} 0 2400 0 0 {name=XL6B}
C {lab_pin.sym} -40 2380 0 0 {name=l179 lab=TCN}
C {lab_pin.sym} -40 2420 0 0 {name=l180 lab=s7}
C {lab_pin.sym} 40 2400 2 0 {name=l181 lab=l6b}
C {lab_pin.sym} -20 2320 0 0 {name=l182 lab=VDD}
C {lab_pin.sym} 20 2480 2 0 {name=l183 lab=VSS}
C {nand2_hv.sym} 700 2400 0 0 {name=XL6Y}
C {lab_pin.sym} 660 2380 0 0 {name=l184 lab=l6a}
C {lab_pin.sym} 660 2420 0 0 {name=l185 lab=l6b}
C {lab_pin.sym} 740 2400 2 0 {name=l186 lab=D6}
C {lab_pin.sym} 680 2320 0 0 {name=l187 lab=VDD}
C {lab_pin.sym} 720 2480 2 0 {name=l188 lab=VSS}
C {ipin.sym} -900 -200 0 0 {name=p1 lab=CK}
C {ipin.sym} -900 -100 0 0 {name=p2 lab=TC}
C {ipin.sym} -900 0 0 0 {name=p3 lab=TCN}
C {ipin.sym} -900 700 0 0 {name=p10 lab=TCI}
C {ipin.sym} -900 800 0 0 {name=p11 lab=TCNI}
C {ipin.sym} -900 100 0 0 {name=p4 lab=A0}
C {ipin.sym} -900 200 0 0 {name=p5 lab=A1}
C {ipin.sym} -900 300 0 0 {name=p6 lab=A2}
C {opin.sym} -900 400 0 0 {name=p7 lab=MC}
C {iopin.sym} -900 500 0 0 {name=p8 lab=VDD}
C {iopin.sym} -900 600 0 0 {name=p9 lab=VSS}
