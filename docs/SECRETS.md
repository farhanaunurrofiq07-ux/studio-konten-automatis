# Rahasia repo GitHub

Repo ini publik. Jangan pernah menaruh `.env`, token, atau key di dalam file.
Semua nilai di bawah dibaca dari **Settings -> Secrets and variables -> Actions**.
File `.env` sudah ditolak `.gitignore`.

Isi rahasia ini sendiri. Jangan kirim lewat chat.

## Daftar rahasia

| Nama rahasia | Gunanya |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Token bot dari @BotFather, dipakai mengirim pesan, video, dan tombol setuju ke Telegram. |
| `TELEGRAM_CHAT_ID` | Angka ID chat Farhan (contoh `437393286`), tujuan semua pesan dan video. |
| `GEMINI_API_KEY` | Membuat judul dan naskah lewat Gemini (model premium dulu, lalu free tier). |
| `GROQ_API_KEY` | Cadangan pembuat naskah bila Gemini gagal atau kuotanya habis. |
| `OPENROUTER_API_KEY` | Cadangan pembuat naskah berikutnya, dengan daftar model premium dan free. |
| `CLOUDFLARE_ACCOUNT_ID` | Bagian pertama kredensial Cloudflare Workers AI untuk naskah cadangan. |
| `CLOUDFLARE_API_TOKEN` | Token Cloudflare Workers AI, pasangan dari account id di atas. |
| `KAGGLE_USERNAME` | Nama akun Kaggle, untuk mengambil klip video dari notebook GPU nanti. |
| `KAGGLE_KEY` | Kunci API Kaggle, pasangan dari username di atas. |

## Cara mengisi

Lewat halaman web:

1. Buka <https://github.com/faranaunurrofiq07-ux/studio-konten-automatis/settings/secrets/actions>
   (ganti bila username berbeda: `farhanaunurrofiq07-ux`).
2. Klik **New repository secret**.
3. Isi **Name** persis seperti tabel di atas, lalu **Secret**.
4. Klik **Add secret**. Ulangi untuk sembilan rahasia.

Lewat terminal, bila GitHub CLI sudah login (`gh auth login`):

```bash
gh secret set TELEGRAM_BOT_TOKEN --repo farhanaunurrofiq07-ux/studio-konten-automatis
gh secret set TELEGRAM_CHAT_ID --repo farhanaunurrofiq07-ux/studio-konten-automatis
gh secret set GEMINI_API_KEY --repo farhanaunurrofiq07-ux/studio-konten-automatis
gh secret set GROQ_API_KEY --repo farhanaunurrofiq07-ux/studio-konten-automatis
gh secret set OPENROUTER_API_KEY --repo farhanaunurrofiq07-ux/studio-konten-automatis
gh secret set CLOUDFLARE_ACCOUNT_ID --repo farhanaunurrofiq07-ux/studio-konten-automatis
gh secret set CLOUDFLARE_API_TOKEN --repo farhanaunurrofiq07-ux/studio-konten-automatis
gh secret set KAGGLE_USERNAME --repo farhanaunurrofiq07-ux/studio-konten-automatis
gh secret set KAGGLE_KEY --repo farhanaunurrofiq07-ux/studio-konten-automatis
```

Nilai terbaik diambil dari `.env` di laptop. Buka file itu dengan editor, salin
satu per satu. Jangan menyalin seluruh isi `.env`.

## Yang tidak perlu diisi

- `STUDIO_FFMPEG`, `POWERSHELL_EXE`, `NSSM_EXE`: hanya untuk Windows. Di Ubuntu,
  ffmpeg datang dari paket apt.
- `TEXT_PROVIDERS`, `TTS_PROVIDERS`, `STUDIO_FPS`, `STUDIO_FORMATS`: sudah punya
  nilai bawaan yang sama seperti di `.env.example`.
