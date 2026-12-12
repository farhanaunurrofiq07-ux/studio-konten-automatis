#!/usr/bin/env python3
"""v4 - topik sejarah Indonesia, gaya arsip cetak, 8 shot, 40 detik."""
import math, subprocess, os
from PIL import Image, ImageDraw, ImageFilter
import render3 as R

W, H, FPS = R.W, R.H, R.FPS
DUR = 40.0
N = int(DUR*FPS)
M = R.M
NAVY, CREAM, PAPER, RED, YEL = R.NAVY, R.CREAM, R.PAPER, R.RED, R.YEL
F, card, big, chip, wrap, eo, lerp, cl = R.F, R.card, R.big, R.chip, R.wrap, R.eo, R.lerp, R.cl

BOUNDS = [0, 4.6, 9.0, 14.0, 18.6, 23.2, 28.0, 32.4, 40.0]

def at(t):
    for i in range(len(BOUNDS)-1):
        if t < BOUNDS[i+1] or i == len(BOUNDS)-2: return t-BOUNDS[i], i
    return 0, 0

def spot(d, i):
    f = F("mono", 24)
    d.text((M, 96), "%02d / %02d" % (i+1, len(BOUNDS)-1), font=f, fill=NAVY)
    s = "ARSIP NUSANTARA"
    d.text((W-M-d.textlength(s, font=f), 96), s, font=f, fill=NAVY)

def shot0(img, d, tl):
    card(img, d, M-14, 380, W-M+14, 1180, seed=103, col=CREAM, rot=-1.4)
    d.text((M+30, 412), "BATAVIA, 1628", font=F("mono", 30), fill=RED)
    big(d, ["KENAPA", "MATARAM", "GAGAL?"], M+24, 466, size=176, gap=176, col=NAVY)
    chip(d, M+28, 1340, "DUA SERANGAN, DUA KALI GAGAL", size=26)
    f = F("sans", 34)
    for k, ln in enumerate(wrap(d, "Bukan karena temboknya terlalu tinggi.", f, W-2*M-20)):
        d.text((M+6, 1440+k*48), ln, font=f, fill=NAVY)

def shot1(img, d, tl):
    big(d, ["DUA KALI", "MENCOBA."], M, 420, size=168, gap=170, col=NAVY)
    # garis waktu
    y = 1080
    p = eo((tl-0.4)/0.8)
    d.rectangle([M, y-4, M+(W-2*M)*p, y+4], fill=NAVY)
    for k, (lbl, xx) in enumerate([("1628", M+60), ("1629", W-M-120)]):
        q = eo((tl-0.9-k*0.3)/0.5)
        if q <= 0: continue
        d.ellipse([xx-18, y-18, xx+18, y+18], fill=RED if k else NAVY)
        d.text((xx-40, y+40), lbl, font=F("disp", 72), fill=NAVY)
    card(img, d, M-6, 1290, W-M+6, 1540, seed=107, col=YEL, rot=-0.9)
    d.text((M+34, 1322), "Yang kedua lebih besar.", font=F("disp", 78), fill=NAVY)
    d.text((M+34, 1406), "Hasilnya sama.", font=F("sans", 34), fill=NAVY)

def shot2(img, d, tl):
    big(d, ["JALAN KAKI", "500 KM."], M, 420, size=164, gap=168, col=NAVY)
    f = F("sans", 36)
    for k, ln in enumerate(wrap(d, "Dari pedalaman Jawa tengah ke pesisir utara. Tanpa jalan beraspal, tanpa truk.", f, W-2*M-20)):
        d.text((M, 780+k*52), ln, font=f, fill=NAVY)
    p = eo((tl-0.7)/1.2)
    y = 1290
    if p > 0:
        d.rectangle([M, y, M+(W-2*M)*p, y+10], fill=NAVY)
    for k, lbl in enumerate(["MATARAM", "BATAVIA"]):
        q = eo((tl-1.6-k*0.4)/0.5)
        if q <= 0: continue
        xx = M if k == 0 else W-M-150
        d.text((xx, y+30), lbl, font=F("mono", 28), fill=RED)
    q = eo((tl-2.4)/0.6)
    if q > 0:
        chip(d, M, 1450, "DUA MINGGU LEBIH, SEKALI JALAN", size=24)

