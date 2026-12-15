#!/usr/bin/env python3
"""v5 - Batavia 1628, grafis gerak dengan ILUSTRASI BERGERAK (bukan cuma tulisan)."""
import math, subprocess, os
from PIL import Image, ImageDraw
import render3 as R

W, H, FPS = R.W, R.H, R.FPS
DUR = 40.0
N = int(DUR*FPS)
M = R.M
NAVY, CREAM, PAPER, RED, YEL = R.NAVY, R.CREAM, R.PAPER, R.RED, R.YEL
F, big, chip, wrap, eo, lerp, cl, mix = R.F, R.big, R.chip, R.wrap, R.eo, R.lerp, R.cl, R.mix

BOUNDS = [0, 4.6, 9.0, 14.0, 18.6, 23.2, 28.0, 32.4, 40.0]


def at(t):
    for i in range(len(BOUNDS)-1):
        if t < BOUNDS[i+1] or i == len(BOUNDS)-2:
            return t-BOUNDS[i], i
    return 0, 0


def spot(d, i):
    f = F("mono", 24)
    d.text((M, 96), "%02d / %02d" % (i+1, len(BOUNDS)-1), font=f, fill=NAVY)
    s = "ARSIP NUSANTARA"
    d.text((W-M-d.textlength(s, font=f), 96), s, font=f, fill=NAVY)


# ---------- ilustrasi dasar ----------
def panel(d, x0=M-6, y0=860, x1=W-M+6, y1=1680, col=CREAM):
    d.rectangle([x0, y0, x1, y1], fill=col, outline=NAVY, width=6)


def waves(d, y, t, x0=M+10, x1=W-M-10, amp=9, gap=54, col=NAVY, w=4, speed=60, phase=0.0):
    pts = []
    x = x0 - gap
    while x <= x1+gap:
        pts.append((cl(x, x0, x1), y+amp*math.sin((x+t*speed)*0.035+phase)))
        x += 12
    d.line(pts, fill=col, width=w, joint="curve")


def ship(d, cx, cy, s, t, hull=NAVY, sail=CREAM, flag=RED, flip=1):
    x = lambda v: cx+v*s*flip
    y = lambda v: cy+v*s
    d.polygon([(x(-120), y(-40)), (x(120), y(-40)), (x(92), y(0)), (x(-88), y(0))], fill=hull)
    d.line([(x(-140), y(-52)), (x(130), y(-52))], fill=hull, width=max(3, int(6*s)))
    d.line([(x(0), y(-40)), (x(0), y(-210))], fill=hull, width=max(3, int(7*s)))
    for sgn in (1, -1):
        a, b = (8, 104) if sgn == 1 else (-8, -82)
        top = -198 if sgn == 1 else -178
        bot = -58 if sgn == 1 else -70
        pts = [(x(a), y(top)), (x(b), y(-150)), (x(b*0.92), y(bot+(-12 if sgn == 1 else 0))), (x(a), y(bot))]
        d.polygon(pts, fill=sail)
        d.line(pts+[pts[0]], fill=hull, width=max(2, int(5*s)))
    wave = 6*math.sin(t*7+0.5)
    d.polygon([(x(0), y(-210)), (x(0)+46*s*flip, y(-200+wave)), (x(0), y(-184))], fill=flag)


def soldier(d, x, y, s, t, flip=1, col=NAVY, spear=True):
    xf = lambda v: x+v*s*flip
    yf = lambda v: y+v*s
    sw = math.sin(t)*22
    d.line([(xf(0), yf(-60)), (xf(sw), yf(0))], fill=col, width=max(3, int(9*s)))
    d.line([(xf(0), yf(-60)), (xf(-sw), yf(0))], fill=col, width=max(3, int(9*s)))
    d.line([(xf(0), yf(-62)), (xf(0), yf(-128))], fill=col, width=max(4, int(14*s)))
    r = 17*s
    d.ellipse([xf(0)-r, yf(-158)-r, xf(0)+r, yf(-158)+r], fill=col)
    d.line([(xf(-22), yf(-172)), (xf(22), yf(-172))], fill=col, width=max(3, int(6*s)))
    d.line([(xf(4), yf(-116)), (xf(30), yf(-92))], fill=col, width=max(3, int(8*s)))
    if spear:
        d.line([(xf(34), yf(-200)), (xf(34), yf(-4))], fill=col, width=max(2, int(4*s)))
        d.polygon([(xf(34), yf(-218)), (xf(26), yf(-198)), (xf(42), yf(-198))], fill=col)


