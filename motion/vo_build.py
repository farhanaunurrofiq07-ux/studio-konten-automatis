#!/usr/bin/env python3
"""Bikin voice over (edge-tts gratis), taruh di atas musik, lalu ganti audio video."""
import asyncio, os, wave, subprocess, sys
try:
    import edge_tts
except Exception:
    edge_tts = None
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
VO = os.path.join(HERE, "vo")
FF = None
try:
    import imageio_ffmpeg
    FF = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    FF = "ffmpeg"
SR = 48000

V3 = dict(
    src="out/prototipe_v3.mp4", out="out/prototipe_v3_vo.mp4", bed="out/bed3.wav",
    bounds=[0, 4.0, 8.4, 13.4, 18.0, 22.6, 27.2, 31.4, 38.0],
    lines=[
        "Kenapa tangga kastil selalu berputar ke kanan?",
        "Antara tahun seribu empat puluh sampai seribu lima ratus.",
        "Lorong menaranya sempit. Kira-kira selebar satu bahu.",
        "Satu orang naik, satu orang turun. Tidak muat berpapasan.",
        "Pembela di atas. Pedang di kanan, punggung ke dinding.",
        "Penyerang menempelkan tangan kiri ke batu. Pedangnya menyangkut.",
        "Pola ini muncul di banyak menara, dari Skotlandia sampai Spanyol.",
        "Jadi bukan takhayul. Satu arah putaran, banyak nyawa.",
    ])
V4 = dict(
    src="out/prototipe_v4.mp4", out="out/prototipe_v4_vo.mp4", bed="out/bed4.wav",
    bounds=[0, 4.6, 9.0, 14.0, 18.6, 23.2, 28.0, 32.4, 40.0],
    lines=[
        "Kenapa Mataram gagal merebut Batavia?",
        "Dua kali mencoba. Hasilnya sama.",
        "Jalan kaki lima ratus kilometer, dari pedalaman Jawa tengah ke pesisir utara.",
        "Beras jadi senjata. Pasukan makan dari lumbung di sepanjang jalan.",
        "Lumbungnya dibakar. Tanpa makan, tidak ada serangan.",
        "Penyakit ikut bertempur: rawa, nyamuk, air kotor.",
        "Laut bukan miliknya. VOC bisa memasok ulang.",
        "Kalah di perut, bukan di tembok.",
    ])

async def synth(text, path, voice="id-ID-ArdiNeural", rate="+8%"):
    c = edge_tts.Communicate(text, voice, rate=rate)
    await c.save(path)

def to_wav(src, dst):
    subprocess.run([FF, "-y", "-v", "error", "-i", src, "-ar", str(SR), "-ac", "1",
                    "-c:a", "pcm_s16le", dst], check=True)

def read_wav(p):
    with wave.open(p, "rb") as w:
        n = w.getnframes()
        d = np.frombuffer(w.readframes(n), dtype=np.int16).astype(np.float32)/32768.0
    return d

def dur_of(p):
    return len(read_wav(p))/SR

def mux(cfg, tag, p=None):
    src = os.path.join(HERE, cfg["src"])
    out = os.path.join(HERE, cfg["out"])
    p = p or os.path.join(HERE, "out", "mix_%s.wav" % tag)
    subprocess.run([FF, "-y", "-v", "error", "-i", src, "-i", p,
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy",
                    "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                    "-ar", "48000", "-ac", "2",
                    "-c:a", "aac", "-b:a", "160k", "-shortest", out], check=True)
    print("SELESAI", out, os.path.getsize(out))


def build(cfg, tag):
    os.makedirs(VO, exist_ok=True)
    total = cfg["bounds"][-1]
    N = int(total*SR)
    voice_track = np.zeros(N, dtype=np.float32)
    b = cfg["bounds"]
    for i, line in enumerate(cfg["lines"]):
        mp3 = os.path.join(VO, "%s_%02d.mp3" % (tag, i))
        wav = os.path.join(VO, "%s_%02d.wav" % (tag, i))
        asyncio.run(synth(line, mp3))
        to_wav(mp3, wav)
        slot = b[i+1]-b[i]
        start = b[i]+0.22
        d = dur_of(wav)
        limit = slot-0.45
        if d > limit:  # percepat kalau kepanjangan (maks 1.25x biar tidak seperti robot)
            tempo = min(1.25, d/limit)
            fast = os.path.join(VO, "%s_%02d_f.wav" % (tag, i))
            subprocess.run([FF, "-y", "-v", "error", "-i", wav, "-filter:a", "atempo=%.4f" % tempo,
                            "-c:a", "pcm_s16le", fast], check=True)
            wav, d = fast, dur_of(fast)
        sig = read_wav(wav)
        k = int(start*SR)
        n = min(len(sig), N-k)
        if n > 0: voice_track[k:k+n] += sig[:n]
        print("%s %02d %.2fs slot %.2fs -> %.2fs" % (tag, i, d, slot, start+d), flush=True)

    # musik dikecilkan
    bed = read_wav(cfg["bed"])
    if len(bed) < N:
        bed = np.concatenate([bed, np.zeros(N-len(bed), np.float32)])
    bed = bed[:N]*0.22
    mix = np.clip(voice_track*1.0, -1, 1)+bed
    peak = np.max(np.abs(mix))
    mix = mix/peak*0.88
    p = os.path.join(HERE, "out", "mix_%s.wav" % tag)
    with wave.open(p, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.stack([mix, mix], 1)*32767).astype(np.int16).tobytes())

    mux(cfg, tag, p)

if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "both"
    if which == "remix":
        mux(V3, "v3")
        mux(V4, "v4")
    if which in ("3", "both"): build(V3, "v3")
    if which in ("4", "both"): build(V4, "v4")
