#!/usr/bin/env python3
"""v3 - gaya dokumenter cetak: kertas sobek, halftone, huruf kondensasi, gerak bertahap."""
import math, subprocess, os
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

W, H, FPS = 1080, 1920, 30
DUR = 38.0
N = int(DUR*FPS)
HERE = os.path.dirname(os.path.abspath(__file__))
FONTS = os.path.join(HERE, "fonts")
try:
    import imageio_ffmpeg
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    FFMPEG = "ffmpeg"

RED = (184, 49, 42)
CREAM = (241, 230, 208)
PAPER = (251, 247, 238)
NAVY = (20, 33, 61)
YEL = (242, 194, 48)
M = 84

def cl(x, a=0.0, b=1.0): return max(a, min(b, x))
def eo(t): t = cl(t); return 1-(1-t)**3
def step(t):  # gerak bertahap: 15 pose per detik
    return math.floor(t*15)/15.0
def lerp(a, b, t): return a+(b-a)*t
def mix(c1, c2, t):
    t = cl(t); return tuple(int(lerp(a, b, t)) for a, b in zip(c1, c2))

_fc = {}
def F(kind, size):
    k = (kind, size)
    if k not in _fc:
        p = {"disp": "BebasNeue-Regular.ttf",
             "sans": "Inter5Bopsz,wght5D.ttf",
             "mono": "JetBrainsMono5Bwght5D.ttf"}[kind]
        f = ImageFont.truetype(os.path.join(FONTS, p), size)
        if kind == "sans":
            try: f.set_variation_by_axes([14, 600])
            except Exception: pass
        _fc[k] = f
    return _fc[k]

def wrap(d, s, f, maxw):
    out, cur = [], ""
    for w in s.split():
        c = (cur+" "+w).strip()
        if d.textlength(c, font=f) <= maxw: cur = c
        else:
            if cur: out.append(cur)
            cur = w
    if cur: out.append(cur)
    return out

