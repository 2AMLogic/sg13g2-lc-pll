v {xschem version=3.4.8RC file_version=1.3
sg13g2-lc-pll :: mc_conv -- CMOS (0/3.3 V) modulus control to CML: RIN/RB input divider (MC high puts bm at 0.756*VDD, so the tail Vce stays under BVCEO; RIN 10k -> 5k and RB 31k -> 15.6k at the same ratio, issue #97), 0.65*VDD reference divider (was 0.7*VDD: bm crossed it 0.55 ns after MC at 125 C because the margin was only 0.056*VDD; 0.107*VDD now. Not lower: at 0.625*VDD the off-side pair Vce reached 2.22 V at 3.630 V against BVCEO 2.2 V, issue #97), loaded pair
}
G {}
K {}
V {}
S {}
E {}
C {sg13g2_pr/rppd.sym} 400 0 0 0 {name=RIN model=rppd body=VSS spiceprefix=X w=1u b=0 m=1 l=19.3u}
C {lab_pin.sym} 400 -30 2 0 {name=l1 lab=MC}
C {lab_pin.sym} 400 30 2 0 {name=l2 lab=bm}
C {sg13g2_pr/rppd.sym} 800 0 0 0 {name=RD1 model=rppd body=VSS spiceprefix=X w=1u b=0 m=1 l=46.4u}
C {lab_pin.sym} 800 -30 2 0 {name=l3 lab=VDD}
C {lab_pin.sym} 800 30 2 0 {name=l4 lab=vr}
C {sg13g2_pr/rppd.sym} 1200 0 0 0 {name=RD2 model=rppd body=VSS spiceprefix=X w=1u b=0 m=1 l=85.7u}
C {lab_pin.sym} 1200 -30 2 0 {name=l5 lab=vr}
C {lab_pin.sym} 1200 30 2 0 {name=l6 lab=VSS}
C {sg13g2_pr/rppd.sym} 1600 0 0 0 {name=RL1 model=rppd body=VSS spiceprefix=X w=1u b=0 m=1 l=9.05u}
C {lab_pin.sym} 1600 -30 2 0 {name=l7 lab=VDD}
C {lab_pin.sym} 1600 30 2 0 {name=l8 lab=MCP}
C {sg13g2_pr/rppd.sym} 2000 0 0 0 {name=RL2 model=rppd body=VSS spiceprefix=X w=1u b=0 m=1 l=9.05u}
C {lab_pin.sym} 2000 -30 2 0 {name=l9 lab=VDD}
C {lab_pin.sym} 2000 30 2 0 {name=l10 lab=MCN}
C {sg13g2_pr/npn13G2v.sym} 2400 0 0 0 {name=QM1 model=npn13G2v Nx=1 El=1 spiceprefix=X}
C {lab_pin.sym} 2420 -30 2 0 {name=l11 lab=MCN}
C {lab_pin.sym} 2380 0 0 0 {name=l12 lab=bm}
C {lab_pin.sym} 2420 30 2 0 {name=l13 lab=t}
C {lab_pin.sym} 2420 0 2 0 {name=l14 lab=VSS}
C {sg13g2_pr/npn13G2v.sym} 400 400 0 0 {name=QM2 model=npn13G2v Nx=1 El=1 spiceprefix=X}
C {lab_pin.sym} 420 370 2 0 {name=l15 lab=MCP}
C {lab_pin.sym} 380 400 0 0 {name=l16 lab=vr}
C {lab_pin.sym} 420 430 2 0 {name=l17 lab=t}
C {lab_pin.sym} 420 400 2 0 {name=l18 lab=VSS}
C {sg13g2_pr/npn13G2v.sym} 800 400 0 0 {name=QT model=npn13G2v Nx=2 El=1 spiceprefix=X}
C {lab_pin.sym} 820 370 2 0 {name=l19 lab=t}
C {lab_pin.sym} 780 400 0 0 {name=l20 lab=IB}
C {lab_pin.sym} 820 430 2 0 {name=l21 lab=teT}
C {lab_pin.sym} 820 400 2 0 {name=l22 lab=VSS}
C {sg13g2_pr/rppd.sym} 1200 400 0 0 {name=RT model=rppd body=VSS spiceprefix=X w=2u b=0 m=1 l=9.05u}
C {lab_pin.sym} 1200 370 2 0 {name=l23 lab=teT}
C {lab_pin.sym} 1200 430 2 0 {name=l24 lab=VSS}
C {sg13g2_pr/rppd.sym} 1600 400 0 0 {name=RB model=rppd body=VSS spiceprefix=X w=1u b=0 m=1 l=60.3u}
C {lab_pin.sym} 1600 370 2 0 {name=l25 lab=bm}
C {lab_pin.sym} 1600 430 2 0 {name=l26 lab=VSS}
C {ipin.sym} -400 0 0 0 {name=p1 lab=MC}
C {ipin.sym} -400 100 0 0 {name=p2 lab=IB}
C {opin.sym} 1400 0 0 0 {name=p3 lab=MCP}
C {opin.sym} 1400 100 0 0 {name=p4 lab=MCN}
C {iopin.sym} -400 -300 0 0 {name=p5 lab=VDD}
C {iopin.sym} -400 -400 0 0 {name=p6 lab=VSS}