def granary(d, cx, by, s, wall=CREAM, roof=YEL, col=NAVY):
    x = lambda v: cx+v*s
    y = lambda v: by-v*s
    d.rectangle([x(-92), y(150), x(92), y(0)], fill=wall, outline=col, width=max(3, int(6*s)))
    d.polygon([(x(-122), y(150)), (x(0), y(268)), (x(122), y(150))], fill=roof)
    d.line([(x(-122), y(150)), (x(0), y(268)), (x(122), y(150))], fill=col, width=max(3, int(6*s)), joint="curve")
    for k in range(3):
        d.line([(x(-92), y(46+k*36)), (x(92), y(46+k*36))], fill=col, width=max(2, int(4*s)))
    d.rectangle([x(-20), y(44), x(20), y(0)], fill=col)


def hill(d, cx, by, w, h, col=CREAM, line=NAVY, clipx=(M+2, W-M-2)):
    pts = []
    for i in range(31):
        a = i/30.0
        px = cx-w/2+w*a
        if clipx[0] <= px <= clipx[1]:
            pts.append((px, by-h*math.sin(a*math.pi)))
    if len(pts) < 2:
        return
    if abs(pts[0][0]-clipx[0]) > 1 and cx-w/2 < clipx[0]:
        pts.insert(0, (clipx[0], by))
    if abs(pts[-1][0]-clipx[1]) > 1 and cx+w/2 > clipx[1]:
        pts.append((clipx[1], by))
    d.polygon(pts, fill=col)
    d.line(pts, fill=line, width=5, joint="curve")


def tree(d, cx, by, s, col=NAVY, fill=CREAM):
    d.rectangle([cx-5*s, by-70*s, cx+5*s, by], fill=col)
    d.ellipse([cx-42*s, by-150*s, cx+42*s, by-62*s], fill=fill, outline=col, width=max(3, int(5*s)))


def flame(d, cx, by, s, t, ph=0):
    for (col, k) in [(RED, 1.0), (YEL, 0.72), (CREAM, 0.4)]:
        h = (150*s*k)*(0.78+0.22*math.sin(t*10+ph+k*2))
        pts = [(cx-70*s*k, by), (cx-40*s*k, by-h*0.45), (cx-18*s*k, by-h*0.8),
               (cx, by-h), (cx+20*s*k, by-h*0.74), (cx+42*s*k, by-h*0.42), (cx+70*s*k, by)]
        d.polygon(pts, fill=col)


def mosquito(d, cx, cy, s, t, ph=0):
    wf = math.sin(t*40+ph)
    d.ellipse([cx-10*s, cy-8*s, cx+12*s, cy+8*s], fill=NAVY)
    d.ellipse([cx+8*s, cy-7*s, cx+20*s, cy+3*s], fill=NAVY)
    d.line([(cx+18*s, cy-2*s), (cx+40*s, cy+4*s)], fill=NAVY, width=max(2, int(3*s)))
    d.line([(cx+10*s, cy-8*s), (cx+4*s, cy-26*s-8*wf*s)], fill=NAVY, width=max(2, int(3*s)))
    d.line([(cx+16*s, cy-8*s), (cx+22*s, cy-26*s+8*wf*s)], fill=NAVY, width=max(2, int(3*s)))
    d.line([(cx-4*s, cy-6*s), (cx-22*s, cy-18*s-6*wf*s)], fill=NAVY, width=max(2, int(2*s)))
    d.line([(cx, cy+8*s), (cx-8*s, cy+26*s)], fill=NAVY, width=max(2, int(2*s)))


def bez(p0, p1, p2, n=60):
    pts = []
    for i in range(n+1):
        u = i/n
        pts.append(((1-u)**2*p0[0]+2*(1-u)*u*p1[0]+u*u*p2[0],
                    (1-u)**2*p0[1]+2*(1-u)*u*p1[1]+u*u*p2[1]))
    return pts