# ---------- tekstur ----------
def halftone():
    im = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(im)
    step_ = 14
    for y in range(0, H, step_):
        for x in range(0, W, step_):
            ox = (y//step_) % 2*step_//2
            d.ellipse([x+ox-1, y-1, x+ox+1, y+1], fill=26)
    return im.filter(ImageFilter.GaussianBlur(0.4))

def make_bg():
    rng = np.random.default_rng(2)
    base = np.zeros((H, W, 3), np.float32)
    base[:, :] = PAPER
    coarse = rng.normal(0, 1, (H//10, W//10)).astype(np.float32)
    coarse = np.array(Image.fromarray(((coarse*0.5+0.5)*255).astype(np.uint8)).resize((W, H), Image.BICUBIC), np.float32)
    base += ((coarse-127)/127.0)[:, :, None]*5.0
    fine = rng.normal(0, 1, (H, W)).astype(np.float32)
    base += fine[:, :, None]*2.2
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dv = np.sqrt(((xx-W*0.5)/(W*0.72))**2+((yy-H*0.5)/(H*0.72))**2)
    base *= np.clip(1-(dv-0.66)*0.45, 0, 1)[:, :, None]
    return Image.fromarray(np.clip(base, 0, 255).astype(np.uint8), "RGB")

BG = make_bg()
HT = halftone().resize((W, H))

def halftone_overlay(img, alpha=14):
    ov = Image.new("RGB", (W, H), NAVY)
    img.paste(ov, (0, 0), HT.point(lambda v: int(v*alpha/255)))

# ---------- kertas sobek ----------
def torn_rect(x0, y0, x1, y1, seed=1, col=CREAM, teeth=17):
    rng = np.random.default_rng(seed)
    pts = []
    n = teeth
    for i in range(n+1):
        xx = lerp(x0, x1, i/n)
        pts.append((xx+rng.normal(0, 2.5), y0+rng.normal(0, 13)))
    side = 4
    for i in range(side+1):
        yy = lerp(y0, y1, i/side)
        pts.append((x1+rng.normal(0, 13), yy+rng.normal(0, 2.5)))
    for i in range(n+1):
        xx = lerp(x1, x0, i/n)
        pts.append((xx+rng.normal(0, 2.5), y1+rng.normal(0, 13)))
    for i in range(side+1):
        yy = lerp(y1, y0, i/side)
        pts.append((x0+rng.normal(0, 13), yy+rng.normal(0, 2.5)))
    return pts

def shadow_poly(img, pts, blur=18, off=(0, 12), alpha=58):
    lay = Image.new("L", (W, H), 0)
    ImageDraw.Draw(lay).polygon(pts, fill=255)
    lay = lay.filter(ImageFilter.GaussianBlur(blur))
    if off != (0, 0):
        sh = Image.new("L", (W, H), 0)
        sh.paste(lay, off)
        lay = sh
    img.paste(Image.new("RGB", (W, H), (70, 55, 40)), (0, 0), lay.point(lambda v: int(v*alpha/255)))

def card(img, d, x0, y0, x1, y1, seed=1, col=CREAM, rot=0):
    pts = torn_rect(x0, y0, x1, y1, seed, col)
    if rot:
        cx, cy = (x0+x1)/2, (y0+y1)/2
        a = math.radians(rot)
        pts = [(cx+(px-cx)*math.cos(a)-(py-cy)*math.sin(a), cy+(px-cx)*math.sin(a)+(py-cy)*math.cos(a)) for px, py in pts]
    shadow_poly(img, pts)
    d.polygon(pts, fill=col, outline=None)

def chip(d, x, y, text, size=30, fg=CREAM, bg=NAVY, pad=20):
    f = F("mono", size)
    w = d.textlength(text, font=f)+pad*2
    h = size+pad
    d.rectangle([x, y, x+w, y+h], fill=bg)
    d.text((x+pad, y+pad*0.42), text, font=f, fill=fg)
    return w

def big(d, lines, x, y, size=150, gap=None, col=NAVY, lh=1.0):
    f = F("disp", size)
    yy = y
    for ln in lines:
        d.text((x, yy), ln, font=f, fill=col)
        yy += (gap or int(size*lh))
    return yy

# ---------- shot ----------
BOUNDS = [0, 4.0, 8.4, 13.4, 18.0, 22.6, 27.2, 31.4, 38.0]
def at(t):
    for i in range(len(BOUNDS)-1):
        if t < BOUNDS[i+1] or i == len(BOUNDS)-2: return t-BOUNDS[i], i
    return 0, 0

def spot(d, i, t):
    f = F("mono", 24)
    d.text((M, 96), "%02d / %02d" % (i+1, len(BOUNDS)-1), font=f, fill=NAVY)
    d.text((W-M-d.textlength("ARSIP KASTIL", font=f), 96), "ARSIP KASTIL", font=f, fill=NAVY)

def shot0(img, d, tl, t):
    p = eo(tl/0.5)
    if p <= 0: return
    card(img, d, M-14, 396, W-M+14, 1160, seed=3, col=CREAM, rot=-1.4)
    d.text((M+30, 428), "KENAPA", font=F("mono", 30), fill=RED)
    big(d, ["TANGGA", "KASTIL", "BERPUTAR"], M+24, 480, size=168, gap=168, col=NAVY)
    big(d, ["KE KANAN?"], M+24, 984, size=168, col=RED)
    chip(d, M+26, 1320, "SATU PERTANYAAN, DELAPAN ABAD", size=26)
    f = F("sans", 34)
    for k, ln in enumerate(wrap(d, "Jawabannya bukan takhayul, tapi batu, bahu, dan pedang.", f, W-2*M-20)):
        d.text((M+6, 1440+k*48), ln, font=f, fill=NAVY)

def shot1(img, d, tl, t):
    card(img, d, M-10, 400, W-M+10, 1080, seed=7, col=NAVY, rot=1.1)
    d.text((M+26, 440), "TAHUN", font=F("mono", 30), fill=YEL)
    big(d, ["1040", "-", "1500"], M+22, 500, size=200, gap=170, col=CREAM)
    f = F("sans", 34)
    for k, ln in enumerate(wrap(d, "Menara batu di Eropa barat dibangun dengan satu pola yang sama.", f, W-2*M-40)):
        d.text((M+26, 960+k*48), ln, font=f, fill=CREAM)
    card(img, d, M+10, 1240, W-M-10, 1560, seed=11, col=YEL, rot=-0.8)
    d.text((M+40, 1276), "Kenapa bisa sama?", font=F("disp", 92), fill=NAVY)
    d.text((M+40, 1372), "Karena masalahnya sama.", font=F("sans", 34), fill=NAVY)

def shot2(img, d, tl, t):
    big(d, ["LORONGNYA", "SELEBAR", "BAHU."], M, 420, size=165, gap=148, col=NAVY)
    d.rectangle([M, 900, M+180, 912], fill=RED)
    f = F("sans", 38)
    for k, ln in enumerate(wrap(d, "Satu orang naik. Satu orang turun. Berpapasan saja tidak muat.", f, W-2*M-20)):
        d.text((M, 960+k*54), ln, font=f, fill=NAVY)
    # diagram dua garis
    p = eo((tl-0.6)/0.8)
    if p > 0:
        y1, y2 = 1300, 1470
        x_end = M+(W-2*M)*p
        d.rectangle([M, y1, x_end, y1+8], fill=NAVY)
        d.rectangle([M, y2, x_end, y2+8], fill=NAVY)
        chip(d, M, y1-70, "60 CM", size=24)

def spiral(d, cx, cy, prog, col=NAVY, w=10, turns=2.6, r0=30, r1=230, rot=-0.65):
    pts = []
    n = 320
    for i in range(n+1):
        a = i/n
        if a > prog: break
        th = a*turns*2*math.pi+rot
        rr = lerp(r0, r1, a)
        pts.append((cx+rr*math.cos(th), cy+rr*math.sin(th)))
    if len(pts) > 1: d.line(pts, fill=col, width=w, joint="curve")
    return pts

def shot3(img, d, tl, t):
    card(img, d, M-10, 360, W-M+10, 1480, seed=13, col=CREAM, rot=0.6)
    d.text((M+26, 396), "RENCANA LANTAI, DILIHAT DARI ATAS", font=F("mono", 24), fill=RED)
    cx, cy = W//2, 940
    d.ellipse([cx-268, cy-268, cx+268, cy+268], outline=NAVY, width=6)
    p = cl(eo((tl-0.5)/2.0))
    pts = spiral(d, cx, cy, p, turns=2.6, r0=30, r1=230)
    if pts:
        x, y = pts[-1]
        d.ellipse([x-14, y-14, x+14, y+14], fill=RED)
    chip(d, M+26, 1380, "TIGA SETENGAH PUTARAN", size=24)

def shot4(img, d, tl, t):
    big(d, ["YANG", "DI ATAS", "MENANG."], M, 400, size=165, gap=148, col=NAVY)
    card(img, d, M-6, 900, W-M+6, 1240, seed=17, col=CREAM, rot=-1.0)
    d.text((M+30, 936), "Pedang di tangan kanan.", font=F("sans", 34), fill=RED)
    d.text((M+30, 990), "Punggung ke dinding.", font=F("disp", 84), fill=NAVY)
    p = eo((tl-1.2)/0.9)
    if p > 0:
        d.rectangle([M+30, 1120, M+30+520*p, 1132], fill=RED)
    card(img, d, M+10, 1300, W-M-10, 1580, seed=19, col=NAVY, rot=0.7)
    d.text((M+40, 1336), "Ruang ayun: penuh.", font=F("sans", 34), fill=CREAM)
    d.text((M+40, 1390), "Tidak bisa dipotong balik.", font=F("sans", 30), fill=YEL)

def shot5(img, d, tl, t):
    big(d, ["PENYERANG", "NAIK."], M, 400, size=170, gap=152, col=NAVY)
    f = F("sans", 38)
    for k, ln in enumerate(wrap(d, "Tangan kiri menempel batu. Pedang di kanan menyangkut dinding.", f, W-2*M-20)):
        d.text((M, 760+k*54), ln, font=f, fill=NAVY)
    card(img, d, M-6, 960, W-M+6, 1520, seed=23, col=CREAM, rot=-0.7)
    cx, cy = W//2, 1250
    d.ellipse([cx-228, cy-228, cx+228, cy+228], outline=NAVY, width=5)
    spiral(d, cx, cy, 1.0, turns=2.6, r0=26, r1=196)
    d.rectangle([cx+150, cy-90, cx+215, cy+90], fill=NAVY)
    p = eo((tl-1.6)/0.5)
    if p > 0:
        d.line([(cx+80, cy-60), (cx+175, cy+40)], fill=RED, width=14)
        d.line([(cx+80, cy+40), (cx+175, cy-60)], fill=RED, width=14)

def shot6(img, d, tl, t):
    big(d, ["DIDALAM", "BANYAK", "MENARA."], M, 400, size=160, gap=146, col=NAVY)
    # grid kartu
    x0, y0 = M, 960
    cw, ch, gap = 200, 250, 34
    seeds = [31, 32, 33, 34]
    for r in range(2):
        for c in range(4):
            idx = r*4+c
            p = eo((tl-0.6-idx*0.08)/0.5)
            if p <= 0: continue
            cx0 = x0+c*(cw+gap)
            cy0 = y0+r*(ch+gap)
            col = CREAM
            card(img, d, cx0, cy0, cx0+cw, cy0+ch, seed=seeds[(idx) % 4]+idx, col=col, rot=(-1 if idx % 2 else 1)*1.2)
            # sketsa menara kecil
            mx = cx0+cw*0.32
            my = cy0+ch*0.32
            d.rectangle([mx, my, mx+cw*0.36, my+ch*0.46], outline=NAVY, width=4)
            d.line([(mx, my), (mx+cw*0.18, my-ch*0.1), (mx+cw*0.36, my)], fill=NAVY, width=4)

def shot7(img, d, tl, t):
    card(img, d, M-14, 540, W-M+14, 1420, seed=41, col=NAVY, rot=-1.2)
    big(d, ["SATU", "ARAH.", "NYAWA", "BANYAK."], M+28, 578, size=184, gap=186, col=CREAM)
    p = eo((tl-1.0)/0.8)
    if p > 0:
        d.rectangle([M, 1452, M+(W-2*M)*p, 1466], fill=RED)
        f = F("sans", 33)
        d.text((M, 1496), "Catatan: bukti tertulisnya tipis. Banyak sejarawan", font=f, fill=NAVY)
        d.text((M, 1536), "menilai ini alasan praktis, bukan aturan resmi.", font=f, fill=NAVY)
    p2 = eo((tl-2.2)/0.7)
    if p2 > 0:
        chip(d, M, 1620, "STUDIO KONTEN OTOMATIS", size=24, fg=CREAM, bg=RED)

SHOTS = [shot0, shot1, shot2, shot3, shot4, shot5, shot6, shot7]

def frame(i):
    t = i/FPS
    tl, si = at(t)
    img = BG.copy()
    d = ImageDraw.Draw(img)
    halftone_overlay(img, 16)
    d = ImageDraw.Draw(img)
    # gerak bertahap: nilai tl dibulatkan
    SHOTS[si](img, d, step(tl), t)
    spot(d, si, t)
    # fringe warna di tepi frame
    e = 26
    img.paste(Image.new("RGB", (W, e), (242, 120, 110)), (0, 0), Image.new("L", (W, e), 22))
    img.paste(Image.new("RGB", (W, e), (120, 200, 240)), (0, H-e), Image.new("L", (W, e), 22))
    # vignette
    vg = Image.new("L", (W, H), 0)
    ImageDraw.Draw(vg).ellipse([-W*0.3, -H*0.2, W*1.3, H*1.2], fill=255)
    vg = vg.filter(ImageFilter.GaussianBlur(160))
    img.paste(Image.new("RGB", (W, H), (60, 45, 30)), (0, 0), vg.point(lambda v: int((255-v)*0.16)))
    return img

def main():
    os.makedirs(os.path.join(HERE, "out"), exist_ok=True)
    out = os.path.join(HERE, "out", "prototipe_v3.mp4")
    bed = os.path.join(HERE, "out", "bed3.wav")
    if not os.path.exists(bed):
        subprocess.run([FFMPEG, "-y", "-v", "error", "-i", os.path.join(HERE, "out", "bed2.wav"),
                        "-t", str(DUR), "-af", "atrim=0:%s,asetpts=N/SR/TB" % DUR, "-c:a", "pcm_s16le", bed], check=True)
    cmd = [FFMPEG, "-y", "-v", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "%dx%d" % (W, H), "-r", str(FPS), "-i", "-",
           "-i", bed,
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
           "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
           "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", out]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for i in range(N):
        p.stdin.write(frame(i).tobytes())
        if i % 150 == 0: print("f", i, flush=True)
    p.stdin.close(); p.wait()
    print("ok", out, os.path.getsize(out))

if __name__ == "__main__":
    main()
