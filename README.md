# Studio Konten Otomatis

Studio konten video otomatis milik **Farhan Rofiq**. Semua layanan gratis.
Video 9:16 (Shorts) dan 16:9 (YouTube) dibuat dari klip video yang bergerak,
bukan slideshow gambar diam. Persetujuan lewat bot Telegram.

Pemisahan tugas:

| Tempat | Tugas |
|---|---|
| Kaggle GPU T4 (gratis, ±30 jam/minggu) | Render klip Wan 2.2 TI2V-5B (notebook terpisah, 14 sel) |
| Laptop (Ryzen 3 4300U, tanpa CUDA) | Susun klip, narasi TTS, musik, subtitle, export 2 format |
| Telegram @Kuahcilok_bot | Preview video, tombol Setuju / Tunda / Tolak, laporan kuota |

Laptop tidak pernah merender video AI. Laptop hanya mengatur dan merakit.

---

## 1. Isi proyek

```
D:\StudioKonten\
  studio\              paket Python
    config.py          baca .env, path, batas kuota
    assets.py          daftar klip video, tolak gambar diam, klip mock
    tts.py             narasi: edge-tts -> Windows SAPI -> senyap
    textgen.py         skrip/judul/deskripsi: Gemini -> Groq -> OpenRouter -> Cloudflare -> lokal
    subtitles.py       subtitle ASS (dibakar ffmpeg)
    renderer.py        rakit klip + narasi + musik + subtitle -> 9:16 dan 16:9
    notifier.py        bot Telegram: polling, tombol, laporan status & kuota
    scheduler.py       pasang/hapus jadwal Windows
    pipeline.py        alur: topik -> skrip -> shot list -> narasi -> render -> preview
    storage.py         data job, shot list, kuota harian, antrean topik
    cli.py             perintah `python -m studio ...`
  clips\inbox\         taruh klip mp4 5 detik dari Kaggle di sini
  assets\music\        musik latar (mp3/m4a/wav). Kosong -> dibuat bed lokal
  content_plan.csv     antrean topik harian
  jobs\<id>\           job.json, shots.csv, audio\, work\
  output\<id>\         video hasil: <id>_9x16.mp4 dan <id>_16x9.mp4
  logs\                studio.log dan log run.ps1
  run.ps1              pintu masuk untuk Task Scheduler
```

## 2. Instalasi (sekali saja)

1. Pasang **Python 3.11+** (di mesin ini sudah ada; `py -3 --version`).
2. Buka PowerShell di `D:\StudioKonten`, lalu:

```powershell
py -3 -m pip install -r requirements.txt
copy .env.example .env
notepad .env      # isi token Telegram dan key provider yang kamu punya
```

3. ffmpeg: tidak perlu dipasang manual. Paket `imageio-ffmpeg` menyediakan
   binari ffmpeg. Bila kamu sudah punya ffmpeg di PATH, itu yang dipakai.
   Urutan pencarian: `STUDIO_FFMPEG` -> `tools\ffmpeg\bin\ffmpeg.exe` -> PATH -> imageio-ffmpeg.

4. Cek kesiapan:

```powershell
.\run.ps1 -Mode doctor
```

## 3. Uji alur penuh tanpa GPU (mode mock)

```powershell
py -3 -m studio demo
```

Perintah ini:
1. membuat 6 klip uji bergerak 704x1280 (ffmpeg: warna + gerak + teks waktu),
2. membuat skrip,
3. membuat narasi TTS per baris,
4. merender `output\<id>\<id>_9x16.mp4` dan `_16x9.mp4` dengan subtitle terbakar,
5. mengirim preview ke Telegram bila token sudah diisi.

Atau per-perintah:

```powershell
py -3 -m studio mock-clips --count 6
py -3 -m studio new --topic "Cara memilih laptop bekas"
py -3 -m studio render --job <id> --format 9:16
py -3 -m studio render --job <id> --format 16:9
py -3 -m studio notify --job <id>
```

## 4. Memakai klip asli dari Kaggle

1. Jalankan notebook Wan 2.2 di Kaggle dengan shot list CSV. Hasilnya zip klip
   5 detik, 121 frame, 704x1280.