# ---------- shot ----------
def shot0(img, d, tl):
    big(d, ["KENAPA", "MATARAM", "GAGAL?"], M, 360, size=150, gap=150, col=NAVY)
    panel(d, y0=900, y1=1660)
    d.text((M+30, 930), "BATAVIA, 1628", font=F("mono", 32), fill=RED)
    d.line([(M+12, 1260), (W-M-12, 1260)], fill=NAVY, width=3)
    for k in range(3):
        waves(d, 1340+k*90, tl, amp=8+k*2, speed=70+k*20, phase=k*1.7)
    p = eo((tl-0.3)/2.4)
    ship(d, lerp(W+170, 430, p), 1255+7*math.sin(tl*3.2), 1.3, tl, hull=NAVY, sail=CREAM, flag=RED)
    ship(d, lerp(W+420, 880, eo((tl-0.9)/2.6)), 1300+6*math.sin(tl*2.8+1), 0.7, tl+1, hull=NAVY, sail=YEL, flag=RED)
    if eo((tl-1.9)/0.5) > 0:
        chip(d, M+36, 1560, "DUA SERANGAN, DUA KALI GAGAL", size=26)


def shot1(img, d, tl):
    big(d, ["DUA KALI", "MENCOBA."], M, 360, size=160, gap=162, col=NAVY)
    panel(d, y0=840, y1=1660)
    jawa = [(M+20, 1230), (240, 1160), (430, 1190), (640, 1130), (840, 1100), (W-M-18, 1140),
            (W-M-30, 1260), (940, 1340), (760, 1380), (560, 1430), (380, 1460), (200, 1420), (M+16, 1360)]
    d.polygon(jawa, fill=PAPER)
    d.line(jawa+[jawa[0]], fill=NAVY, width=6, joint="curve")
    A = (300, 1250)
    B = (860, 1190)
    d.ellipse([B[0]-12, B[1]-12, B[0]+12, B[1]+12], fill=RED)
    d.text((B[0]-40, B[1]-146), "BATAVIA", font=F("mono", 28), fill=RED)
    d.ellipse([A[0]-12, A[1]-12, A[0]+12, A[1]+12], fill=NAVY)
    d.text((A[0]-150, A[1]+24), "MATARAM", font=F("mono", 28), fill=NAVY)
    routes = [((300, 1250), (470, 990), (860, 1190), 0.5, RED, "1628"),
              ((300, 1250), (470, 1500), (860, 1190), 1.5, NAVY, "1629")]
    done = 0
    for (p0, p1, p2, t0, col, lbl) in routes:
        pts = bez(p0, p1, p2, 90)
        prog = eo((tl-t0)/1.7)
        n = int(prog*90)
        for i in range(0, n, 4):
            d.line([pts[i], pts[min(i+1, 90)]], fill=col, width=5)
        if n > 2:
            hx, hy = pts[n]
            px, py = pts[max(0, n-3)]
            ang = math.atan2(hy-py, hx-px)
            sz = 28
            d.polygon([(hx+sz*math.cos(ang), hy+sz*math.sin(ang)),
                       (hx+sz*math.cos(ang+2.5), hy+sz*math.sin(ang+2.5)),
                       (hx+sz*math.cos(ang-2.5), hy+sz*math.sin(ang-2.5))], fill=col)
            mx_, my_ = pts[min(90, max(12, int(90*0.55)))]
            d.text((mx_-26, my_-64 if col == RED else my_+12), lbl, font=F("disp", 54), fill=col)
        if prog >= 0.99:
            done += 1
    for j in range(done):
        ox = j*34
        d.line([(B[0]-30+ox, B[1]-84), (B[0]+30+ox, B[1]-24)], fill=RED, width=10)
        d.line([(B[0]+30+ox, B[1]-84), (B[0]-30+ox, B[1]-24)], fill=RED, width=10)
    y = 1585
    p = eo((tl-0.3)/0.8)
    if p > 0:
        d.line([(M+90, y), (M+90+(W-2*M-180)*p, y)], fill=NAVY, width=6)
    for k, (lbl, xx) in enumerate([("1628", M+90), ("1629", W-M-200)]):
        q = eo((tl-0.4-k*0.2)/0.4)
        if q > 0:
            d.ellipse([xx-14, y-14, xx+14, y+14], fill=RED if k == 0 else NAVY)
            d.text((xx-36, y-86), lbl, font=F("disp", 52), fill=NAVY)


