# Bot persetujuan di Cloudflare Worker

Folder ini berisi bot Telegram kecil yang berjalan di Cloudflare Worker.
Tujuannya: tombol **Setuju** tetap bekerja saat laptop mati.

Alurnya:

1. Farhan menekan tombol di pesan preview Telegram.
2. Telegram mengirim update ke worker lewat webhook `POST /telegram`.
3. Worker memeriksa secret webhook, lalu memanggil GitHub
   `repository_dispatch` dengan tipe `setuju` dan `job_id`.
4. GitHub Actions menjalankan `produksi.yml`: render, unggah artifact,
   kirim video ke Telegram.

Worker tidak merender video. Worker hanya meneruskan perintah.

## Isi folder

| File | Guna |
|---|---|
| `wrangler.toml` | Nama worker, file utama, dan binding KV `STATE`. |
| `src/index.js` | Seluruh logika bot: webhook, tombol, `/status`, `/batal`, `/help`. |

## Secret worker

Empat secret. Isi satu per satu. Jangan taruh nilainya di file.

| Secret | Guna |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Token bot dari BotFather. Dipakai worker mengirim dan mengubah pesan. |
| `TELEGRAM_CHAT_ID` | Angka chat Farhan. Pesan dari chat lain diabaikan. |
| `TELEGRAM_SECRET` | Nilai `secret_token` webhook. Request tanpa header yang sama ditolak 401. |
| `GITHUB_TOKEN` | Fine-grained token repo ini dengan izin **Actions: Read and write**. Dipakai memicu `produksi.yml` dan membaca status run. |

Tanpa `GITHUB_TOKEN`, worker tetap hidup, tetapi tombol Setuju tidak bisa
memulai render. Worker akan mengubah pesan jadi "Gagal memicu render".

## Deploy pertama

Jalankan dari folder `worker/`. Nilai Cloudflare diambil dari `.env` di laptop
(jangan diketik di chat).

```bash
# 1. Namespace KV untuk status job. Catat id yang dicetak.
npx wrangler kv namespace create STATE

# 2. Tempel id itu ke wrangler.toml pada baris id = "..."

# 3. Deploy
npx wrangler deploy

# 4. Empat secret
npx wrangler secret put TELEGRAM_BOT_TOKEN
npx wrangler secret put TELEGRAM_CHAT_ID
npx wrangler secret put TELEGRAM_SECRET
npx wrangler secret put GITHUB_TOKEN

# 5. Daftarkan webhook. URL worker tercetak oleh `wrangler deploy`.
curl -s -X POST "https://api.telegram.org/bot<TOKEN>/setWebhook" \
  -H "content-type: application/json" \
  -d '{"url":"https://studio-konten-bot.farhanstudio.workers.dev/telegram","secret_token":"<TELEGRAM_SECRET>","allowed_updates":["message","callback_query"]}'

# 6. Daftar perintah di menu Telegram
curl -s -X POST "https://api.telegram.org/bot<TOKEN>/setMyCommands" \
  -H "content-type: application/json" \
  -d '{"commands":[{"command":"status","description":"Status 3 run produksi terakhir"},{"command":"batal","description":"Batalkan job yang menunggu"},{"command":"help","description":"Bantuan singkat"}]}'
```

Cek webhook aktif:

```bash
curl -s "https://api.telegram.org/bot<TOKEN>/getWebhookInfo"
```

## Deploy ulang

Sesudah mengubah `src/index.js`:

```bash
cd worker
npx wrangler deploy
```

Secret tidak perlu diisi ulang. KV juga tetap.

## Ganti URL webhook

Bila nama worker atau domain berubah, panggil `setWebhook` lagi dengan URL
baru dan `secret_token` yang sama. Satu bot hanya punya satu webhook, jadi
panggilan baru mengganti yang lama.

## Mematikan webhook (kembali ke bot lokal)

```bash
curl -s -X POST "https://api.telegram.org/bot<TOKEN>/deleteWebhook"
```

Sesudah itu jalankan lagi bot lokal di laptop (lihat bawah).

## Penting: webhook dan polling tidak bisa bersama

Telegram hanya mengirim update ke satu tempat. Bila webhook aktif, perintah
`getUpdates` (polling) milik bot lokal ditolak dengan error 409 Conflict.
Jadi pilih satu:

**Webhook aktif (laptop boleh mati):**

```bash
# Matikan bot lokal lebih dulu
MSYS2_ARG_CONV_EXCL='*' /c/Windows/System32/schtasks.exe /End /TN "StudioKonten-Bot"
MSYS2_ARG_CONV_EXCL='*' /c/Windows/System32/schtasks.exe /Change /TN "StudioKonten-Bot" /DISABLE
```

Atau lewat PowerShell:

```powershell
Stop-ScheduledTask -TaskName "StudioKonten-Bot"
Disable-ScheduledTask -TaskName "StudioKonten-Bot"
```

**Kembali ke bot lokal (polling):**

```bash
# 1. Hapus webhook dulu
curl -s -X POST "https://api.telegram.org/bot<TOKEN>/deleteWebhook"

# 2. Nyalakan lagi task bot
MSYS2_ARG_CONV_EXCL='*' /c/Windows/System32/schtasks.exe /Change /TN "StudioKonten-Bot" /ENABLE
MSYS2_ARG_CONV_EXCL='*' /c/Windows/System32/schtasks.exe /Run /TN "StudioKonten-Bot"
```

Atau lewat PowerShell:

```powershell
Enable-ScheduledTask -TaskName "StudioKonten-Bot"
Start-ScheduledTask -TaskName "StudioKonten-Bot"
```

Jangan hapus webhook sebelum worker hidup. Bila keduanya mati, tombol Setuju
tidak dilayani siapa pun.

## Uji lokal

```bash
cd worker
npx wrangler dev --port 8787 --var TELEGRAM_BOT_TOKEN:token-palsu --var TELEGRAM_CHAT_ID:437393286 --var TELEGRAM_SECRET:uji --var GITHUB_TOKEN:token-palsu
```

Lalu, di terminal lain:

```bash
# Salah secret: harus 401
curl -s -o /dev/null -w "%{http_code}\n" -X POST http://127.0.0.1:8787/telegram \
  -H "X-Telegram-Bot-Api-Secret-Token: salah" -H "content-type: application/json" \
  -d '{"update_id":1}'

# Secret benar, chat lain: harus 200 dan diabaikan
curl -s -X POST http://127.0.0.1:8787/telegram \
  -H "X-Telegram-Bot-Api-Secret-Token: uji" -H "content-type: application/json" \
  -d '{"update_id":2,"message":{"chat":{"id":1},"text":"/help"}}'
```

## Update: router agent grup (9 Des 2026)

Worker sekarang punya dua alamat dalam satu file:

| Alamat | Guna |
|---|---|
| `POST /telegram` | Chat pribadi Farhan. Perilaku lama tetap: tombol Setuju/Tunda/Tolak, `/status`, `/batal`, `/help`. Teks bebas juga dijawab agent. |
| `POST /grup` | Grup Telegram bertopik (forum). Satu topic = satu agent: Orchestrator, Analis, Penulis, Render. Setiap balasan diawali nama agent. |
| `GET /log?k=<TELEGRAM_SECRET>` | Baca-saja. Mengembalikan JSON log percakapan hari ini (KV key `log:<YYYY-MM-DD>`, maks 200 entri/hari). Tanpa kunci yang benar: 401. |

Catatan penting: Telegram hanya memberi satu URL webhook per bot. URL aktif
yang didaftarkan adalah `https://studio-konten-bot.farhanstudio.workers.dev/grup`
dengan `allowed_updates: ["message","callback_query"]`. Update chat pribadi
dan tombol Setuju ikut masuk lewat alamat ini dan dibedakan dari `chat.type`
di dalam payload, jadi tombol tetap jalan tanpa laptop menyala.

Perintah nyata dari grup atau chat pribadi (tanpa laptop):

- `status` — 3 run produksi terakhir dari GitHub Actions + keputusan job terakhir.
- `setuju [job_id]` — sama seperti tombol Setuju (`repository_dispatch` tipe `setuju`).
- `buat klip [job_id]` — `repository_dispatch` tipe `buat-klip` (`produksi.yml` menerimanya).

Teks bebas dijawab Gemini lewat secret worker `GEMINI_API_KEY` (dan urutan
model `GEMINI_MODELS` bila diisi). Bila model penuh/kuota habis (429/403),
worker pindah ke model berikutnya; bila semua habis, agent menjawab jujur
"otak sedang penuh, coba lagi nanti". Di grup, hanya pesan dari pemilik
(`TELEGRAM_CHAT_ID`) yang dilayani.

### Ingatan percakapan (10 Des 2026)

Setiap percakapan (satu chat + satu topic) punya riwayat 8 giliran terakhir
di KV key `ctx:<chat_id>:<thread_id|0>`, berlaku 7 hari. Riwayat itu ikut
dikirim ke Gemini, jadi agent ingat jawaban Farhan dan tidak bertanya ulang.

- `/lupakan` atau `/reset` — hapus riwayat percakapan di chat/topic itu.
- Agent dilarang menjawab dengan pertanyaan saja. Bila Farhan menyebut topik,
  agent langsung memberi hasil: judul, 5 kalimat narasi, 3 gambaran shot,
  lalu baris penutup `Kalau setuju, tulis: buat klip`.