def shot3(img, d, tl):
    big(d, ["BERAS", "JADI", "SENJATA."], M, 400, size=170, gap=172, col=NAVY)
    f = F("sans", 36)
    for k, ln in enumerate(wrap(d, "Pasukan makan dari lumbung yang didirikan di sepanjang jalan.", f, W-2*M-20)):
        d.text((M, 930+k*52), ln, font=f, fill=NAVY)
    # ikon lumbung
    q = eo((tl-0.8)/0.7)
    if q > 0:
        cx, cy = W//2, 1400
        d.polygon([(cx-150, cy), (cx, cy-140), (cx+150, cy)], fill=CREAM, outline=NAVY)
        d.rectangle([cx-120, cy, cx+120, cy+170], fill=CREAM, outline=NAVY, width=6)
        for k in range(3):
            d.line([(cx-120, cy+40+k*40), (cx+120, cy+40+k*40)], fill=NAVY, width=3)

def shot4(img, d, tl):
    big(d, ["LUMBUNG", "DIB.AKAR."], M, 400, size=166, gap=168, col=NAVY)
    f = F("sans", 36)
    for k, ln in enumerate(wrap(d, "Pihak VOC membakar gudang makanan di sekitar kota.", f, W-2*M-20)):
        d.text((M, 900+k*52), ln, font=f, fill=NAVY)
    q = eo((tl-0.9)/0.5)
    if q > 0:
        cx, cy = W//2, 1360
        d.polygon([(cx-150, cy), (cx, cy-140), (cx+150, cy)], fill=CREAM, outline=NAVY)
        d.rectangle([cx-120, cy, cx+120, cy+170], fill=CREAM, outline=NAVY, width=6)
        d.line([(cx-140, cy-160), (cx+140, cy+190)], fill=RED, width=16)
        d.line([(cx-140, cy+190), (cx+140, cy-160)], fill=RED, width=16)
    q2 = eo((tl-1.6)/0.6)
    if q2 > 0:
        chip(d, M, 1620, "TANPA MAKAN, TANPA SERANGAN", size=24, bg=RED)

def shot5(img, d, tl):
    big(d, ["PENYAKIT", "IKUT", "BERTEMPUR."], M, 400, size=164, gap=168, col=NAVY)
    f = F("sans", 36)
    for k, ln in enumerate(wrap(d, "Rawa, nyamuk, dan air kotor mengurus sisanya.", f, W-2*M-20)):
        d.text((M, 950+k*52), ln, font=f, fill=NAVY)
    q = eo((tl-0.9)/0.9)
    if q > 0:
        # tiga lingkaran menyebar
        for k in range(3):
            rr = 40+60*k
            x = M+120+k*220
            y = 1400
            d.ellipse([x-rr, y-rr, x+rr, y+rr], outline=NAVY, width=4)
            for m in range(6):
                a = m/6.0*2*math.pi+k
                d.ellipse([x+rr*math.cos(a)*0.7-6, y+rr*math.sin(a)*0.7-6, x+rr*math.cos(a)*0.7+6, y+rr*math.sin(a)*0.7+6], fill=RED)