2. Ekstrak ke `D:\StudioKonten\clips\inbox\`. Nama bebas, isi berurutan.
3. Pasang ke job (urutan file mengikuti nama file):

```powershell
py -3 -m studio attach-job --job <id> --folder "D:\StudioKonten\clips\inbox"
py -3 -m studio render --job <id> --format both
```

Klip dihitung sebagai footage bergerak. File gambar (`.jpg`, `.png`, dll.)
**ditolak** oleh `assets.py`. Ini aturan keras: tidak ada slideshow gambar diam.

## 5. Bot Telegram

Isi `.env`:

```
TELEGRAM_BOT_TOKEN=...     # dari @BotFather
TELEGRAM_CHAT_ID=...       # chat "Cilok"
```

Jalankan bot:

```powershell
py -3 -m studio bot
```

Fitur bot:
- `/status` laporan job + sisa kuota harian.
- `/kuota` sisa kuota tiap provider.
- `/daftar` daftar job terakhir.
- `/preview <id>` kirim video 9:16 dan 16:9 dengan tombol **Setuju / Tunda / Tolak**.
- `/setuju <id>`, `/tunda <id>`, `/tolak <id>` alternatif tombol.
- Laporan otomatis bila satu langkah gagal (render, preview, siklus harian).

Tombol menulis keputusan ke `jobs\<id>\job.json`:

| Tombol | Status job | Arti |
|---|---|---|
| Setuju | `approved` | siap diunggah manual |
| Tunda | `postponed` | dikirim ulang pada jadwal berikutnya |
| Tolak | `rejected` | job berhenti |

## 6. Jadwal harian (Windows)

```powershell
py -3 -m studio service install     # pasang jadwal
py -3 -m studio service status      # cek
py -3 -m studio service remove      # hapus
```

Tanpa admin, memakai **Task Scheduler**:
- `StudioKonten-Daily` setiap hari jam `SCHEDULE_TIME` (default 09:00).
- `StudioKonten-Bot` saat logon, supaya bot hidup lagi setelah laptop dinyalakan.

Bila **NSSM** terpasang dan `NSSM_EXE` diisi di `.env`, keduanya dipasang sebagai
service sejati (jalan tanpa login).

Aksi harian = `.\run.ps1 -Mode schedule`:
ambil topik dari `content_plan.csv` -> skrip -> shot list -> narasi -> render 9:16 dan 16:9
-> kirim preview. Semua kegagalan dilaporkan ke Telegram dan `logs\studio.log`.

## 7. Failover gratis

**Teks** (urutan dari `TEXT_PROVIDERS`):

| Provider | Urutan model (`<PROVIDER>_MODELS`) |
|---|---|
| Gemini API | `gemini-4-carbon` -> `gemini-4-neon` -> `gemini-4-hydrogen` -> `gemini-3.8-flash` -> `gemini-3.5-flash-lite` |
| Groq | `openai/gpt-oss-120b` -> `openai/gpt-oss-20b` |
| OpenRouter | `meta-llama/llama-3.3-70b-instruct` -> `google/gemini-4-hydrogen` -> `nvidia/nemotron-3-ultra-550b-a55b:free` -> `google/gemma-4-31b-it:free` |
| Cloudflare Workers AI | `@cf/meta/llama-3.3-70b-instruct-fp8-fast` -> `@cf/meta/llama-3.1-8b-instruct` |
| lokal | template offline, tanpa batas |

Aturan yang sama berlaku di semua provider: model premium dulu. Bila model itu
gagal atau kuotanya habis, provider yang sama langsung pindah ke model free
tier, lalu ke versi di bawahnya, sampai daftar habis. Sesudah itu pipeline
pindah ke provider berikutnya. Urutan diatur di `*_MODELS` pada `.env`
(pisahkan dengan koma). Pemakaian dicatat di `data\quotas.json` (reset tiap
hari WIB).

**Narasi**: edge-tts -> Windows SAPI -> audio senyap. Render tidak pernah berhenti
karena TTS gagal.

## 8. Hasil video

- `output\<id>\<id>_9x16.mp4` — 1080x1920, H.264, AAC 192k, subtitle terbakar.
- `output\<id>\<id>_16x9.mp4` — 1920x1080, sumber sama.
- Unggah **manual** dulu ke Shorts dan YouTube (kredensial YouTube belum ada).

## 9. Pemecahan masalah

| Gejala | Perbaikan |
|---|---|
| `ffmpeg tidak ditemukan` | `py -3 -m pip install imageio-ffmpeg` |
| TTS gagal / offline | narasi pindah ke SAPI, lalu senyap; cek `TTS_PROVIDERS` |
| Subtitle tidak muncul | isi `STUDIO_FONT` dengan path font (mis. `C:/Windows/Fonts/arial.ttf`) |
| Bot tidak menjawab | cek `TELEGRAM_BOT_TOKEN` dan `TELEGRAM_CHAT_ID`, cek `logs\studio.log` |
| Kuota teks habis | tambah key provider lain di `.env` |
| Semua topik sudah dipakai | tambah baris di `content_plan.csv`, set `dipakai` kosong |

Log: `logs\studio.log` (rinci) dan `logs\run-YYYYMMDD.log` (keluaran run.ps1).

## 10. Aturan yang dipegang kode ini

1. Video = klip bergerak. Modul gambar diam tidak ada; file gambar ditolak.
2. Semua layanan gratis, dengan failover otomatis.
3. Tidak ada token di repo. Semua key dari `.env` (tidak masuk git).
4. Laptop hanya mengatur. Render AI di Kaggle.
5. Kode tetap lokal. Tidak ada remote git sampai Farhan minta.