def shot2(img, d, tl):
    big(d, ["JALAN KAKI", "500 KM."], M, 360, size=156, gap=160, col=NAVY)
    panel(d, y0=780, y1=1660)
    scroll = tl*52
    for k in range(4):
        hx = ((k*420 - scroll) % 1900) - 200 + M
        hill(d, hx, 1330, 420, 190, col=CREAM)
    for k in range(3):
        tx = ((k*430 - scroll*1.6) % 1500) + M - 60
        if M+50 < tx < W-M-50:
            tree(d, tx, 1340, 0.9)
    d.line([(M+8, 1400), (W-M-8, 1400)], fill=NAVY, width=5)
    for k in range(14):
        gx = M+20 + ((k*96 + scroll*2.2) % (W-2*M-40))
        d.line([(gx, 1440), (gx+34, 1440)], fill=NAVY, width=3)
    step = tl*7.2
    for k in range(5):
        sx = 150+k*172
        by = 1400+18*(k % 2)
        bob = 6*math.sin(step*2+k*1.3)
        soldier(d, sx, by+bob, 1.05, step+k*1.4, flip=1, col=NAVY)
    km = int(500*cl((tl-0.4)/2.9))
    s = "%d KM" % km
    f = F("disp", 92)
    d.text((W-M-44-d.textlength(s, font=f), 832), s, font=f, fill=RED)
    d.text((M+36, 830), "MATARAM  >  BATAVIA", font=F("mono", 26), fill=NAVY)
    d.text((M+36, 880), "berjalan kaki, tanpa jalan beraspal", font=F("sans", 24), fill=NAVY)


def shot3(img, d, tl):
    big(d, ["BERAS", "JADI", "SENJATA."], M, 350, size=150, gap=152, col=NAVY)
    panel(d, y0=820, y1=1660)
    ty = 1480
    d.line([(M+20, ty), (W-M-20, ty)], fill=NAVY, width=5)
    for k in range(18):
        gx = M+30 + ((k*54 + tl*90) % (W-2*M-60))
        d.line([(gx, ty), (gx+22, ty)], fill=NAVY, width=5)
    for k in range(3):
        q = eo((tl-0.2-k*0.25)/0.5)
        gy = lerp(ty-340, ty-40, q)
        granary(d, 250+k*270, gy, 0.82, wall=CREAM, roof=YEL, col=NAVY)
    p = cl((tl-1.0)/1.8)
    n = int(p*7)
    for k in range(n):
        row = k//4
        bx = 190+k*118-(120 if row else 0)
        by = 1620-row*74
        d.rounded_rectangle([bx, by-60, bx+104, by], radius=26, fill=CREAM, outline=NAVY, width=5)
        d.line([(bx+24, by-44), (bx+80, by-44)], fill=NAVY, width=3)
        d.ellipse([bx+42, by-66, bx+66, by-54], fill=YEL, outline=NAVY, width=3)


