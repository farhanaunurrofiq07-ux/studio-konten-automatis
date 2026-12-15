#!/usr/bin/env python3
"""Bikin VO v5 (edge-tts), campur musik, lalu satukan dengan out/prototipe_v5.mp4."""
import asyncio, os, wave, subprocess
import numpy as np
import edge_tts
import render3 as R

HERE = R.HERE
SR = 48000
FF = R.FFMPEG
LINES = ["Kenapa Mataram gagal merebut Batavia?", "Dua kali mencoba. Hasilnya sama.",
         "Jalan kaki lima ratus kilometer ke Batavia.", "Beras jadi senjata. Makan dari lumbung.",
         "Lumbungnya dibakar VOC.", "Penyakit ikut menyerang: rawa dan nyamuk.",
         "Laut dikuasai VOC. Pasokan masuk.", "Kalah di perut, bukan di tembok."]
B = [0, 4.6, 9.0, 14.0, 18.6, 23.2, 28.0, 32.4, 40.0]
SRC = os.path.join(HERE, "out", "prototipe_v5.mp4")
OUT = os.path.join(HERE, "out", "prototipe_v5_vo.mp4")


def main():
    vo = os.path.join(HERE, "vo")
    os.makedirs(vo, exist_ok=True)
    N = int(40*SR)
    voice = np.zeros(N, np.float32)
    for i, t in enumerate(LINES):
        mp3 = os.path.join(vo, "f5_%02d.mp3" % i)
        wav = os.path.join(vo, "f5_%02d.wav" % i)
        for _ in range(3):
            try:
                asyncio.run(edge_tts.Communicate(t, "id-ID-ArdiNeural", rate="+8%").save(mp3))
                break
            except Exception as e:
                print("err", e)
        subprocess.run([FF, "-y", "-v", "error", "-i", mp3, "-ar", str(SR), "-ac", "1", "-c:a", "pcm_s16le", wav], check=True)
        with wave.open(wav) as w:
            sig = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)/32768
        d = len(sig)/SR
        slot = B[i+1]-B[i]
        start = B[i]+0.22
        if d > slot-0.45:
            tempo = min(1.25, d/(slot-0.45))
            fast = os.path.join(vo, "f5_%02d_f.wav" % i)
            subprocess.run([FF, "-y", "-v", "error", "-i", wav, "-filter:a", "atempo=%.4f" % tempo,
                            "-c:a", "pcm_s16le", fast], check=True)
            wav = fast
            with wave.open(wav) as w:
                sig = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)/32768
            print(i, "SPEED", round(tempo, 3))
        k = int(start*SR)
        n = min(len(sig), N-k)
        voice[k:k+n] += sig[:n]
        print(i, "%.2fs" % (len(sig)/SR), "slot %.2f" % slot, flush=True)
    bedp = os.path.join(HERE, "out", "bed4.wav")
    if not os.path.exists(bedp):
        bedp = os.path.join(HERE, "out", "bed2.wav")
    with wave.open(bedp) as w:
        bed = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)/32768
    bed = bed[:N]
    if len(bed) < N:
        bed = np.concatenate([bed, np.zeros(N-len(bed), np.float32)])
    mix = voice+bed*0.22
    mix = mix/np.max(np.abs(mix))*0.88
    mp = os.path.join(HERE, "out", "mix_v5.wav")
    with wave.open(mp, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((mix*32767).astype(np.int16).tobytes())
    subprocess.run([FF, "-y", "-v", "error", "-i", SRC, "-i", mp, "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "2",
                    "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", OUT], check=True)
    print("SELESAI", OUT, os.path.getsize(OUT))


if __name__ == "__main__":
    main()