- Pesan pribadi dan pesan grup sekarang dipilih dari `chat.type`, bukan dari
  alamat webhook, supaya chat pribadi tidak diperlakukan sebagai grup.
- Bila KV belum punya job, `setuju`/`buat klip` memakai job terbaru dari
  folder `jobs/` di repo.

### Skill agent (10 Des 2026)

Aturan kerja tiap agent ada di `skills/<agent>.md` (maksimal 1200 karakter).
Sumber dan lisensinya dicatat di `skills/SOURCES.md`.

Isi skill diunggah ke KV key `skill:orchestrator`, `skill:analis`,
`skill:penulis`, `skill:render` dengan satu perintah:

```bash
CLOUDFLARE_API_TOKEN=<token deploy> CLOUDFLARE_ACCOUNT_ID=<account> \
  node worker/scripts/upload-skills.mjs
```

Worker membacanya saat menjawab dan menggabungkannya ke system prompt agent.
Deploy worker tetap satu perintah (`wrangler deploy`).

Lihat aturan dari Telegram (chat pribadi atau grup):

- `/skill` — daftar keempat agent: ada atau belum diunggah, panjang isi dalam
  karakter, dan baris isi pertamanya.
- `/skill penulis` (atau Orchestrator, Analis, Render) — isi **lengkap**.
  Bila lebih dari 3.800 karakter, jawaban dipotong rapi di batas baris atau
  kalimat menjadi maksimal 3 pesan, dengan penanda `(1/3)`.
- Bentuk `@bot` juga diterima: `/skill@Kuahcilok_bot penulis`.

Menu perintah Telegram (`setMyCommands`) dipasang otomatis sekali saat worker
diakses: status, skill, klip, setuju, stop, memori, peringatan. Penandanya
disimpan di KV `cmd:set`, jadi Telegram tidak dipanggil di tiap pesan.

Aturan khusus: Penulis dan Render wajib menulis satu scene = satu kalimat narasi
+ satu prompt visual yang cocok. Prompt visual bahasa Inggris untuk Wan 2.2 dan
menyebut subjek, aksi, latar, cahaya, dan kamera. Minimal 3 scene.

### Memori jangka panjang (10 Des 2026)

Pola MEMORY.md + USER.md, disimpan di KV:

| Kunci | Isi | Batas |
|---|---|---|
| `mem:<agent>:user` | catatan tentang Farhan untuk agent itu | 1200 karakter |
| `mem:<agent>:work` | catatan kerja agent itu | 1200 karakter |
| `mem:shared` | topik terpakai, gaya disukai/ditolak, keputusan penting | 1500 karakter |

Ketiga memori dibaca setiap kali agent menjawab dan dimasukkan ke system prompt
sebagai blok berlabel MEMORI. Blok itu tidak pernah dikirim ke pengguna.
Bila memori penuh, baris paling lama dibuang dulu, jadi penyimpanan tidak pernah
ditolak.

Perintah grup:

- `/ingat <teks>` — simpan ke `mem:<agent>:work` (agent topic itu).
- `/ingat user <teks>` — simpan ke `mem:<agent>:user`.
- `/memori <agent>` — tampilkan isi memori agent itu (maksimal 15 baris).
- `/lupamemori <agent>` — hapus memori agent itu.

Memori otomatis: setelah percakapan berisi keputusan (setuju, buat klip, job,
topik, penolakan gaya), satu baris ringkas ditulis ke memori kerja. Batasnya
satu tulisan per topic per 10 menit (KV `mem:auto:<chat>:<thread>`).

Nilai video: setelah `studio deliver` mengirim video, bot mengirim pertanyaan
dengan tombol **Bagus** dan **Kurang**. Worker menyimpan pilihan ke `mem:shared`
(contoh: `video <job_id>, dinilai bagus`) dan menolak nilai kedua untuk job yang
sama (KV `nilai:<job_id>`).

Ringkasan harian: cron worker `30 16 * * *` (23:30 WIB) meringkas `log:<tanggal>`
jadi 3 baris, menambahkannya ke `mem:shared`, lalu menghapus log lebih dari 7 hari.

### Tombol Buat klip di Telegram (10 Des 2026)

Pesan rencana harian (yang punya tombol Setuju) sekarang punya tombol kedua
**Buat klip** dengan callback `buat-klip:<job_id>`. Pesan penutup rantai agent
juga punya tombol Buat klip (job terakhir dari KV).

Saat tombol ditekan, worker:

1. menjawab callback supaya tombol tidak berputar;
2. mengirim satu pesan `Render: mulai membuat klip, mode cepat`;
3. mengirim `repository_dispatch` tipe `buat-klip` dengan `job_id` dan `mode`.

