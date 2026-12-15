#!/usr/bin/env python3
"""VO Gemini TTS (Charon) untuk video v5: buat 8 baris, campur musik, mux ke prototipe_v5.mp4."""
import os, re, json, base64, time, wave, subprocess, urllib.request, urllib.error
import numpy as np
import render3 as R

HERE = R.HERE
SR = 48000
FF = R.FFMPEG
LINES = ["Kenapa Mataram gagal merebut Batavia?", "Dua kali mencoba. Hasilnya sama.",
         "Jalan kaki lima ratus kilometer ke Batavia.", "Beras jadi senjata. Makan dari lumbung.",
         "Lumbungnya dibakar VOC.", "Penyakit ikut menyerang: rawa dan nyamuk.",
         "Laut dikuasai VOC. Pasokan masuk.", "Kalah di perut, bukan di tembok."]
B = [0, 4.6, 9.0, 14.0, 18.6, 23.2, 28.0, 32.4, 40.0]
VOICE = "Charon"
MODEL = "gemini-2.5-flash-preview-tts"
SRC = os.path.join(HERE, "out", "prototipe_v5.mp4")
OUT = os.path.join(HERE, "out", "prototipe_v5_gemini.mp4")
ENV_CANDIDATES = [os.path.join(HERE, ".env"), os.path.join(os.path.dirname(HERE), ".env")]


def api_key():
    k = os.environ.get("GEMINI_API_KEY")
    if k:
        return k.strip()
    for p in ENV_CANDIDATES:
        if p and os.path.exists(p):
            m = re.search(r"GEMINI_API_KEY\s*=\s*([^\s#]+)", open(p).read())
            if m:
                return m.group(1).strip().strip('"').strip("'")
    raise SystemExit("GEMINI_API_KEY tidak ditemukan")


def synth(text, key, style=None):
    url = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent?key=%s" % (MODEL, key)
    body = {"contents": [{"parts": [{"text": (style + " " if style else "") + text}]}],
            "generationConfig": {"responseModalities": ["AUDIO"],
                                 "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": VOICE}}}}}
    data = json.dumps(body).encode()
    for attempt in range(5):
        try:
            req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
            r = json.load(urllib.request.urlopen(req, timeout=120))
            part = r["candidates"][0]["content"]["parts"][0]["inlineData"]
            return base64.b64decode(part["data"])
        except urllib.error.HTTPError as e:
            if e.code == 429:
                print("429, tunggu 30 dtk", flush=True)
                time.sleep(30)
                continue
            print("HTTP", e.code, e.read()[:300], flush=True)
            raise
    return None


def pcm_to_wav(pcm, path, rate=24000):
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)


def read_wav(path):
    with wave.open(path) as w:
        sr = w.getframerate()
        d = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32)/32768
    return d, sr


def dur_of(path):
    d, sr = read_wav(path)
    return len(d)/sr


def main():
    key = api_key()
    vo = os.path.join(HERE, "vo", "gem")
    os.makedirs(vo, exist_ok=True)
    N = int(40*SR)
    voice = np.zeros(N, np.float32)
    for i, t in enumerate(LINES):
        raw = os.path.join(vo, "g%02d_raw.wav" % i)
        wav = os.path.join(vo, "g%02d.wav" % i)
        slot = B[i+1]-B[i]
        limit = slot-0.45
        pcm = synth(t, key)
        if pcm is None:
            raise SystemExit("gagal baris %d" % i)
        pcm_to_wav(pcm, raw)
        subprocess.run([FF, "-y", "-v", "error", "-i", raw, "-ar", str(SR), "-ac", "1", "-c:a", "pcm_s16le", wav], check=True)
        d = dur_of(wav)
        if d > limit:
            print(i, "kepanjangan %.2f > %.2f, minta ulang lebih cepat" % (d, limit), flush=True)
            time.sleep(12)
            pcm = synth(t, key, style="Bacakan dengan tempo cepat, jelas, dan bersemangat:")
            if pcm is not None:
                pcm_to_wav(pcm, raw)
                subprocess.run([FF, "-y", "-v", "error", "-i", raw, "-ar", str(SR), "-ac", "1", "-c:a", "pcm_s16le", wav], check=True)
                d = dur_of(wav)
        if d > limit:
            tempo = min(1.12, d/limit)
            fast = os.path.join(vo, "g%02d_f.wav" % i)
            subprocess.run([FF, "-y", "-v", "error", "-i", wav, "-filter:a", "atempo=%.4f" % tempo,
                            "-c:a", "pcm_s16le", fast], check=True)
            wav = fast
            d = dur_of(wav)
            print(i, "SPEED", round(tempo, 3), flush=True)
        sig, sr = read_wav(wav)
        start = B[i]+0.22
        k = int(start*SR)
        n = min(len(sig), N-k)
        voice[k:k+n] += sig[:n]
        print("%d %.2fs slot %.2f" % (i, d, slot), flush=True)
        time.sleep(15)
    bedp = os.path.join(HERE, "out", "bed4.wav")
    if not os.path.exists(bedp):
        bedp = os.path.join(HERE, "out", "bed2.wav")
    bed, sr = read_wav(bedp)
    bed = bed[:N]
    if len(bed) < N:
        bed = np.concatenate([bed, np.zeros(N-len(bed), np.float32)])
    mix = voice+bed*0.22
    mix = mix/np.max(np.abs(mix))*0.88
    mp = os.path.join(HERE, "out", "mix_v5_gemini.wav")
    with wave.open(mp, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((mix*32767).astype(np.int16).tobytes())
    subprocess.run([FF, "-y", "-v", "error", "-i", SRC, "-i", mp, "-map", "0:v", "-map", "1:a",
                    "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "2",
                    "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", OUT], check=True)
    print("SELESAI", OUT, os.path.getsize(OUT))


if __name__ == "__main__":
    main()
