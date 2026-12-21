v {xschem version=3.4.8RC file_version=1.3
sg13g2-lc-pll :: mcounter -- program counter (issue #521): synchronous /2/3 prescaler (active-low q0, q1; fanout-split copy XQ0B and guaranteed-complement shadow flop XQ0N so every QN fanout is <= 4 and every fast-stage D input has fanout = 1) driving a half-rate 3-bit down counter u[2:0] that counts M[3:1] and swallows one extra CKL cycle when M0 = 1 and u = 1, giving exact period M = 2*M[3:1] + M0 for every M in 2..15. All flops share CKL; u[2:0] updates only when q0 = 0 (at most every 2 CKL cycles), so its next-state decode and swallow flag have a 2-cycle multicycle window. Every single-cycle critical path is 1 gate (Dq0, Dq0b, Dq0n, Dq1, DT, DTN) or 2 two-input NAND2 gates from QN (Du0..Du2), with zero NAND3 gates. TC/TCN are registered in XFT/XFTN and buffered from their QN nodes by inv2x_hv. TCI (= XFTN QN, not TCN) and TCNI (= XFT QN, not TC) are the unbuffered complements, exported for the acounter's MC stage (issue #97, modulus-control race). Self-starting and self-recovering from all 512 initial states.
}
G {}
K {}
V {}
S {}
E {}
C {dff_tg_hv_qn.sym} 0 0 0 0 {name=XQ0}
C {lab_pin.sym} -40 -20 0 0 {name=l1 lab=Dq0}
C {lab_pin.sym} -40 20 0 0 {name=l2 lab=CK}
C {lab_pin.sym} 40 0 2 0 {name=l3 lab=q0}
C {lab_pin.sym} 40 -30 2 0 {name=l4 lab=q0n}
C {lab_pin.sym} -20 -80 0 0 {name=l5 lab=VDD}
C {lab_pin.sym} 20 80 2 0 {name=l6 lab=VSS}
C {dff_tg_hv_qn.sym} 700 0 0 0 {name=XQ0B}
C {lab_pin.sym} 660 -20 0 0 {name=l7 lab=Dq0b}
C {lab_pin.sym} 660 20 0 0 {name=l8 lab=CK}
C {lab_pin.sym} 740 0 2 0 {name=l9 lab=q0_b}
C {lab_pin.sym} 740 -30 2 0 {name=l10 lab=q0n_b}
C {lab_pin.sym} 680 -80 0 0 {name=l11 lab=VDD}
C {lab_pin.sym} 720 80 2 0 {name=l12 lab=VSS}
C {dff_tg_hv_qn.sym} 1400 0 0 0 {name=XQ0N}
C {lab_pin.sym} 1360 -20 0 0 {name=l13 lab=Dq0n}
C {lab_pin.sym} 1360 20 0 0 {name=l14 lab=CK}
C {lab_pin.sym} 1440 0 2 0 {name=l15 lab=q0n_q}
C {lab_pin.sym} 1440 -30 2 0 {name=l16 lab=q0_f}
C {lab_pin.sym} 1380 -80 0 0 {name=l17 lab=VDD}
C {lab_pin.sym} 1420 80 2 0 {name=l18 lab=VSS}
C {dff_tg_hv_qn.sym} 2100 0 0 0 {name=XQ1}
C {lab_pin.sym} 2060 -20 0 0 {name=l19 lab=Dq1}
C {lab_pin.sym} 2060 20 0 0 {name=l20 lab=CK}
C {lab_pin.sym} 2140 0 2 0 {name=l21 lab=q1}
C {lab_pin.sym} 2140 -30 2 0 {name=l22 lab=q1n}
C {lab_pin.sym} 2080 -80 0 0 {name=l23 lab=VDD}
C {lab_pin.sym} 2120 80 2 0 {name=l24 lab=VSS}
C {dff_tg_hv_qn.sym} 2800 0 0 0 {name=XU0}
C {lab_pin.sym} 2760 -20 0 0 {name=l25 lab=Du0}
C {lab_pin.sym} 2760 20 0 0 {name=l26 lab=CK}
C {lab_pin.sym} 2840 0 2 0 {name=l27 lab=u0}
C {lab_pin.sym} 2840 -30 2 0 {name=l28 lab=u0n}
C {lab_pin.sym} 2780 -80 0 0 {name=l29 lab=VDD}
C {lab_pin.sym} 2820 80 2 0 {name=l30 lab=VSS}
C {dff_tg_hv_qn.sym} 3500 0 0 0 {name=XU1}
C {lab_pin.sym} 3460 -20 0 0 {name=l31 lab=Du1}
C {lab_pin.sym} 3460 20 0 0 {name=l32 lab=CK}
C {lab_pin.sym} 3540 0 2 0 {name=l33 lab=u1}
C {lab_pin.sym} 3540 -30 2 0 {name=l34 lab=u1n}
C {lab_pin.sym} 3480 -80 0 0 {name=l35 lab=VDD}
C {lab_pin.sym} 3520 80 2 0 {name=l36 lab=VSS}
C {dff_tg_hv_qn.sym} 0 400 0 0 {name=XU2}
C {lab_pin.sym} -40 380 0 0 {name=l37 lab=Du2}
C {lab_pin.sym} -40 420 0 0 {name=l38 lab=CK}
C {lab_pin.sym} 40 400 2 0 {name=l39 lab=u2}
C {lab_pin.sym} 40 370 2 0 {name=l40 lab=u2n}
C {lab_pin.sym} -20 320 0 0 {name=l41 lab=VDD}
C {lab_pin.sym} 20 480 2 0 {name=l42 lab=VSS}
C {dff_tg_hv_qn.sym} 700 400 0 0 {name=XFT}
C {lab_pin.sym} 660 380 0 0 {name=l43 lab=DT}
C {lab_pin.sym} 660 420 0 0 {name=l44 lab=CK}
C {lab_pin.sym} 740 400 2 0 {name=l45 lab=tc_q}
C {lab_pin.sym} 740 370 2 0 {name=l46 lab=TCNI}
C {lab_pin.sym} 680 320 0 0 {name=l47 lab=VDD}
C {lab_pin.sym} 720 480 2 0 {name=l48 lab=VSS}
C {dff_tg_hv_qn.sym} 1400 400 0 0 {name=XFTN}
C {lab_pin.sym} 1360 380 0 0 {name=l49 lab=DTN}
C {lab_pin.sym} 1360 420 0 0 {name=l50 lab=CK}
C {lab_pin.sym} 1440 400 2 0 {name=l51 lab=tcn_q}
C {lab_pin.sym} 1440 370 2 0 {name=l52 lab=TCI}
C {lab_pin.sym} 1380 320 0 0 {name=l53 lab=VDD}
C {lab_pin.sym} 1420 480 2 0 {name=l54 lab=VSS}
C {inv2x_hv.sym} 2100 400 0 0 {name=XBTC1}
C {lab_pin.sym} 2060 400 0 0 {name=l55 lab=TCNI}
C {lab_pin.sym} 2140 400 2 0 {name=l56 lab=TC}
C {lab_pin.sym} 2080 360 0 0 {name=l57 lab=VDD}
C {lab_pin.sym} 2120 440 2 0 {name=l58 lab=VSS}
C {inv2x_hv.sym} 2800 400 0 0 {name=XBTCN1}
C {lab_pin.sym} 2760 400 0 0 {name=l59 lab=TCI}
C {lab_pin.sym} 2840 400 2 0 {name=l60 lab=TCN}
C {lab_pin.sym} 2780 360 0 0 {name=l61 lab=VDD}
C {lab_pin.sym} 2820 440 2 0 {name=l62 lab=VSS}
C {nand2_hv.sym} 3500 400 0 0 {name=XDQ0}
C {lab_pin.sym} 3460 380 0 0 {name=l63 lab=q0}
C {lab_pin.sym} 3460 420 0 0 {name=l64 lab=q1}
C {lab_pin.sym} 3540 400 2 0 {name=l65 lab=Dq0}
C {lab_pin.sym} 3480 320 0 0 {name=l66 lab=VDD}
C {lab_pin.sym} 3520 480 2 0 {name=l67 lab=VSS}
C {nand2_hv.sym} 0 800 0 0 {name=XDQ0B}
C {lab_pin.sym} -40 780 0 0 {name=l68 lab=q0}
C {lab_pin.sym} -40 820 0 0 {name=l69 lab=q1}
C {lab_pin.sym} 40 800 2 0 {name=l70 lab=Dq0b}
C {lab_pin.sym} -20 720 0 0 {name=l71 lab=VDD}
C {lab_pin.sym} 20 880 2 0 {name=l72 lab=VSS}
C {nor2_hv.sym} 700 800 0 0 {name=XDQ0N}
C {lab_pin.sym} 660 780 0 0 {name=l73 lab=q0n}
C {lab_pin.sym} 660 820 0 0 {name=l74 lab=q1n}
C {lab_pin.sym} 740 800 2 0 {name=l75 lab=Dq0n}
C {lab_pin.sym} 680 720 0 0 {name=l76 lab=VDD}
C {lab_pin.sym} 720 880 2 0 {name=l77 lab=VSS}
C {nand2_hv.sym} 1400 800 0 0 {name=XDQ1}
C {lab_pin.sym} 1360 780 0 0 {name=l78 lab=q0n}
C {lab_pin.sym} 1360 820 0 0 {name=l79 lab=sw}
C {lab_pin.sym} 1440 800 2 0 {name=l80 lab=Dq1}
C {lab_pin.sym} 1380 720 0 0 {name=l81 lab=VDD}
C {lab_pin.sym} 1420 880 2 0 {name=l82 lab=VSS}
C {nand2_hv.sym} 2100 800 0 0 {name=XDTN}
C {lab_pin.sym} 2060 780 0 0 {name=l83 lab=q0n}
C {lab_pin.sym} 2060 820 0 0 {name=l84 lab=ueq1}
C {lab_pin.sym} 2140 800 2 0 {name=l85 lab=DTN}
C {lab_pin.sym} 2080 720 0 0 {name=l86 lab=VDD}
C {lab_pin.sym} 2120 880 2 0 {name=l87 lab=VSS}
C {nor2_hv.sym} 2800 800 0 0 {name=XDT}
C {lab_pin.sym} 2760 780 0 0 {name=l88 lab=q0_f}
C {lab_pin.sym} 2760 820 0 0 {name=l89 lab=ueq1n}
C {lab_pin.sym} 2840 800 2 0 {name=l90 lab=DT}
C {lab_pin.sym} 2780 720 0 0 {name=l91 lab=VDD}
C {lab_pin.sym} 2820 880 2 0 {name=l92 lab=VSS}
C {nor2_hv.sym} 3500 800 0 0 {name=XUREL}
C {lab_pin.sym} 3460 780 0 0 {name=l93 lab=u2}
C {lab_pin.sym} 3460 820 0 0 {name=l94 lab=u1}
C {lab_pin.sym} 3540 800 2 0 {name=l95 lab=urel}
C {lab_pin.sym} 3480 720 0 0 {name=l96 lab=VDD}
C {lab_pin.sym} 3520 880 2 0 {name=l97 lab=VSS}
C {inv_hv.sym} 0 1200 0 0 {name=XURELN}
C {lab_pin.sym} -40 1200 0 0 {name=l98 lab=urel}
C {lab_pin.sym} 40 1200 2 0 {name=l99 lab=ureln}
C {lab_pin.sym} -20 1160 0 0 {name=l100 lab=VDD}
C {lab_pin.sym} 20 1240 2 0 {name=l101 lab=VSS}
C {nand2_hv.sym} 700 1200 0 0 {name=XUEQ1N}
C {lab_pin.sym} 660 1180 0 0 {name=l102 lab=urel}
C {lab_pin.sym} 660 1220 0 0 {name=l103 lab=u0}
C {lab_pin.sym} 740 1200 2 0 {name=l104 lab=ueq1n}
C {lab_pin.sym} 680 1120 0 0 {name=l105 lab=VDD}
C {lab_pin.sym} 720 1280 2 0 {name=l106 lab=VSS}
C {inv_hv.sym} 1400 1200 0 0 {name=XUEQ1}
C {lab_pin.sym} 1360 1200 0 0 {name=l107 lab=ueq1n}
C {lab_pin.sym} 1440 1200 2 0 {name=l108 lab=ueq1}
C {lab_pin.sym} 1380 1160 0 0 {name=l109 lab=VDD}
C {lab_pin.sym} 1420 1240 2 0 {name=l110 lab=VSS}
C {nand2_hv.sym} 2100 1200 0 0 {name=XSWN}
C {lab_pin.sym} 2060 1180 0 0 {name=l111 lab=ueq1}
C {lab_pin.sym} 2060 1220 0 0 {name=l112 lab=M0}
C {lab_pin.sym} 2140 1200 2 0 {name=l113 lab=swn}
C {lab_pin.sym} 2080 1120 0 0 {name=l114 lab=VDD}
C {lab_pin.sym} 2120 1280 2 0 {name=l115 lab=VSS}
C {inv_hv.sym} 2800 1200 0 0 {name=XSW}
C {lab_pin.sym} 2760 1200 0 0 {name=l116 lab=swn}
C {lab_pin.sym} 2840 1200 2 0 {name=l117 lab=sw}
C {lab_pin.sym} 2780 1160 0 0 {name=l118 lab=VDD}
C {lab_pin.sym} 2820 1240 2 0 {name=l119 lab=VSS}
C {nand2_hv.sym} 3500 1200 0 0 {name=XD1A}
C {lab_pin.sym} 3460 1180 0 0 {name=l120 lab=u1}
C {lab_pin.sym} 3460 1220 0 0 {name=l121 lab=u0}
C {lab_pin.sym} 3540 1200 2 0 {name=l122 lab=d1a}
C {lab_pin.sym} 3480 1120 0 0 {name=l123 lab=VDD}
C {lab_pin.sym} 3520 1280 2 0 {name=l124 lab=VSS}
C {nand2_hv.sym} 0 1600 0 0 {name=XD1B}
C {lab_pin.sym} -40 1580 0 0 {name=l125 lab=u1n}
C {lab_pin.sym} -40 1620 0 0 {name=l126 lab=u0n}
C {lab_pin.sym} 40 1600 2 0 {name=l127 lab=d1b}
C {lab_pin.sym} -20 1520 0 0 {name=l128 lab=VDD}
C {lab_pin.sym} 20 1680 2 0 {name=l129 lab=VSS}
C {nand2_hv.sym} 700 1600 0 0 {name=XD1}
C {lab_pin.sym} 660 1580 0 0 {name=l130 lab=d1a}
C {lab_pin.sym} 660 1620 0 0 {name=l131 lab=d1b}
C {lab_pin.sym} 740 1600 2 0 {name=l132 lab=dec1}
C {lab_pin.sym} 680 1520 0 0 {name=l133 lab=VDD}
C {lab_pin.sym} 720 1680 2 0 {name=l134 lab=VSS}
C {nor2_hv.sym} 1400 1600 0 0 {name=XB2}
C {lab_pin.sym} 1360 1580 0 0 {name=l135 lab=u1}
C {lab_pin.sym} 1360 1620 0 0 {name=l136 lab=u0}
C {lab_pin.sym} 1440 1600 2 0 {name=l137 lab=br2}
C {lab_pin.sym} 1380 1520 0 0 {name=l138 lab=VDD}
C {lab_pin.sym} 1420 1680 2 0 {name=l139 lab=VSS}
C {inv_hv.sym} 2100 1600 0 0 {name=XB2N}
C {lab_pin.sym} 2060 1600 0 0 {name=l140 lab=br2}
C {lab_pin.sym} 2140 1600 2 0 {name=l141 lab=br2n}
C {lab_pin.sym} 2080 1560 0 0 {name=l142 lab=VDD}
C {lab_pin.sym} 2120 1640 2 0 {name=l143 lab=VSS}
C {nand2_hv.sym} 2800 1600 0 0 {name=XD2A}
C {lab_pin.sym} 2760 1580 0 0 {name=l144 lab=u2}
C {lab_pin.sym} 2760 1620 0 0 {name=l145 lab=br2n}
C {lab_pin.sym} 2840 1600 2 0 {name=l146 lab=d2a}
C {lab_pin.sym} 2780 1520 0 0 {name=l147 lab=VDD}
C {lab_pin.sym} 2820 1680 2 0 {name=l148 lab=VSS}
C {nand2_hv.sym} 3500 1600 0 0 {name=XD2B}
C {lab_pin.sym} 3460 1580 0 0 {name=l149 lab=u2n}
C {lab_pin.sym} 3460 1620 0 0 {name=l150 lab=br2}
C {lab_pin.sym} 3540 1600 2 0 {name=l151 lab=d2b}
C {lab_pin.sym} 3480 1520 0 0 {name=l152 lab=VDD}
C {lab_pin.sym} 3520 1680 2 0 {name=l153 lab=VSS}
C {nand2_hv.sym} 0 2000 0 0 {name=XD2}
C {lab_pin.sym} -40 1980 0 0 {name=l154 lab=d2a}
C {lab_pin.sym} -40 2020 0 0 {name=l155 lab=d2b}
C {lab_pin.sym} 40 2000 2 0 {name=l156 lab=dec2}
C {lab_pin.sym} -20 1920 0 0 {name=l157 lab=VDD}
C {lab_pin.sym} 20 2080 2 0 {name=l158 lab=VSS}
C {nand2_hv.sym} 700 2000 0 0 {name=XN0A}
C {lab_pin.sym} 660 1980 0 0 {name=l159 lab=urel}
C {lab_pin.sym} 660 2020 0 0 {name=l160 lab=M1}
C {lab_pin.sym} 740 2000 2 0 {name=l161 lab=n0a}
C {lab_pin.sym} 680 1920 0 0 {name=l162 lab=VDD}
C {lab_pin.sym} 720 2080 2 0 {name=l163 lab=VSS}
C {nand2_hv.sym} 1400 2000 0 0 {name=XN0B}
C {lab_pin.sym} 1360 1980 0 0 {name=l164 lab=ureln}
C {lab_pin.sym} 1360 2020 0 0 {name=l165 lab=u0n}
C {lab_pin.sym} 1440 2000 2 0 {name=l166 lab=n0b}
C {lab_pin.sym} 1380 1920 0 0 {name=l167 lab=VDD}
C {lab_pin.sym} 1420 2080 2 0 {name=l168 lab=VSS}
C {nand2_hv.sym} 2100 2000 0 0 {name=XN0}
C {lab_pin.sym} 2060 1980 0 0 {name=l169 lab=n0a}
C {lab_pin.sym} 2060 2020 0 0 {name=l170 lab=n0b}
C {lab_pin.sym} 2140 2000 2 0 {name=l171 lab=nu0}
C {lab_pin.sym} 2080 1920 0 0 {name=l172 lab=VDD}
C {lab_pin.sym} 2120 2080 2 0 {name=l173 lab=VSS}
C {nand2_hv.sym} 2800 2000 0 0 {name=XN1A}
C {lab_pin.sym} 2760 1980 0 0 {name=l174 lab=urel}
C {lab_pin.sym} 2760 2020 0 0 {name=l175 lab=M2}
C {lab_pin.sym} 2840 2000 2 0 {name=l176 lab=n1a}
C {lab_pin.sym} 2780 1920 0 0 {name=l177 lab=VDD}
C {lab_pin.sym} 2820 2080 2 0 {name=l178 lab=VSS}
C {nand2_hv.sym} 3500 2000 0 0 {name=XN1B}
C {lab_pin.sym} 3460 1980 0 0 {name=l179 lab=ureln}
C {lab_pin.sym} 3460 2020 0 0 {name=l180 lab=dec1}
C {lab_pin.sym} 3540 2000 2 0 {name=l181 lab=n1b}
C {lab_pin.sym} 3480 1920 0 0 {name=l182 lab=VDD}
C {lab_pin.sym} 3520 2080 2 0 {name=l183 lab=VSS}
C {nand2_hv.sym} 0 2400 0 0 {name=XN1}
C {lab_pin.sym} -40 2380 0 0 {name=l184 lab=n1a}
C {lab_pin.sym} -40 2420 0 0 {name=l185 lab=n1b}
C {lab_pin.sym} 40 2400 2 0 {name=l186 lab=nu1}
C {lab_pin.sym} -20 2320 0 0 {name=l187 lab=VDD}
C {lab_pin.sym} 20 2480 2 0 {name=l188 lab=VSS}
C {nand2_hv.sym} 700 2400 0 0 {name=XN2A}
C {lab_pin.sym} 660 2380 0 0 {name=l189 lab=urel}
C {lab_pin.sym} 660 2420 0 0 {name=l190 lab=M3}
C {lab_pin.sym} 740 2400 2 0 {name=l191 lab=n2a}
C {lab_pin.sym} 680 2320 0 0 {name=l192 lab=VDD}
C {lab_pin.sym} 720 2480 2 0 {name=l193 lab=VSS}
C {nand2_hv.sym} 1400 2400 0 0 {name=XN2B}
C {lab_pin.sym} 1360 2380 0 0 {name=l194 lab=ureln}
C {lab_pin.sym} 1360 2420 0 0 {name=l195 lab=dec2}
C {lab_pin.sym} 1440 2400 2 0 {name=l196 lab=n2b}
C {lab_pin.sym} 1380 2320 0 0 {name=l197 lab=VDD}
C {lab_pin.sym} 1420 2480 2 0 {name=l198 lab=VSS}
C {nand2_hv.sym} 2100 2400 0 0 {name=XN2}
C {lab_pin.sym} 2060 2380 0 0 {name=l199 lab=n2a}
C {lab_pin.sym} 2060 2420 0 0 {name=l200 lab=n2b}
C {lab_pin.sym} 2140 2400 2 0 {name=l201 lab=nu2}
C {lab_pin.sym} 2080 2320 0 0 {name=l202 lab=VDD}
C {lab_pin.sym} 2120 2480 2 0 {name=l203 lab=VSS}
C {nand2_hv.sym} 2800 2400 0 0 {name=XM0A}
C {lab_pin.sym} 2760 2380 0 0 {name=l204 lab=q0n_b}
C {lab_pin.sym} 2760 2420 0 0 {name=l205 lab=nu0}
C {lab_pin.sym} 2840 2400 2 0 {name=l206 lab=m0a}
C {lab_pin.sym} 2780 2320 0 0 {name=l207 lab=VDD}
C {lab_pin.sym} 2820 2480 2 0 {name=l208 lab=VSS}
C {nand2_hv.sym} 3500 2400 0 0 {name=XM0B}
C {lab_pin.sym} 3460 2380 0 0 {name=l209 lab=q0_f}
C {lab_pin.sym} 3460 2420 0 0 {name=l210 lab=u0}
C {lab_pin.sym} 3540 2400 2 0 {name=l211 lab=m0b}
C {lab_pin.sym} 3480 2320 0 0 {name=l212 lab=VDD}
C {lab_pin.sym} 3520 2480 2 0 {name=l213 lab=VSS}
C {nand2_hv.sym} 0 2800 0 0 {name=XM0}
C {lab_pin.sym} -40 2780 0 0 {name=l214 lab=m0a}
C {lab_pin.sym} -40 2820 0 0 {name=l215 lab=m0b}
C {lab_pin.sym} 40 2800 2 0 {name=l216 lab=Du0}
C {lab_pin.sym} -20 2720 0 0 {name=l217 lab=VDD}
C {lab_pin.sym} 20 2880 2 0 {name=l218 lab=VSS}
C {nand2_hv.sym} 700 2800 0 0 {name=XM1A}
C {lab_pin.sym} 660 2780 0 0 {name=l219 lab=q0n_b}
C {lab_pin.sym} 660 2820 0 0 {name=l220 lab=nu1}
C {lab_pin.sym} 740 2800 2 0 {name=l221 lab=m1a}
C {lab_pin.sym} 680 2720 0 0 {name=l222 lab=VDD}
C {lab_pin.sym} 720 2880 2 0 {name=l223 lab=VSS}
C {nand2_hv.sym} 1400 2800 0 0 {name=XM1B}
C {lab_pin.sym} 1360 2780 0 0 {name=l224 lab=q0_f}
C {lab_pin.sym} 1360 2820 0 0 {name=l225 lab=u1}
C {lab_pin.sym} 1440 2800 2 0 {name=l226 lab=m1b}
C {lab_pin.sym} 1380 2720 0 0 {name=l227 lab=VDD}
C {lab_pin.sym} 1420 2880 2 0 {name=l228 lab=VSS}
C {nand2_hv.sym} 2100 2800 0 0 {name=XM1}
C {lab_pin.sym} 2060 2780 0 0 {name=l229 lab=m1a}
C {lab_pin.sym} 2060 2820 0 0 {name=l230 lab=m1b}
C {lab_pin.sym} 2140 2800 2 0 {name=l231 lab=Du1}
C {lab_pin.sym} 2080 2720 0 0 {name=l232 lab=VDD}
C {lab_pin.sym} 2120 2880 2 0 {name=l233 lab=VSS}
C {nand2_hv.sym} 2800 2800 0 0 {name=XM2A}
C {lab_pin.sym} 2760 2780 0 0 {name=l234 lab=q0n_b}
C {lab_pin.sym} 2760 2820 0 0 {name=l235 lab=nu2}
C {lab_pin.sym} 2840 2800 2 0 {name=l236 lab=m2a}
C {lab_pin.sym} 2780 2720 0 0 {name=l237 lab=VDD}
C {lab_pin.sym} 2820 2880 2 0 {name=l238 lab=VSS}
C {nand2_hv.sym} 3500 2800 0 0 {name=XM2B}
C {lab_pin.sym} 3460 2780 0 0 {name=l239 lab=q0_f}
C {lab_pin.sym} 3460 2820 0 0 {name=l240 lab=u2}
C {lab_pin.sym} 3540 2800 2 0 {name=l241 lab=m2b}
C {lab_pin.sym} 3480 2720 0 0 {name=l242 lab=VDD}
C {lab_pin.sym} 3520 2880 2 0 {name=l243 lab=VSS}
C {nand2_hv.sym} 0 3200 0 0 {name=XM2}
C {lab_pin.sym} -40 3180 0 0 {name=l244 lab=m2a}
C {lab_pin.sym} -40 3220 0 0 {name=l245 lab=m2b}
C {lab_pin.sym} 40 3200 2 0 {name=l246 lab=Du2}
C {lab_pin.sym} -20 3120 0 0 {name=l247 lab=VDD}
C {lab_pin.sym} 20 3280 2 0 {name=l248 lab=VSS}
C {ipin.sym} -900 -200 0 0 {name=p1 lab=CK}
C {ipin.sym} -900 -100 0 0 {name=p2 lab=M0}
C {ipin.sym} -900 0 0 0 {name=p3 lab=M1}
C {ipin.sym} -900 100 0 0 {name=p4 lab=M2}
C {ipin.sym} -900 200 0 0 {name=p5 lab=M3}
C {opin.sym} -900 300 0 0 {name=p6 lab=TC}
C {opin.sym} -900 400 0 0 {name=p7 lab=TCN}
C {opin.sym} -900 700 0 0 {name=p10 lab=TCI}
C {opin.sym} -900 800 0 0 {name=p11 lab=TCNI}
C {iopin.sym} -900 500 0 0 {name=p8 lab=VDD}
C {iopin.sym} -900 600 0 0 {name=p9 lab=VSS}