def shot4(img, d, tl):
    big(d, ["LUMBUNG", "DIB.AKAR."], M, 360, size=158, gap=160, col=NAVY)
    panel(d, y0=820, y1=1660, col=CREAM)
    by = 1560
    d.line([(M+8, by), (W-M-8, by)], fill=NAVY, width=5)
    q = eo((tl-0.2)/0.5)
    granary(d, 300, lerp(by+300, by-20, q), 0.9, wall=CREAM, roof=YEL, col=NAVY)
    granary(d, 790, lerp(by+300, by-20, eo((tl-0.5)/0.5)), 0.78, wall=RED, roof=NAVY, col=NAVY)
    fp = eo((tl-0.7)/0.7)
    if fp > 0:
        for k, fx in enumerate([250, 350, 745, 835]):
            flame(d, fx, by-8, 0.72*fp, tl, ph=k*1.3)
    if tl > 0.9:
        for k in range(9):
            life = ((tl*0.55+k*0.37) % 1.0)
            sx = 300+((k % 3)-1)*70+math.sin(life*6+k)*26
            sy = by-200-life*330
            r = 26+life*44
            if sy > 870:
                d.ellipse([sx-r, sy-r, sx+r, sy+r], fill=CREAM, outline=NAVY, width=4)
    sp = eo((tl-1.5)/0.35)
    if sp > 0:
        cx, cy = W//2, 1010
        r = 110*(0.6+0.4*sp)
        d.ellipse([cx-r, cy-r, cx+r, cy+r], outline=RED, width=12)
        d.line([(cx-r*0.5, cy-r*0.5), (cx+r*0.5, cy+r*0.5)], fill=RED, width=14)
        d.line([(cx+r*0.5, cy-r*0.5), (cx-r*0.5, cy+r*0.5)], fill=RED, width=14)
    if tl > 1.7:
        chip(d, M+36, 846, "TANPA MAKAN, TANPA SERANGAN", size=22, fg=CREAM, bg=RED)


def shot5(img, d, tl):
    big(d, ["PENYAKIT", "IKUT", "BERTEMPUR."], M, 350, size=150, gap=152, col=NAVY)
    panel(d, y0=830, y1=1660)
    wy = 1340
    d.rectangle([M+10, wy, W-M-10, 1656], fill=CREAM, outline=NAVY, width=5)
    for k in range(3):
        waves(d, wy+30+k*90, tl*1.6, x0=M+14, x1=W-M-14, amp=10, gap=60, speed=40, phase=k*2.1)
        waves(d, wy+42+k*90, tl*1.6, x0=M+14, x1=W-M-14, amp=10, gap=60, speed=40, phase=k*2.1+1.4, w=3)
    for k in range(3):
        rr = 30+((tl*70+k*90) % 180)
        if rr < 150:
            d.ellipse([280+k*230-rr, wy+150-rr*0.32, 280+k*230+rr, wy+150+rr*0.32], outline=NAVY, width=3)
    for k in range(9):
        rx = 140+k*100
        if rx > W-M-30:
            break
        sway = 14*math.sin(tl*3+k*0.9)
        hgt = 120+(k % 3)*34
        for j in (-1, 0, 1):
            d.line([(rx+j*10, wy+6), (rx+j*10+sway*(1+0.2*j), wy+6-hgt)], fill=NAVY, width=5)
        d.ellipse([rx+sway-9, wy+6-hgt-26, rx+sway+9, wy+6-hgt+10], fill=NAVY)
    for k in range(6):
        mx = 200+((k*137+tl*130) % (W-420))
        my = 1020+80*math.sin(tl*2.2+k*1.7)+k*34
        mosquito(d, mx, my, 1.25, tl, ph=k*2.3)
    for k in range(7):
        a = tl*1.3+k
        px = 540+190*math.cos(a*0.9+k)+k*14
        py = 1540+60*math.sin(a*1.3+k*2)
        d.ellipse([px-9, py-9, px+9, py+9], fill=RED)
    if tl > 0.6:
        chip(d, M+36, 858, "RAWA, NYAMUK, AIR KOTOR", size=24, fg=CREAM, bg=NAVY)