def shot6(img, d, tl):
    big(d, ["LAUT", "BUKAN", "MILIKNYA."], M, 400, size=166, gap=170, col=NAVY)
    f = F("sans", 36)
    for k, ln in enumerate(wrap(d, "VOC datang lewat laut dan bisa memasok ulang. Mataram tidak.", f, W-2*M-20)):
        d.text((M, 950+k*52), ln, font=f, fill=NAVY)
    q = eo((tl-0.9)/0.9)
    if q > 0:
        y = 1330
        d.rectangle([M, y+90, W-M, y+104], fill=NAVY)
        # kapal sederhana
        cx = M+240
        d.polygon([(cx-110, y+90), (cx+110, y+90), (cx+70, y+20), (cx-70, y+20)], fill=CREAM, outline=NAVY, width=5)
        d.line([(cx, y+20), (cx, y-90)], fill=NAVY, width=5)
        d.polygon([(cx+6, y-84), (cx+6, y-10), (cx+96, y-10)], fill=YEL, outline=NAVY, width=4)
        d.text((cx+150, y+130), "PASOKAN JALAN TERUS", font=F("mono", 24), fill=RED)

def shot7(img, d, tl):
    card(img, d, M-14, 470, W-M+14, 1330, seed=141, col=NAVY, rot=-1.2)
    big(d, ["KALAH", "DI PERUT,"], M+28, 506, size=180, gap=184, col=CREAM)
    big(d, ["BUKAN", "DI TEMBOK."], M+28, 880, size=180, gap=184, col=YEL)
    p = eo((tl-0.9)/0.8)
    if p > 0:
        f = F("sans", 32)
        d.text((M, 1400), "Catatan: angka pasukan dan korban beda-beda", font=f, fill=NAVY)
        d.text((M, 1440), "antar sumber. Karena itu hanya dipakai rentang.", font=f, fill=NAVY)
        d.rectangle([M, 1372, M+160*p, 1382], fill=RED)
    p2 = eo((tl-1.9)/0.7)
    if p2 > 0:
        chip(d, M, 1520, "SUMBER: CATATAN VOC & SEJARAH JAWA", size=22, fg=CREAM, bg=RED)

SHOTS = [shot0, shot1, shot2, shot3, shot4, shot5, shot6, shot7]

def frame(i):
    t = i/FPS
    tl, si = at(t)
    img = R.BG.copy()
    R.halftone_overlay(img, 16)
    d = ImageDraw.Draw(img)
    SHOTS[si](img, d, R.step(tl))
    spot(d, si)
    e = 26
    img.paste(Image.new("RGB", (W, e), (242, 120, 110)), (0, 0), Image.new("L", (W, e), 22))
    img.paste(Image.new("RGB", (W, e), (120, 200, 240)), (0, H-e), Image.new("L", (W, e), 22))
    vg = Image.new("L", (W, H), 0)
    ImageDraw.Draw(vg).ellipse([-W*0.3, -H*0.2, W*1.3, H*1.2], fill=255)
    vg = vg.filter(ImageFilter.GaussianBlur(160))
    img.paste(Image.new("RGB", (W, H), (60, 45, 30)), (0, 0), vg.point(lambda v: int((255-v)*0.16)))
    return img

def main():
    fb = R.FFMPEG
    os.makedirs(os.path.join(R.HERE, "out"), exist_ok=True)
    out = os.path.join(R.HERE, "out", "prototipe_v4.mp4")
    bed = os.path.join(R.HERE, "out", "bed4.wav")
    if not os.path.exists(bed):
        b2 = os.path.join(R.HERE, "out", "bed2.wav")
        if not os.path.exists(b2):
            subprocess.run([fb, "-y", "-v", "error", "-i", os.path.join(R.HERE, "out", "bed.m4a"),
                            "-stream_loop", "0", "-c:a", "pcm_s16le", b2], check=True)
        subprocess.run([fb, "-y", "-v", "error", "-stream_loop", "1", "-i", b2,
                        "-t", str(DUR), "-c:a", "pcm_s16le", bed], check=True)
    cmd = [fb, "-y", "-v", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (W, H), "-r", str(FPS), "-i", "-",
           "-i", bed, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
           "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "160k",
           "-shortest", "-movflags", "+faststart", out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(N):
        p.stdin.write(frame(i).tobytes())
        if i % 150 == 0: print("f", i, flush=True)
    p.stdin.close(); p.wait()
    print("ok", out, os.path.getsize(out))

if __name__ == "__main__":
    main()