Jalan lain: `/klip <job_id>` (mode cepat) atau `/klip <job_id> kualitas`.
Tanpa job_id, worker memakai job terakhir dari KV. Bila tidak ada job:
`Belum ada rencana. Tunggu rencana pagi.` Bila job_id tidak ada di repo:
`Job <id> tidak ada. Cek /status atau tunggu rencana pagi.`

Setuju tetap memakai jalur lama tanpa memaksa mode, jadi mode di `job.json`
yang dipakai. Render baru jalan setelah tombol Setuju atau `buat klip`.

### Klip dibuat di cloud (10 Des 2026)

`produksi.yml` sekarang membuat klip Wan 2.2 di Kaggle sebelum render, jadi
laptop boleh mati. Urutannya: pasang `kaggle` + `six`, tulis kredensial dari
secret `KAGGLE_USERNAME`/`KAGGLE_KEY` ke `~/.kaggle/kaggle.json` (isi tidak
dicetak, `chmod 600`), ambil scene dari job, tulis shot list ke notebook, push
kernel, pantau status tiap 30 detik sampai 40 menit, unduh hasil ke
`clips/<job_id>`, cek `.mp4` > 100 KB dan `ffprobe`, lalu pasang klip ke scene.

Scene (narasi + prompt visual bahasa Inggris) disimpan di `job.json` saat job
dibuat. Prompt itu yang dipakai kernel, bukan teks tetap. `scenes=1` pada
`workflow_dispatch` membuat satu scene saja untuk uji hemat kuota.

Mode klip: `cepat` (default) memakai LoRA 4 langkah PEFT untuk Wan 2.2 TI2V-5B
dari repo publik `Perflow-Shuai/LongLive-LoRA-Wan2.2-TI2V-5B-nonAR-DMD-main-RGS3-iter1000`
(`adapter_model.safetensors`), 4 steps, 81 frame, 480x832, guidance 1.0.
`kualitas` tetap 30 steps dan 121 frame tanpa LoRA. Bila LoRA gagal diunduh
atau dimuat, kernel kembali ke 30 steps tanpa LoRA dan tetap jalan. Mode
tersimpan di `job.json` (`python -m studio mode/set-mode`) dan bisa dioper
dari `workflow_dispatch` (`mode=cepat|kualitas`). Waktu per klip ditulis ke
`timing.json` di folder output.

Pesan Telegram per job maksimal 4: mulai klip, klip selesai, video terkirim,
lalu pertanyaan nilai. Bila kuota GPU habis, bot mengirim
`Render: kuota GPU Kaggle habis minggu ini, coba Sabtu` dan render dilewati.

Perintah baru: `python -m studio scenes --job <id> [--limit N]`,
`python -m studio attach-clips --job <id> --folder clips/<id> [--limit N]`,
`python -m studio kabar --teks "..."`.

### Rantai obrolan antar agent (10 Des 2026)

Perintah tanpa awalan agent, atau perintah ke Orchestrator, sekarang menjalankan
rantai 4 pesan berurutan di grup:

1. Orchestrator menulis rencana 3-5 baris.
2. Analis mengirim topik, alasan, gerbang, dan hook.
3. Penulis mengirim naskah 3 scene (narasi + prompt visual).
4. Orchestrator menutup: `Bahan siap. Tulis: buat klip.`

Render TIDAK jalan otomatis. GPU baru dipakai setelah Farhan menulis `buat klip`
atau menekan tombol Setuju. Tiap agent memakai `skill:` dan `mem:` miliknya
sendiri; blok MEMORI tidak pernah dikirim ke grup.

Teknis:

- Rantai jalan lewat `ctx.waitUntil` setelah webhook menjawab, jadi Telegram
tidak menunggu. Batas: 4 pesan agent dan 30 detik per perintah. Bila waktu
habis, Orchestrator mengirim `lanjut nanti, ketik 'lanjut'`.
- Status disimpan di KV `chain:<chat>:<topic>` (langkah selesai + bahan tiap
langkah). `lanjut` meneruskan langkah yang belum jalan tanpa mengulang.
- Kunci `chain:lock:<chat>:<topic>` (TTL 60 detik) mencegah dua rantai dari
satu perintah; perintah kedua saat rantai jalan diabaikan.
- `/stop` membatalkan rantai. Pesan yang belum terkirim tidak dikirim
(termasuk pesan gagal dari model).
- Bila semua model gagal (429/403), agent yang gagal mengirim satu pesan jujur
`otak sedang penuh, coba lagi nanti. Ketik lanjut.`
- Model Gemini yang terakhir berhasil dicoba lebih dulu (KV `gemini:model:ok`,
10 menit), supaya rantai tidak lambat karena model yang sedang kena kuota.

Cara membuat grupnya ada di langkah terakhir laporan turn ini: buat grup,
hidupkan Topics, buat topic Orchestrator/Analis/Penulis/Render, lalu
tambahkan @Kuahcilok_bot sebagai admin.