def shot6(img, d, tl):
    big(d, ["LAUT", "BUKAN", "MILIKNYA."], M, 350, size=150, gap=152, col=NAVY)
    panel(d, y0=830, y1=1660)
    wy = 1180
    for k in range(4):
        waves(d, wy+130+k*86, tl, amp=9+k, speed=80+k*10, phase=k*1.9)
    for k in range(26):
        gx = 560+k*16
        if gx < W-M-14:
            d.line([(gx, 1130), (gx, 1130+30*math.sin(tl*4+k*0.5))], fill=RED, width=4)
    for k, (cx, sc) in enumerate([(620, 0.72), (780, 0.9), (935, 0.58)]):
        ship(d, cx, 1215+6*math.sin(tl*3+k), sc, tl+k, hull=NAVY, sail=CREAM, flag=RED)
    p = (tl/2.9) % 1.0
    ship(d, lerp(M+40, 600, p), 1370+5*math.sin(tl*4), 0.5, tl, hull=NAVY, sail=YEL, flag=YEL)
    d.polygon([(W-M-36, 1530), (W-M-150, 1470), (W-M-150, 1590)], fill=YEL, outline=NAVY)
    d.rectangle([W-M-160, 1430, W-M-40, 1600], fill=CREAM, outline=NAVY, width=5)
    d.text((W-M-420, 1620), "PASOKAN JALAN TERUS", font=F("mono", 26), fill=RED)
    q = eo((tl-0.7)/0.6)
    if q > 0:
        d.line([(M+40, 950), (M+40+(W-2*M-80)*q, 950)], fill=NAVY, width=4)


def shot7(img, d, tl):
    R.card(img, d, M-14, 380, W-M+14, 1690, seed=141, col=NAVY, rot=-1.0)
    big(d, ["KALAH", "DI PERUT,"], M+28, 420, size=172, gap=176, col=CREAM)
    big(d, ["BUKAN", "DI TEMBOK."], M+28, 780, size=172, gap=176, col=YEL)
    by = 1530
    x0, x1 = M+44, W-M-44
    d.line([(x0, by), (x1, by)], fill=CREAM, width=6)
    px = x0
    for w_, h_ in [(170, 100), (80, 196), (80, 100), (x1-x0-520, 100), (110, 100)]:
        d.rectangle([px, by-h_, cl(px+w_, x0, x1), by], outline=CREAM, width=5)
        px = cl(px+w_, x0, x1)
    d.rectangle([x0+150, by-200, x0+330, by], outline=CREAM, width=5)
    for k in range(4):
        d.rectangle([x0+150+k*48, by-232, x0+150+k*48+28, by-200], outline=CREAM, width=5)
    d.line([(x0+240, by-232), (x0+240, by-330)], fill=CREAM, width=5)
    wave = 10*math.sin(tl*6)
    d.polygon([(x0+240, by-330), (x0+300, by-314+wave), (x0+240, by-298)], fill=RED)
    cx, cy = W//2+200, 1450
    d.arc([cx-84, cy-70, cx+84, cy+80], 0, 180, fill=YEL, width=10)
    d.line([(cx-84, cy+5), (cx+84, cy+5)], fill=YEL, width=8)
    for k in range(3):
        hy = cy-40-abs(20*math.sin(tl*5+k*1.4))
        d.line([(cx-34+k*30, cy-58), (cx-42+k*30, hy-14)], fill=YEL, width=4)
    if eo((tl-1.2)/0.6) > 0:
        d.text((M+6, 1622), "Catatan: angka pasukan dan korban beda-beda antar sumber.", font=F("sans", 26), fill=CREAM)


SHOTS = [shot0, shot1, shot2, shot3, shot4, shot5, shot6, shot7]


def frame(i):
    t = i/FPS
    tl, si = at(t)
    img = R.BG.copy()
    R.halftone_overlay(img, 16)
    d = ImageDraw.Draw(img)
    SHOTS[si](img, d, tl)
    spot(d, si)
    e = 26
    img.paste(Image.new("RGB", (W, e), (242, 120, 110)), (0, 0), Image.new("L", (W, e), 22))
    img.paste(Image.new("RGB", (W, e), (120, 200, 240)), (0, H-e), Image.new("L", (W, e), 22))
    return img


def main():
    fb = R.FFMPEG
    os.makedirs(os.path.join(R.HERE, "out"), exist_ok=True)
    out = os.path.join(R.HERE, "out", "prototipe_v5.mp4")
    cmd = [fb, "-y", "-v", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (W, H), "-r", str(FPS), "-i", "-",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
           "-movflags", "+faststart", out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(N):
        p.stdin.write(frame(i).tobytes())
        if i % 150 == 0:
            print("f", i, flush=True)
    p.stdin.close()
    p.wait()
    print("ok", out, os.path.getsize(out))


if __name__ == "__main__":
    main()
