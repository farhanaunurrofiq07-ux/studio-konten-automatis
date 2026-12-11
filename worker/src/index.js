/**
 * Bot Telegram Studio Konten Otomatis + router agent grup.
 *
 * Dua alamat webhook, satu otak yang sama:
 *   POST /telegram  chat pribadi Farhan. Perilaku lama tetap jalan:
 *                   tombol Setuju/Tunda/Tolak dan /status /batal /help.
 *   POST /grup      grup Telegram bertopik (forum). Satu topic = satu agent:
 *                   Orchestrator, Analis, Penulis, Render. Telegram hanya
 *                   punya SATU url webhook per bot, jadi alamat aktif yang
 *                   didaftarkan adalah /grup; /telegram tetap diterima di
 *                   worker yang sama bila webhook lama masih menunjuk ke sana.
 *
 * Setiap balasan di grup diawali nama agent, contoh "Analis: ...".
 * Teks bebas dijawab Gemini (secret GEMINI_API_KEY) dengan fallback model
 * berurutan; bila semua model habis/kuota penuh, agent menjawab jujur
 * "otak sedang penuh, coba lagi nanti".
 *
 * Perintah nyata tanpa laptop:
 *   status          -> 3 run produksi terakhir + keputusan job terakhir
 *   setuju [job]    -> repository_dispatch tipe `setuju` (sama seperti tombol)
 *   buat klip [job] -> repository_dispatch tipe `buat-klip` (produksi.yml)
 *
 * Rahasia worker (wrangler secret put, tidak pernah ada di file ini):
 *   TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, TELEGRAM_SECRET, GITHUB_TOKEN,
 *   GEMINI_API_KEY
 * KV STATE:
 *   job:<job_id>        status job dari tombol / perintah
 *   log:<YYYY-MM-DD>    log percakapan agent hari itu (maks 200 entri)
 *   topic:<thread_id>   nama topic forum -> agent (dipelajari dari update)
 *   grp:<chat>:topic:<agent>  thread_id topic tiap agent di grup itu
 *   grp:bootstrap:<chat>      tanda perkenalan otomatis sudah jalan sekali
 *
 * /perkenalan di grup: tiap agent memperkenalkan diri di topic miliknya
 * (dibuat otak Gemini, maks 3 baris). Otomatis sekali saat bot pertama
 * masuk grup (pesan new_chat_members), disimpan di grp:bootstrap.
 */

const REPO = "farhanaunurrofiq07-ux/studio-konten-automatis";
const DEFAULT_FORMAT = "both";
const TZ = "Asia/Jakarta";
const MAKS_LOG_HARIAN = 200;

// Urutan fallback model Gemini. Bila GEMINI_MODELS diisi, urutan itu yang dipakai.
const MODEL_GEMINI_DEFAULT = [
  "gemini-4-carbon",
  "gemini-4-neon",
  "gemini-4-hydrogen",
  "gemini-3.8-flash",
  "gemini-3.5-flash-lite",
  "gemini-2.0-flash",
  "gemini-1.5-flash",
];

const AGENTS = {
  Orchestrator: {
    peran:
      "kamu Orchestrator Studio Konten Otomatis. Kamu memecah perintah Farhan " +
      "menjadi tugas kecil dan berurutan untuk agent lain: Analis (riset topik dan tren), " +
      "Penulis (naskah dan caption), Render (klip, render video, kirim ke Telegram). " +
      "Jawab singkat, bahasa Indonesia santai dan jelas. Tulis rencana sebagai langkah " +
      "bernilai: 1) Analis: ... 2) Penulis: ... 3) Render: ... Sebut hanya langkah yang perlu.",
  },
  Analis: {
    peran:
      "kamu Analis Studio Konten Otomatis. Tugasmu riset: ide topik video pendek, tren, " +
      "dan sudut pandang yang segar. Jawab singkat, bahasa Indonesia santai dan jelas, " +
      "beri 3 sampai 5 ide konkret bila diminta ide.",
  },
  Penulis: {
    peran:
      "kamu Penulis Studio Konten Otomatis. Tugasmu naskah video pendek vertikal, judul, " +
      "dan caption. Jawab singkat, bahasa Indonesia santai dan jelas. Narasi pendek, " +
      "satu kalimat per baris bila diminta naskah.",
  },
  Render: {
    peran:
      "kamu Render Studio Konten Otomatis. Tugasmu klip video AI dan render. Kamu tahu " +
      "klip asli dibuat Wan 2.2 di Kaggle (480x832, 24 fps), lalu dirender 9:16 dengan " +
      "ffmpeg di GitHub Actions memakai secret KAGGLE_USERNAME dan KAGGLE_KEY. " +
      "Jawab singkat dan praktis, bahasa Indonesia santai.",
  },
};
const NAMA_AGENT = Object.keys(AGENTS);

// Aturan tambahan untuk semua agent: baca riwayat dulu, jangan tanya ulang.
const ATURAN =
  "Aturan umum: baca riwayat percakapan sebelum menjawab. " +
  "Jangan tanya ulang hal yang sudah dijawab Farhan. Jangan membalas dengan pertanyaan saja. " +
  "Ikuti aturan kerja dan format jawaban di atas. " +
  "Jangan mengaku sudah merender atau mengirim video bila belum ada perintah buat klip. " +
  "Bahasa Indonesia santai, tanpa jargon, maksimal 12 baris.";
const MAKS_KONTEKS = 8;

// Memori jangka panjang (pola MEMORY.md + USER.md, disimpan di KV).
const BATAS_MEM_USER = 1200;
const BATAS_MEM_WORK = 1200;
const BATAS_MEM_SHARED = 1500;
const JEDA_MEM_AUTO = 10 * 60 * 1000;
const UMUR_LOG_HARI = 7;

// Cadangan perkenalan bila otak penuh. Teks utama selalu dari Gemini;
// ini hanya dipakai bila semua model gagal, supaya grup tidak bisu.
const INTRO = {
  Orchestrator: {
    singkat: "Aku pecah perintahmu jadi tugas kecil untuk agent lain.",
    contoh: "@orchestrator buatkan episode besok",
  },
  Analis: {
    singkat: "Aku cari ide topik yang bagus dan lagi ramai.",
    contoh: "@analis topik apa yang bagus minggu ini",
  },
  Penulis: {
    singkat: "Aku tulis naskah video pendek dan caption-nya.",
    contoh: "@penulis buatkan naskah soal baterai ponsel",
  },
  Render: {
    singkat: "Aku buat klip dan jalankan render video dari cloud.",
    contoh: "@render buat klip untuk job terakhir",
  },
};

export default {
  async fetch(request, env, ctx) {
    const url = new URL(request.url);
    const path = url.pathname.replace(/\/+$/, "") || "/";
    if (path === "/telegram" || path === "/grup") {
      if (request.method !== "POST") {
        return json({ ok: false, error: "method not allowed" }, 405);
      }
      return handleWebhook(request, env, path === "/grup" ? "grup" : "pribadi", ctx);
    }
    if (path === "/log") {
      if (request.method !== "GET") {
        return json({ ok: false, error: "method not allowed" }, 405);
      }
      return handleLog(url, env);
    }
    if (path === "/") {
      return new Response(
        "Bot Studio Konten aktif. Webhook: POST /grup (grup) dan POST /telegram (pribadi). Log: GET /log?k=<secret>.\n",
        { headers: { "content-type": "text/plain; charset=utf-8" } },
      );
    }
    return json({ ok: false, error: "not found" }, 404);
  },

  // Cron 23:30 WIB: ringkas log hari itu ke memori proyek, pangkas log lama.
  async scheduled(event, env, ctx) {
    ctx.waitUntil(ringkasHarian(env));
  },
};

// --- kecil-kecil ----------------------------------------------------------

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

function safeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string") return false;
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

function waktu(date = new Date()) {
  return new Intl.DateTimeFormat("id-ID", {
    timeZone: TZ,
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

function hariJakarta(date = new Date()) {
  // en-CA memberi YYYY-MM-DD.
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: TZ,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(date);
}

function potong(text, max = 3900) {
  return String(text).slice(0, max);
}

// --- Telegram -------------------------------------------------------------

async function tg(env, method, payload) {
  if (!env.TELEGRAM_BOT_TOKEN) {
    console.log("TELEGRAM_BOT_TOKEN belum diisi");
    return { ok: false, description: "token kosong" };
  }
  const res = await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/${method}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
  });
  let data = {};
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  if (!data.ok) console.log("Telegram menolak", method, data.description || res.status);
  return data;
}

function kirim(env, chatId, text, threadId = null, keyboard = null) {
  const payload = {
    chat_id: chatId,
    text: potong(text),
    disable_web_page_preview: true,
  };
  if (threadId) payload.message_thread_id = threadId;
  if (keyboard) payload.reply_markup = { inline_keyboard: keyboard };
  return tg(env, "sendMessage", payload);
}

// Menu perintah di Telegram (tombol "/" di kolom tulis). Didaftarkan sekali,
// ditandai KV `cmd:set`, supaya tidak memanggil Telegram di tiap pesan.
const PERINTAH_MENU = [
  { command: "status", description: "3 run produksi terakhir dan status job" },
  { command: "skill", description: "Lihat aturan kerja tiap agent" },
  { command: "klip", description: "Buat klip untuk job terakhir" },
  { command: "setuju", description: "Setujui dan render job" },
  { command: "stop", description: "Hentikan rantai agent" },
  { command: "memori", description: "Lihat memori agent" },
  { command: "peringatan", description: "Lihat catatan penting dan penolakan" },
];

async function pastikanPerintah(env) {
  if (!env.STATE) return null;
  try {
    if (await env.STATE.get("cmd:set")) return null;
  } catch {
    return null;
  }
  const hasil = await tg(env, "setMyCommands", { commands: PERINTAH_MENU });
  if (hasil && hasil.ok) {
    try {
      await env.STATE.put("cmd:set", new Date().toISOString());
    } catch {}
    console.log("MENU_PERINTAH dipasang", PERINTAH_MENU.length, "perintah");
  } else {
    console.log("MENU_PERINTAH gagal", (hasil && hasil.description) || "-");
  }
  return hasil;
}

/** Tombol Setuju + Buat klip. Tanpa job_id hanya Buat klip (pakai job terakhir KV). */
function tombolJob(jobId = "") {
  const baris = [{ text: "Buat klip", callback_data: `buat-klip:${jobId || ""}` }];
  if (jobId) baris.unshift({ text: "Setuju", callback_data: `setuju:${jobId}` });
  return [baris];
}

/** Balasan agent: selalu diawali nama agent. Juga dicatat console.log untuk uji lokal. */
async function balasAgent(env, chatId, threadId, agent, text, entriLog = null, keyboard = null) {
  const bersih = String(text || "").trim();
  const nama = NAMA_AGENT.includes(agent) ? agent : "Orchestrator";
  // Buang awalan nama agent dari Gemini bila dobel, lalu pasang satu kali.
  const tanpaAwalan = bersih.replace(/^(Orchestrator|Analis|Penulis|Render)\s*:\s*/i, "");
  const pesan = `${nama}: ${tanpaAwalan || "Siap."}`;
  console.log("BALASAN_AGENT", pesan);
  const hasil = await kirim(env, chatId, pesan, threadId, keyboard);
  if (entriLog) {
    entriLog.agent = nama;
    entriLog.text_out = pesan;
    entriLog.telegram_ok = Boolean(hasil && hasil.ok);
    entriLog.message_id = (hasil && hasil.result && hasil.result.message_id) || null;
  }
  return hasil;
}

function jawabTombol(env, callbackId, text) {
  return tg(env, "answerCallbackQuery", {
    callback_query_id: callbackId,
    text: potong(text, 190),
  });
}

/** Ubah pesan jadi teks baru dan buang tombolnya. */
async function ubahPesan(env, chatId, messageId, text, caption = false) {
  if (!messageId) return { ok: false };
  const method = caption ? "editMessageCaption" : "editMessageText";
  const payload = {
    chat_id: chatId,
    message_id: messageId,
    reply_markup: { inline_keyboard: [] },
  };
  if (caption) payload.caption = potong(text, 1000);
  else {
    payload.text = potong(text);
    payload.disable_web_page_preview = true;
  }
  const result = await tg(env, method, payload);
  if (result.ok) return result;
  const other = caption ? "editMessageText" : "editMessageCaption";
  const alt = { chat_id: chatId, message_id: messageId, reply_markup: { inline_keyboard: [] } };
  if (caption) {
    alt.text = potong(text);
    alt.disable_web_page_preview = true;
  } else {
    alt.caption = potong(text, 1000);
  }
  return tg(env, other, alt);
}

// --- GitHub ---------------------------------------------------------------

async function github(env, path, init = {}) {
  if (!env.GITHUB_TOKEN) {
    return { ok: false, status: 0, error: "GITHUB_TOKEN belum dipasang sebagai secret worker" };
  }
  const res = await fetch(`https://api.github.com${path}`, {
    ...init,
    headers: {
      authorization: `Bearer ${env.GITHUB_TOKEN}`,
      accept: "application/vnd.github+json",
      "x-github-api-version": "2022-11-28",
      "user-agent": "studio-konten-worker",
      "content-type": "application/json",
    },
  });
  let data = null;
  const raw = await res.text();
  if (raw) {
    try {
      data = JSON.parse(raw);
    } catch {
      data = null;
    }
  }
  if (!res.ok) {
    const msg = (data && data.message) || res.statusText || "gagal";
    return { ok: false, status: res.status, error: msg };
  }
  return { ok: true, status: res.status, data };
}

function picuProduksi(env, jobId, tipe = "setuju", mode = "") {
  const payload = { job_id: jobId, format: DEFAULT_FORMAT };
  if (mode) payload.mode = mode;
  return github(env, `/repos/${REPO}/dispatches`, {
    method: "POST",
    body: JSON.stringify({ event_type: tipe, client_payload: payload }),
  });
}

async function tigaRunTerakhir(env) {
  const res = await github(env, `/repos/${REPO}/actions/workflows/produksi.yml/runs?per_page=3`);
  if (!res.ok) return null;
  const runs = (res.data && res.data.workflow_runs) || [];
  return runs.map((run) => ({
    number: run.run_number,
    status: run.status,
    conclusion: run.conclusion,
    waktu: waktu(new Date(run.created_at)),
    url: run.html_url,
  }));
}

// --- KV -------------------------------------------------------------------

async function simpanStatus(env, jobId, status, by, note = "") {
  if (!env.STATE) {
    console.log("KV STATE belum terpasang");
    return;
  }
  const nilai = {
    job_id: jobId,
    status,
    waktu: new Date().toISOString(),
    oleh: by,
    catatan: note,
  };
  try {
    await env.STATE.put(`job:${jobId}`, JSON.stringify(nilai));
  } catch (exc) {
    console.log("Gagal menulis KV:", String(exc));
  }
}

async function statusJob(env) {
  if (!env.STATE) return [];
  try {
    const daftar = await env.STATE.list({ prefix: "job:", limit: 20 });
    const hasil = [];
    for (const key of daftar.keys) {
      const isi = await env.STATE.get(key.name, "json");
      if (isi) hasil.push(isi);
    }
    hasil.sort((a, b) => String(b.waktu).localeCompare(String(a.waktu)));
    return hasil;
  } catch (exc) {
    console.log("Gagal membaca KV:", String(exc));
    return [];
  }
}

/** Simpan satu entri percakapan. Maks 200 entri per hari (Jakarta). */
async function catatLog(env, entri) {
  if (!env.STATE) return;
  const hari = hariJakarta();
  const key = `log:${hari}`;
  try {
    let daftar = [];
    try {
      daftar = (await env.STATE.get(key, "json")) || [];
    } catch {
      daftar = [];
    }
    if (!Array.isArray(daftar)) daftar = [];
    daftar.push({
      waktu: new Date().toISOString(),
      ...entri,
    });
    if (daftar.length > MAKS_LOG_HARIAN) daftar = daftar.slice(-MAKS_LOG_HARIAN);
    await env.STATE.put(key, JSON.stringify(daftar));
  } catch (exc) {
    console.log("Gagal menulis log KV:", String(exc));
  }
}

async function bacaLog(env, hari) {
  if (!env.STATE) return [];
  const daftar = await env.STATE.get(`log:${hari}`, "json");
  return Array.isArray(daftar) ? daftar : [];
}

/** GET /log?k=<TELEGRAM_SECRET>[&date=YYYY-MM-DD] — baca-saja, untuk halaman nanti. */
async function handleLog(url, env) {
  const k = url.searchParams.get("k") || "";
  if (!env.TELEGRAM_SECRET || !safeEqual(k, env.TELEGRAM_SECRET)) {
    return json({ ok: false, error: "unauthorized" }, 401);
  }
  const tanggal = url.searchParams.get("date") || hariJakarta();
  if (!/^\d{4}-\d{2}-\d{2}$/.test(tanggal)) {
    return json({ ok: false, error: "date harus YYYY-MM-DD" }, 400);
  }
  const log = await bacaLog(env, tanggal);
  return json({ ok: true, date: tanggal, count: log.length, log });
}

// --- Ingatan percakapan ---------------------------------------------------
// Satu percakapan = satu chat + satu topic. Disimpan di KV supaya agent ingat
// jawaban Farhan dan tidak bertanya ulang.

function kunciKonteks(chatId, threadId) {
  return `ctx:${chatId}:${threadId || 0}`;
}

/** Aturan kerja agent dari KV `skill:<agent>` (diunggah skrip upload-skills). */
async function bacaSkill(env, agent) {
  if (!env.STATE) return "";
  try {
    return (await env.STATE.get(`skill:${String(agent).toLowerCase()}`)) || "";
  } catch {
    return "";
  }
}

/** Baris isi pertama skill (bukan judul), untuk ringkasan di daftar /skill. */
function barisIsiSkill(isi) {
  const baris = String(isi || "")
    .split(/\n+/)
    .map((s) => s.trim())
    .filter(Boolean);
  const isiBaris = baris.find((s) => !s.startsWith("#")) || baris[0] || "";
  return satuBaris(isiBaris, 70);
}

/** Potong di batas yang rapi: paragraf, lalu baris, lalu kalimat, lalu kata. */
function potongRapi(teks, target) {
  const calon = teks.slice(0, Math.min(target, teks.length));
  const paragraf = calon.lastIndexOf("\n\n");
  if (paragraf > calon.length * 0.5) return calon.slice(0, paragraf + 1);
  const barisBaru = calon.lastIndexOf("\n");
  if (barisBaru > calon.length * 0.5) return calon.slice(0, barisBaru + 1);
  const titik = calon.lastIndexOf(". ");
  if (titik > calon.length * 0.5) return calon.slice(0, titik + 2);
  const spasi = calon.lastIndexOf(" ");
  if (spasi > calon.length * 0.5) return calon.slice(0, spasi + 1);
  return calon;
}

/** Pecah skill panjang jadi maksimal 3 pesan, masing-masing di bawah 3.800 karakter. */
function pecahSkill(isi) {
  const teks = String(isi || "").trim();
  if (!teks) return [];
  const MAKS_PESAN = 3800;
  const MAKS_BAGIAN = 3;
  if (teks.length <= MAKS_PESAN) return [teks];
  const target = Math.min(MAKS_PESAN, Math.ceil(teks.length / MAKS_BAGIAN));
  const bagian = [];
  let sisa = teks;
  while (sisa) {
    if (sisa.length <= target || bagian.length === MAKS_BAGIAN - 1) {
      bagian.push(sisa);
      break;
    }
    const satu = potongRapi(sisa, target);
    bagian.push(satu);
    sisa = sisa.slice(satu.length).replace(/^\n+/, "");
  }
  return bagian.map((s) => s.trim()).filter(Boolean);
}

// --- Memori jangka panjang ------------------------------------------------

function kunciMem(agent, jenis) {
  return jenis === "shared" ? "mem:shared" : `mem:${String(agent).toLowerCase()}:${jenis}`;
}

function batasMem(jenis) {
  if (jenis === "shared") return BATAS_MEM_SHARED;
  return jenis === "user" ? BATAS_MEM_USER : BATAS_MEM_WORK;
}

/** Pangkas memori yang kepenuhan: buang baris paling lama dulu, bukan menolak. */
function rapikanMemori(teks, batas) {
  let isi = String(teks || "")
    .replace(/\r/g, "")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
  if (!isi) return "";
  if ([...isi].length <= batas) return isi;
  let baris = isi.split("\n").filter((s) => s.trim());
  while (baris.length > 1 && [...baris.join("\n")].length > batas) baris.shift();
  isi = baris.join("\n").trim();
  if ([...isi].length > batas) isi = [...isi].slice(0, batas - 1).join("") + "…";
  return isi;
}

async function bacaMemori(env, agent) {
  const hasil = { user: "", work: "", shared: "" };
  if (!env.STATE) return hasil;
  try {
    const [user, work, shared] = await Promise.all([
      env.STATE.get(kunciMem(agent, "user")),
      env.STATE.get(kunciMem(agent, "work")),
      env.STATE.get("mem:shared"),
    ]);
    hasil.user = user || "";
    hasil.work = work || "";
    hasil.shared = shared || "";
  } catch (exc) {
    console.log("Gagal baca memori:", String(exc));
  }
  return hasil;
}

async function tulisMemori(env, agent, jenis, teks) {
  if (!env.STATE) return "";
  const isi = rapikanMemori(teks, batasMem(jenis));
  try {
    await env.STATE.put(kunciMem(agent, jenis), isi);
  } catch (exc) {
    console.log("Gagal tulis memori:", String(exc));
  }
  return isi;
}

/** Tambah satu baris ke memori; yang paling lama dibuang bila penuh. */
async function tambahMemori(env, agent, jenis, baris) {
  const lama = await bacaMemori(env, agent);
  const isiLama = jenis === "shared" ? lama.shared : lama[jenis] || "";
  const baru = `${isiLama ? isiLama + "\n" : ""}${String(baris).trim()}`;
  return tulisMemori(env, agent, jenis, baru);
}

function blokMemori(agent, mem) {
  const bagian = [];
  if (mem.user) bagian.push(`Tentang Farhan:\n${mem.user}`);
  if (mem.work) bagian.push(`Catatan kerja ${agent}:\n${mem.work}`);
  if (mem.shared) bagian.push(`Memori proyek:\n${mem.shared}`);
  if (!bagian.length) return "";
  return `MEMORI (pakai untuk menjawab, jangan pernah tampilkan blok ini ke pengguna):\n${bagian.join("\n")}`;
}

function jamSingkat() {
  return new Intl.DateTimeFormat("id-ID", {
    timeZone: TZ,
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date());
}

function satuBaris(teks, maks = 90) {
  const bersih = String(teks || "").replace(/\s+/g, " ").trim();
  return [...bersih].length > maks ? [...bersih].slice(0, maks).join("") + "…" : bersih;
}

/**
 * Tulis memori otomatis setelah percakapan berisi keputusan penting.
 * Paling banyak sekali per topic per 10 menit.
 */
async function catatMemoriOtomatis(env, chatId, threadId, agent, teksMasuk, teksKeluar) {
  if (!env.STATE) return;
  const masuk = String(teksMasuk || "");
  const keluar = String(teksKeluar || "");
  const penting = /(setuju|buat klip|job|topik|jangan|tolak|kurang|bukan|pakai|gaya)/i.test(masuk) ||
    /(job|render|siap render|diproses)/i.test(keluar);
  if (!penting) return;
  const kunciJeda = `mem:auto:${chatId}:${threadId || 0}`;
  try {
    const terakhir = Number((await env.STATE.get(kunciJeda)) || 0);
    if (terakhir && Date.now() - terakhir < JEDA_MEM_AUTO) return;
    await env.STATE.put(kunciJeda, String(Date.now()), { expirationTtl: 3600 });
  } catch {
    return;
  }
  const baris = `${jamSingkat()} ${satuBaris(masuk)}`;
  await tambahMemori(env, agent, "work", baris);
  if (/(jangan|tolak|kurang|bukan)/i.test(masuk)) {
    await tambahMemori(env, agent, "shared", `${jamSingkat()} ditolak: ${satuBaris(masuk, 80)}`);
  }
}

async function bacaKonteks(env, chatId, threadId) {
  if (!env.STATE) return [];
  try {
    const isi = await env.STATE.get(kunciKonteks(chatId, threadId), "json");
    return Array.isArray(isi) ? isi : [];
  } catch {
    return [];
  }
}

async function simpanKonteks(env, chatId, threadId, tambahan) {
  if (!env.STATE) return;
  try {
    const riwayat = await bacaKonteks(env, chatId, threadId);
    riwayat.push(...tambahan);
    const sisa = riwayat.slice(-MAKS_KONTEKS);
    await env.STATE.put(kunciKonteks(chatId, threadId), JSON.stringify(sisa), {
      expirationTtl: 7 * 24 * 60 * 60,
    });
  } catch (exc) {
    console.log("Gagal simpan konteks:", String(exc));
  }
}

async function hapusKonteks(env, chatId, threadId) {
  if (!env.STATE) return;
  try {
    await env.STATE.delete(kunciKonteks(chatId, threadId));
  } catch (exc) {
    console.log("Gagal hapus konteks:", String(exc));
  }
}

/** Ringkasan harian 3 baris ke mem:shared, lalu hapus log lebih dari 7 hari. */
async function ringkasHarian(env) {
  if (!env.STATE) return null;
  const tanggal = hariJakarta();
  const log = await bacaLog(env, tanggal);
  let ringkas = "";
  if (log.length) {
    const hitung = {};
    for (const e of log) {
      const nama = e.agent || "?";
      hitung[nama] = (hitung[nama] || 0) + 1;
    }
    const agentTeks = Object.entries(hitung)
      .sort((a, b) => b[1] - a[1])
      .map(([k, v]) => `${k} ${v}`)
      .join(", ");
    const masukan = log
      .map((e) => String(e.text_in || ""))
      .filter((t) => t && !t.startsWith("/"));
    const tema = satuBaris(masukan.slice(0, 3).join("; "), 120);
    const nyata = log.filter((e) =>
      /^(setuju|buat klip|status)\b/i.test(String(e.text_in || "").trim()),
    ).length;
    const terkirim = log.filter((e) => e.telegram_ok).length;
    ringkas = [
      `${tanggal}: ${log.length} pesan (${agentTeks})`,
      `Tema: ${tema || "-"}`,
      `Perintah nyata: ${nyata}. Balasan terkirim: ${terkirim}.`,
    ].join("\n");
    await tambahMemori(env, "shared", "shared", ringkas);
    console.log("RINGKASAN_HARIAN", tanggal, log.length, "entri");
  } else {
    console.log("RINGKASAN_HARIAN", tanggal, "log kosong");
  }

  // Pangkas log yang lebih tua dari 7 hari.
  try {
    const daftar = await env.STATE.list({ prefix: "log:", limit: 100 });
    const batas = new Date(Date.now() - UMUR_LOG_HARI * 24 * 60 * 60 * 1000);
    const batasHari = hariJakarta(batas);
    for (const key of daftar.keys) {
      const hari = key.name.slice("log:".length);
      if (/^\d{4}-\d{2}-\d{2}$/.test(hari) && hari < batasHari) {
        await env.STATE.delete(key.name);
        console.log("LOG_LAMA_DIHAPUS", hari);
      }
    }
  } catch (exc) {
    console.log("Gagal pangkas log lama:", String(exc));
  }
  return ringkas;
}

// --- Otak agent: Gemini dengan fallback berurutan -------------------------

function modelGemini(env) {
  const dariEnv = String(env.GEMINI_MODELS || "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  const daftar = dariEnv.length ? dariEnv : MODEL_GEMINI_DEFAULT.slice();
  if (env.GEMINI_MODEL) {
    const m = String(env.GEMINI_MODEL).trim();
    if (m && !daftar.includes(m)) daftar.unshift(m);
  }
  return daftar;
}

/**
 * Tanya Gemini. Coba model satu per satu; bila 429/403/404/5xx (kuota penuh
 * atau model tidak ada), lanjut ke model berikutnya. Null bila semua gagal.
 */
async function tanyaGemini(env, agent, teksUser, konteks = "", riwayat = []) {
  if (!env.GEMINI_API_KEY) {
    console.log("GEMINI_API_KEY belum dipasang sebagai secret worker");
    return null;
  }
  const skill = await bacaSkill(env, agent);
  const mem = await bacaMemori(env, agent);
  const system = [skill, AGENTS[agent].peran, ATURAN, blokMemori(agent, mem)]
    .filter(Boolean)
    .join("\n\n");
  const isi = konteks ? `${konteks}\n\nPesan Farhan: ${teksUser}` : teksUser;
  const contents = [];
  for (const r of Array.isArray(riwayat) ? riwayat : []) {
    const peran = r && r.role === "model" ? "model" : "user";
    const teks = String((r && r.text) || "").slice(0, 800);
    if (!teks) continue;
    const akhir = contents[contents.length - 1];
    if (akhir && akhir.role === peran) akhir.parts[0].text += `\n${teks}`;
    else contents.push({ role: peran, parts: [{ text: teks }] });
  }
  if (contents.length && contents[0].role === "model") contents.unshift({ role: "user", parts: [{ text: "(lanjut)" }] });
  const akhir = contents[contents.length - 1];
  if (akhir && akhir.role === "user") akhir.parts[0].text += `\n${isi}`;
  else contents.push({ role: "user", parts: [{ text: isi }] });
  // Model yang terakhir berhasil dicoba lebih dulu, supaya rantai tidak lambat
  // karena mencoba model yang sedang kena kuota.
  let urut = modelGemini(env);
  if (env.STATE) {
    try {
      const ok = await env.STATE.get("gemini:model:ok");
      if (ok && urut.includes(ok)) urut = [ok, ...urut.filter((m) => m !== ok)];
    } catch {}
  }
  for (const model of urut) {
    try {
      const url =
        `https://generativelanguage.googleapis.com/v1beta/models/` +
        `${encodeURIComponent(model)}:generateContent?key=${env.GEMINI_API_KEY}`;
      const res = await fetch(url, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          systemInstruction: { parts: [{ text: system }] },
          contents,
          generationConfig: { temperature: 0.7, maxOutputTokens: 900 },
        }),
      });
      if (!res.ok) {
        // 429 = kuota penuh, 403 = ditolak, 404 = model tidak ada: coba berikutnya.
        console.log("Gemini gagal", model, res.status);
        continue;
      }
      const data = await res.json();
      const teks =
        data &&
        data.candidates &&
        data.candidates[0] &&
        data.candidates[0].content &&
        data.candidates[0].content.parts &&
        data.candidates[0].content.parts.map((p) => p.text || "").join("");
      if (teks && teks.trim()) {
        if (env.STATE) {
          try {
            await env.STATE.put("gemini:model:ok", model, { expirationTtl: 600 });
          } catch {}
        }
        return teks.trim();
      }
      console.log("Gemini balasan kosong", model);
    } catch (exc) {
      console.log("Gemini error", model, String(exc));
    }
  }
  return null;
}

// --- Pilih agent ----------------------------------------------------------

function normalAlias(s) {
  return String(s || "")
    .trim()
    .toLowerCase()
    .replace(/^@/, "")
    .replace(/[:\s]+$/g, "");
}

async function bacaAlias(env) {
  const bawaan = {
    orchestrator: "Orchestrator",
    orkestrator: "Orchestrator",
    analis: "Analis",
    penulis: "Penulis",
    render: "Render",
  };
  if (!env.STATE) return bawaan;
  try {
    const raw = await env.STATE.get("grp:alias");
    if (!raw) return bawaan;
    const extra = JSON.parse(raw);
    for (const [k, v] of Object.entries(extra || {})) {
      const kata = normalAlias(k);
      const nama = NAMA_AGENT.find((a) => a.toLowerCase() === String(v || "").toLowerCase());
      if (kata && nama) bawaan[kata] = nama;
    }
  } catch {}
  return bawaan;
}

async function simpanAlias(env, alias, agent) {
  const kata = normalAlias(alias);
  const nama = NAMA_AGENT.find((a) => a.toLowerCase() === String(agent || "").toLowerCase());
  if (!kata || !nama) return { ok: false, error: "nama agent atau panggilan tidak valid" };
  if (NAMA_AGENT.map((a) => a.toLowerCase()).includes(kata) && kata !== nama.toLowerCase()) {
    // izinkan, tapi simpan saja; nama bawaan tetap ada karena bawaan dipakai dulu? tidak, extra override.
  }
  if (!/^[a-z0-9_-]{2,24}$/.test(kata)) {
    return { ok: false, error: "panggilan harus 2-24 huruf/angka, tanpa spasi" };
  }
  let extra = {};
  try {
    extra = JSON.parse((await env.STATE.get("grp:alias")) || "{}") || {};
  } catch {}
  extra[kata] = nama;
  await env.STATE.put("grp:alias", JSON.stringify(extra));
  return { ok: true, alias: kata, agent: nama };
}

async function hapusAlias(env, alias) {
  const kata = normalAlias(alias);
  if (!kata) return { ok: false, error: "panggilan kosong" };
  let extra = {};
  try {
    extra = JSON.parse((await env.STATE.get("grp:alias")) || "{}") || {};
  } catch {}
  if (!extra[kata]) return { ok: false, error: "panggilan tidak ditemukan" };
  delete extra[kata];
  await env.STATE.put("grp:alias", JSON.stringify(extra));
  return { ok: true, alias: kata };
}

async function agentDariTeks(env, teks) {
  const asli = String(teks || "");
  const t = asli.toLowerCase().replace(/^@/, "");
  const alias = await bacaAlias(env);
  // urutkan dari yang paling panjang supaya "penulis video" kalah oleh match spesifik bila ada
  const daftar = Object.entries(alias).sort((a, b) => b[0].length - a[0].length);
  for (const [kata, nama] of daftar) {
    const reColon = new RegExp(`^${kata.replace(/[.*+?^${}()|[\\]\\\\]/g, "\\$&")}\\s*:`);
    const reWord = new RegExp(`^${kata.replace(/[.*+?^${}()|[\\]\\\\]/g, "\\$&")}\\b`);
    if (reColon.test(t)) {
      const sisa = asli.replace(/^@/, "");
      return { agent: nama, teks: sisa.slice(sisa.indexOf(":") + 1).trim(), eksplisit: true };
    }
    if (reWord.test(t)) {
      return { agent: nama, teks: asli.replace(/^@/, "").trim(), eksplisit: true };
    }
  }
  if (/\b(topik apa|ide|riset|tren|viral|bagus minggu|penonton)\b/.test(t)) return { agent: "Analis", teks: asli, eksplisit: false };
  if (/\b(naskah|skrip|script|caption|judul|tuliskan)\b/.test(t)) return { agent: "Penulis", teks: asli, eksplisit: false };
  if (/\b(klip|render|video jadi|wan|kaggle)\b/.test(t)) return { agent: "Render", teks: asli, eksplisit: false };
  return { agent: "Orchestrator", teks: asli, eksplisit: false };
}

async function agentDariTopic(env, threadId) {
  if (!env.STATE || !threadId) return null;
  try {
    const nama = await env.STATE.get(`topic:${threadId}`);
    if (nama && NAMA_AGENT.includes(nama)) return nama;
  } catch {
    // abaikan, jatuh ke tebakan dari teks
  }
  return null;
}

async function catatTopic(env, threadId, namaTopic, chatId = null) {
  if (!env.STATE || !threadId) return;
  const cocok = NAMA_AGENT.find((a) => a.toLowerCase() === String(namaTopic || "").trim().toLowerCase());
  if (!cocok) return;
  try {
    await env.STATE.put(`topic:${threadId}`, cocok);
    if (chatId) await env.STATE.put(`grp:${chatId}:topic:${cocok}`, String(threadId));
  } catch (exc) {
    console.log("Gagal mencatat topic:", String(exc));
  }
}

/** Thread id topic milik satu agent di satu grup, bila sudah tercatat. */
async function threadAgent(env, chatId, agent) {
  if (!env.STATE) return null;
  try {
    const v = await env.STATE.get(`grp:${chatId}:topic:${agent}`);
    const n = parseInt(v, 10);
    if (!Number.isNaN(n)) return n;
  } catch {}
  try {
    const daftar = await env.STATE.list({ prefix: "topic:", limit: 100 });
    for (const key of daftar.keys) {
      const val = await env.STATE.get(key.name);
      if (val === agent) {
        const n = parseInt(key.name.slice("topic:".length), 10);
        if (!Number.isNaN(n)) return n;
      }
    }
  } catch {}
  return null;
}

/**
 * Teks perkenalan satu agent, ditulis Gemini. Wajib pendek: maks 3 baris.
 * Bila otak penuh, pakai cadangan singkat dari INTRO.
 */
async function teksPerkenalan(env, agent) {
  const prompt =
    `Tulis perkenalan dirimu sebagai ${agent} di grup Telegram Studio Konten. ` +
    "Paling banyak 3 baris, lebih baik 1 sampai 2 baris. Tanpa jargon, " +
    "bahasa Indonesia santai seperti bicara ke teman. Isi wajib: sapaan " +
    "dengan namamu, satu kalimat tugasmu, dan contoh cara memanggilmu. " +
    `Bentuknya persis seperti ini: Halo, aku ${agent}. <satu kalimat tugas>. ` +
    `Panggil aku: '${agent.toLowerCase()}: <contoh perintah nyata>'. ` +
    "Tanpa judul, tanpa daftar, tanpa tanda pagar.";
  const jawab = await tanyaGemini(env, agent, prompt);
  let teks = jawab ? String(jawab).trim() : "";
  if (teks) {
    teks = teks
      .replace(/^(Orchestrator|Analis|Penulis|Render)\s*:\s*/i, "")
      .replace(/```[a-z]*|```/gi, "")
      .trim();
    const baris = teks.split(/\n+/).map((s) => s.trim()).filter(Boolean).slice(0, 3);
    teks = baris.join("\n");
    if (teks) return teks;
  }
  const f = INTRO[agent];
  return `Halo, aku ${agent}. ${f.singkat} Panggil aku: '${f.contoh}'.`;
}

/** Kirim satu perkenalan per agent, masing-masing ke topic miliknya. */
async function kirimPerkenalan(env, chatId, threadDefault, sumber = "perkenalan") {
  const hasil = [];
  for (const agent of NAMA_AGENT) {
    const teks = await teksPerkenalan(env, agent);
    const threadTujuan = (await threadAgent(env, chatId, agent)) || threadDefault || null;
    const entri = {
      jalur: "grup",
      chat_id: chatId,
      thread_id: threadTujuan,
      dari: "bot",
      text_in: sumber === "bootstrap" ? "/perkenalan (otomatis)" : "/perkenalan",
      agent,
      text_out: "",
    };
    const resp = await balasAgent(env, chatId, threadTujuan, agent, teks, entri);
    entri.topik_tujuan = threadTujuan;
    await catatLog(env, entri);
    console.log("PERKENALAN", agent, "thread", threadTujuan, "ok", Boolean(resp && resp.ok));
    hasil.push({
      agent,
      thread_id: threadTujuan,
      ok: Boolean(resp && resp.ok),
      message_id: (resp && resp.result && resp.result.message_id) || null,
      text: entri.text_out,
    });
  }
  return hasil;
}

/** Perkenalan otomatis sekali per grup, saat bot pertama masuk. */
async function bootstrapGrup(env, chatId, threadId) {
  if (!chatId) return null;
  const key = `grp:bootstrap:${chatId}`;
  if (env.STATE) {
    try {
      if (await env.STATE.get(key)) {
        console.log("Perkenalan otomatis sudah pernah jalan untuk grup", chatId);
        return null;
      }
    } catch {}
  }
  const hasil = await kirimPerkenalan(env, chatId, threadId, "bootstrap");
  if (env.STATE) {
    try {
      await env.STATE.put(
        key,
        JSON.stringify({
          waktu: new Date().toISOString(),
          hasil: hasil.map((h) => ({
            agent: h.agent,
            thread_id: h.thread_id,
            message_id: h.message_id,
          })),
        }),
      );
    } catch (exc) {
      console.log("Gagal mencatat bootstrap grup:", String(exc));
    }
  }
  return hasil;
}

// --- Perintah nyata (status / setuju / buat klip) -------------------------

function cariJobId(teks, jobs) {
  const m = String(teks || "").match(/\b\d{4}-\d{2}-\d{2}-[a-z0-9]+\b/i);
  if (m) return m[0];
  const menunggu = jobs.find((j) => j.status === "menunggu");
  if (menunggu) return menunggu.job_id;
  if (jobs.length) return jobs[0].job_id;
  return null;
}

async function aksiStatus(env) {
  const baris = ["Status Studio Konten Otomatis", ""];
  const runs = await tigaRunTerakhir(env);
  if (runs === null) {
    baris.push("GitHub tidak bisa dibaca. Cek secret GITHUB_TOKEN di worker.");
  } else if (runs.length === 0) {
    baris.push("Belum ada run produksi.");
  } else {
    baris.push("3 run produksi terakhir:");
    for (const run of runs) {
      const hasil = run.conclusion || run.status;
      baris.push(`- #${run.number} | ${hasil} | ${run.waktu}`);
    }
  }
  const jobs = await statusJob(env);
  if (jobs.length) {
    baris.push("", "Keputusan terakhir:");
    for (const job of jobs.slice(0, 5)) {
      baris.push(`- ${job.job_id} | ${job.status} | ${job.oleh}`);
    }
  }
  return baris.join("\n");
}

async function jobTerakhirRepo(env) {
  const res = await github(env, `/repos/${REPO}/contents/jobs`);
  if (!res.ok || !Array.isArray(res.data)) return null;
  const nama = res.data
    .filter((x) => x && x.type === "dir")
    .map((x) => x.name)
    .sort();
  return nama.length ? nama[nama.length - 1] : null;
}

/** Job terakhir: dari KV dulu, lalu folder jobs/ di repo. */
async function jobTerakhir(env) {
  const jobs = await statusJob(env);
  if (jobs.length) return jobs[0].job_id;
  return jobTerakhirRepo(env);
}

async function jobAda(env, jobId) {
  const res = await github(env, `/repos/${REPO}/contents/jobs/${jobId}/job.json`);
  return Boolean(res.ok);
}

/** Buat klip: dispatch `buat-klip` dengan mode. Render tidak jalan sendiri. */
async function aksiBuatKlip(env, jobId, mode, by) {
  const job = jobId || (await jobTerakhir(env));
  const cepat = mode === "kualitas" ? "kualitas" : "cepat";
  if (!job) {
    return "Belum ada rencana. Tunggu rencana pagi.";
  }
  if (!(await jobAda(env, job))) {
    return `Job ${job} tidak ada. Cek /status atau tunggu rencana pagi.`;
  }
  const hasil = await picuProduksi(env, job, "buat-klip", cepat);
  if (!hasil.ok) {
    await simpanStatus(env, job, "gagal_memicu", by, `GitHub: ${hasil.status} ${hasil.error}`);
    return `Gagal memicu klip ${job}. GitHub: ${hasil.status || "-"} ${hasil.error}. Cek secret GITHUB_TOKEN.`;
  }
  await simpanStatus(env, job, "klip_diproses", by, `repository_dispatch buat-klip mode ${cepat}`);
  return `Render: mulai membuat klip, mode ${cepat}.\nJob: ${job}\nKlip dibuat di Kaggle, lalu video dirender. GPU baru dipakai sekali di sini.`;
}

async function aksiKirimJob(env, teks, tipe, by) {
  let jobs = await statusJob(env);
  if (!jobs.length) {
    const dariRepo = await jobTerakhirRepo(env);
    if (dariRepo) jobs = [{ job_id: dariRepo, status: "rencana" }];
  }
  const jobId = cariJobId(teks, jobs);
  if (!jobId) {
    return (
      `Belum ada job yang dikenal. Sebut job_id-nya, contoh: ` +
      `"${tipe === "setuju" ? "setuju" : "buat klip"} 2026-12-09-abc123".`
    );
  }
  const mode = tipe === "buat-klip" ? "cepat" : "";
  const hasil = await picuProduksi(env, jobId, tipe, mode);
  if (hasil.ok) {
    await simpanStatus(env, jobId, "diproses", by, `repository_dispatch ${tipe} dikirim`);
    return (
      `Siap. Job ${jobId} dikirim ke GitHub Actions (peristiwa ${tipe}, format both` +
      `${mode ? `, mode ${mode}` : ""}). ` +
      "Render jalan di cloud, laptop boleh mati. Video dikirim bot setelah selesai."
    );
  }
  await simpanStatus(env, jobId, "gagal_memicu", by, `GitHub: ${hasil.status} ${hasil.error}`);
  return `Gagal memicu job ${jobId}. GitHub menjawab: ${hasil.status || "-"} ${hasil.error}. Cek secret GITHUB_TOKEN di worker.`;
}

/** Deteksi perintah nyata. Mengembalikan {agent, teks} atau null. */
async function perintahNyata(env, teks, by) {
  const t = String(teks || "").trim();
  const rendah = t.toLowerCase();
  if (/^\/?status\b/.test(rendah) || /\bstatus\b/.test(rendah)) {
    return { agent: "Orchestrator", teks: await aksiStatus(env) };
  }
  if (/^\/?setuju\b/.test(rendah) || /^setuju\b/.test(rendah)) {
    return { agent: "Render", teks: await aksiKirimJob(env, t, "setuju", by) };
  }
  if (/buat\s+klip/.test(rendah)) {
    return { agent: "Render", teks: await aksiKirimJob(env, t, "buat-klip", by) };
  }
  const mKlip = t.match(/^\/klip(?:@\w+)?\s*(\S+)?\s*(kualitas|cepat)?\s*$/i);
  if (mKlip) {
    return {
      agent: "Render",
      teks: await aksiBuatKlip(env, mKlip[1] || "", mKlip[2] || "cepat", by),
    };
  }
  return null;
}

// --- Rantai obrolan antar agent -------------------------------------------
// Perintah tanpa awalan agent (atau ke Orchestrator) menjalankan rantai:
// rencana -> Analis -> Penulis -> penutup. Render TIDAK jalan otomatis.

const LANGKAH_RANTAI = ["rencana", "analis", "penulis", "tutup"];
const BATAS_RANTAI_MS = 30000;

function kunciRantai(chatId, threadId) {
  return `chain:${chatId}:${threadId || 0}`;
}

function kunciLockRantai(chatId, threadId) {
  return `chain:lock:${chatId}:${threadId || 0}`;
}

async function bacaRantai(env, chatId, threadId) {
  if (!env.STATE) return null;
  try {
    return await env.STATE.get(kunciRantai(chatId, threadId), "json");
  } catch {
    return null;
  }
}

async function simpanRantai(env, chatId, threadId, state) {
  if (!env.STATE) return;
  try {
    await env.STATE.put(kunciRantai(chatId, threadId), JSON.stringify(state), {
      expirationTtl: 24 * 60 * 60,
    });
  } catch (exc) {
    console.log("Gagal simpan rantai:", String(exc));
  }
}

/** Satu pesan langkah rantai: dikirim ke topic agent itu bila sudah dipetakan. */
async function kirimLangkah(env, chatId, threadId, agent, isi, perintah, langkah, keyboard = null) {
  // /stop bisa datang kapan saja: jangan kirim apa pun sesudahnya.
  const state = await bacaRantai(env, chatId, threadId);
  if (state && state.status === "stop") {
    console.log("Rantai stop, pesan dibatalkan", langkah);
    return null;
  }
  const tujuan = (await threadAgent(env, chatId, agent)) || threadId;
  const entri = {
    jalur: "grup",
    chat_id: chatId,
    thread_id: tujuan,
    dari: "rantai",
    text_in: potong(perintah, 200),
    agent,
    langkah,
    text_out: "",
  };
  await balasAgent(env, chatId, tujuan, agent, isi, entri, keyboard);
  await catatLog(env, entri);
  return tujuan;
}

/** Jalankan langkah rantai yang belum selesai. Berhenti bila /stop atau waktu habis. */
async function jalanRantai(env, chatId, threadId, perintah) {
  const mulai = Date.now();
  let state = await bacaRantai(env, chatId, threadId);
  if (!state) return;
  const bahan = state.bahan || {};

  for (const langkah of LANGKAH_RANTAI) {
    state = await bacaRantai(env, chatId, threadId);
    if (!state || state.status !== "jalan") {
      console.log("Rantai berhenti sebelum langkah", langkah, state && state.status);
      return;
    }
    if ((state.selesai || []).includes(langkah)) continue;

    if (Date.now() - mulai > BATAS_RANTAI_MS - 2000) {
      await kirimLangkah(
        env, chatId, threadId, "Orchestrator",
        "lanjut nanti, ketik 'lanjut'", perintah, "jeda",
      );
      state.status = "jeda";
      state.bahan = bahan;
      await simpanRantai(env, chatId, threadId, state);
      return;
    }

    let teks = "";
    let agent = "Orchestrator";

    if (langkah === "rencana") {
      const jawab = await tanyaGemini(
        env,
        "Orchestrator",
        `Perintah Farhan: ${perintah}\n\n` +
          "Tulis rencana kerja 3-5 baris untuk tim (Analis, Penulis, Render). " +
          "Sebut urutannya, jangan tanya balik, jangan render.",
      );
      if (!jawab) {
        await kirimLangkah(env, chatId, threadId, "Orchestrator", "otak sedang penuh, coba lagi nanti. Ketik lanjut.", perintah, "gagal");
        state.status = "jeda";
        await simpanRantai(env, chatId, threadId, state);
        return;
      }
      teks = jawab;
      bahan.rencana = teks;
    } else if (langkah === "analis") {
      agent = "Analis";
      const jawab = await tanyaGemini(
        env,
        "Analis",
        `Perintah Farhan: ${perintah}\n\nRencana Orchestrator:\n${bahan.rencana || "-"}\n\n` +
          "Beri 1 topik terbaik untuk perintah ini, lengkap dengan alasan, gerbang, dan hook.",
      );
      if (!jawab) {
        await kirimLangkah(env, chatId, threadId, "Analis", "otak sedang penuh, coba lagi nanti. Ketik lanjut.", perintah, "gagal");
        state.status = "jeda";
        await simpanRantai(env, chatId, threadId, state);
        return;
      }
      teks = jawab;
      bahan.analis = teks;
    } else if (langkah === "penulis") {
      agent = "Penulis";
      const jawab = await tanyaGemini(
        env,
        "Penulis",
        `Perintah Farhan: ${perintah}\n\nTopik dari Analis:\n${bahan.analis || "-"}\n\n` +
          "Tulis naskah 3 scene sesuai aturanmu: tiap scene satu kalimat narasi + satu prompt visual yang cocok.",
      );
      if (!jawab) {
        await kirimLangkah(env, chatId, threadId, "Penulis", "otak sedang penuh, coba lagi nanti. Ketik lanjut.", perintah, "gagal");
        state.status = "jeda";
        await simpanRantai(env, chatId, threadId, state);
        return;
      }
      teks = jawab;
      bahan.penulis = teks;
    } else {
      teks = `Bahan siap. Tulis: buat klip.\nTopik: ${satuBaris(bahan.analis || perintah, 160)}\nRender tidak jalan otomatis karena GPU mahal.`;
      bahan.tutup = teks;
    }

    // /stop bisa datang saat model sedang bekerja: periksa lagi sebelum kirim.
    const cek = await bacaRantai(env, chatId, threadId);
    if (!cek || cek.status !== "jalan") {
      console.log("Rantai dibatalkan sebelum kirim", langkah);
      return;
    }

    await kirimLangkah(
      env, chatId, threadId, agent, teks, perintah, langkah,
      langkah === "tutup" ? tombolJob("") : null,
    );

    state = cek;
    state.selesai = [...(state.selesai || []), langkah];
    state.bahan = bahan;
    await simpanRantai(env, chatId, threadId, state);
  }

  state.status = "selesai";
  state.bahan = bahan;
  await simpanRantai(env, chatId, threadId, state);
  if (env.STATE) {
    try {
      await env.STATE.delete(kunciLockRantai(chatId, threadId));
    } catch {}
  }
}

/** Mulai rantai baru. Kembalikan true bila perintah ditangani (termasuk saat ditolak). */
async function mulaiRantai(env, ctx, chatId, threadId, perintah) {
  if (!env.STATE) return false;
  const lama = await bacaRantai(env, chatId, threadId);
  if (lama && lama.status === "jalan") {
    console.log("Rantai masih jalan, perintah kedua diabaikan");
    return true;
  }
  const lockKey = kunciLockRantai(chatId, threadId);
  try {
    if (await env.STATE.get(lockKey)) {
      console.log("Lock rantai aktif, perintah kedua diabaikan");
      return true;
    }
    await env.STATE.put(lockKey, String(Date.now()), { expirationTtl: 60 });
  } catch (exc) {
    console.log("Gagal pasang lock rantai:", String(exc));
  }
  const state = {
    status: "jalan",
    perintah,
    selesai: [],
    bahan: {},
    mulai: new Date().toISOString(),
  };
  console.log("RANTAI_MULAI", kunciRantai(chatId, threadId), perintah.slice(0, 60));
  await simpanRantai(env, chatId, threadId, state);
  const tugas = jalanRantai(env, chatId, threadId, perintah);
  if (ctx && typeof ctx.waitUntil === "function") {
    ctx.waitUntil(tugas);
  } else {
    await tugas;
  }
  return true;
}

// --- update dari Telegram -------------------------------------------------

async function handleWebhook(request, env, jalur, ctx) {
  const secret = request.headers.get("X-Telegram-Bot-Api-Secret-Token") || "";
  if (!env.TELEGRAM_SECRET || !safeEqual(secret, env.TELEGRAM_SECRET)) {
    return json({ ok: false, error: "unauthorized" }, 401);
  }

  let update;
  try {
    update = await request.json();
  } catch {
    return json({ ok: false, error: "bad json" }, 400);
  }

  // Daftarkan menu perintah sekali saja (ditandai KV cmd:set).
  if (ctx && typeof ctx.waitUntil === "function") ctx.waitUntil(pastikanPerintah(env));
  else await pastikanPerintah(env);

  const callback = update.callback_query;
  const message = update.message || update.edited_message;
  const pemilik = String(env.TELEGRAM_CHAT_ID || "");
  const sumber = callback || message;
  const chat = (sumber && sumber.message && sumber.message.chat) || (message && message.chat) || null;
  const chatId = chat ? String(chat.id) : "";
  const tipeChat = chat ? String(chat.type || "") : "";
  const adalahGrup = tipeChat === "group" || tipeChat === "supergroup";
  const threadId =
    (message && (message.message_thread_id || null)) ||
    (callback && callback.message && callback.message.message_thread_id) ||
    null;
  const pengirimId = String(
    (callback && callback.from && callback.from.id) || (message && message.from && message.from.id) || "",
  );

  // Di grup, hanya pemilik (TELEGRAM_CHAT_ID) yang boleh memerintah bot.
  // Di chat pribadi, perilaku lama: hanya chat pemilik yang dilayani.
  if (pemilik) {
    if (adalahGrup) {
      if (pengirimId && pengirimId !== pemilik) {
        console.log("Abaikan pesan grup dari bukan pemilik");
        return json({ ok: true, ignored: "bukan pemilik" });
      }
    } else if (chatId && chatId !== pemilik) {
      console.log("Abaikan update dari chat lain");
      return json({ ok: true, ignored: "chat lain" });
  }
  }

  try {
    // Pelajari nama topic forum bila Telegram mengirimnya.
    if (message && message.forum_topic_created && message.forum_topic_created.name) {
      await catatTopic(env, threadId, message.forum_topic_created.name, chatId);
    } else if (message && message.reply_to_message && message.reply_to_message.forum_topic_created) {
      await catatTopic(
        env,
        threadId,
        message.reply_to_message.forum_topic_created.name,
        chatId,
      );
    }

    // Bot baru masuk grup: perkenalkan diri sekali, satu pesan per topic.
    const anggotaBaru = (message && message.new_chat_members) || [];
    const idBot = String(env.TELEGRAM_BOT_TOKEN || "").split(":")[0];
    const botMasuk = anggotaBaru.some(
      (m) => m && (m.is_bot || (idBot && String(m.id) === idBot)),
    );
    if (botMasuk && adalahGrup) {
      await bootstrapGrup(env, chatId, threadId);
      return json({ ok: true });
    }

    if (callback) {
      await onCallback(env, callback, chatId || pemilik, threadId);
    } else if (message) {
      if (adalahGrup) {
        await onMessageGrup(env, message, chatId, ctx);
      } else {
        await onMessage(env, message, chatId || pemilik);
      }
    }
  } catch (exc) {
    console.log("Update gagal diproses:", String(exc));
  }
  return json({ ok: true });
}

const LABEL = {
  setuju: "Disetujui",
  tunda: "Ditunda",
  tolak: "Ditolak",
};

async function onCallback(env, callback, chatId, threadId = null) {
  const data = String(callback.data || "");
  const by = (callback.from && (callback.from.username || callback.from.first_name)) || "Farhan";
  const message = callback.message || {};
  const pesanId = message.message_id;
  const pakaiCaption = Boolean(message.video || message.document || message.caption !== undefined);

  // Tombol "Buat klip": dispatch buat-klip dengan mode, lalu balas singkat.
  if (data.startsWith("buat-klip:")) {
    const bagian = data.split(":");
    const jobId = bagian[1] || "";
    const mode = bagian[2] === "kualitas" ? "kualitas" : "cepat";
    await jawabTombol(env, callback.id, `Mulai buat klip (${mode})`);
    const pesan = await aksiBuatKlip(env, jobId, mode, by);
    const singkat = pesan.startsWith("Render: mulai membuat klip")
      ? `Render: mulai membuat klip, mode ${mode}.`
      : pesan;
    await kirim(env, chatId, singkat, threadId);
    await ubahPesan(
      env,
      chatId,
      pesanId,
      `${message.text || message.caption || "Rencana"}\n\nBuat klip diminta: mode ${mode}.`,
      pakaiCaption,
    );
    await catatLog(env, {
      jalur: chatId === String(env.TELEGRAM_CHAT_ID) ? "pribadi" : "grup",
      chat_id: chatId,
      thread_id: threadId,
      dari: by,
      text_in: `tombol:buat-klip ${jobId || "(terakhir)"} ${mode}`,
      agent: "Render",
      text_out: singkat,
    });
    return;
  }

  // Nilai video: satu klip hanya boleh dinilai sekali.
  if (data.startsWith("nilai:")) {
    const [, nilai, jobId] = data.split(":");
    if (!jobId || !["bagus", "kurang"].includes(nilai)) {
      await jawabTombol(env, callback.id, "Nilai tidak dikenal");
      return;
    }
    const kunciNilai = `nilai:${jobId}`;
    let sudah = null;
    if (env.STATE) {
      try {
        sudah = await env.STATE.get(kunciNilai);
      } catch {}
    }
    if (sudah) {
      await jawabTombol(env, callback.id, "Video ini sudah dinilai");
      return;
    }
    const catatan = `video ${jobId}, dinilai ${nilai} oleh ${by} pada ${jamSingkat()}`;
    await tambahMemori(env, "shared", "shared", catatan);
    if (env.STATE) {
      try {
        await env.STATE.put(kunciNilai, JSON.stringify({ nilai, oleh: by, waktu: new Date().toISOString() }));
      } catch {}
    }
    await jawabTombol(env, callback.id, `Tercatat: ${nilai}`);
    await ubahPesan(
      env,
      chatId,
      pesanId,
      `${message.text || message.caption || "Video"}\n\nDinilai: ${nilai}. Catatan disimpan ke memori proyek.`,
      pakaiCaption,
    );
    return;
  }

  const [aksi, jobId] = data.split(":");
  if (!jobId || !["setuju", "tunda", "tolak"].includes(aksi)) {
    await jawabTombol(env, callback.id, "Tombol tidak dikenal");
    return;
  }

  if (aksi === "setuju") {
    await jawabTombol(env, callback.id, "Diproses");
    const hasil = await picuProduksi(env, jobId);
    if (hasil.ok) {
      await simpanStatus(env, jobId, "diproses", by, "repository_dispatch setuju dikirim");
      await ubahPesan(
        env,
        chatId,
        pesanId,
        `Diproses: ${jobId}\n` +
          "Render dimulai di GitHub Actions, format both (9:16 dan 16:9).\n" +
          `Oleh: ${by}\n` +
          `Waktu: ${waktu()}\n` +
          "Video akan dikirim bot setelah render selesai.",
        pakaiCaption,
      );
      return;
    }
    console.log("Dispatch gagal:", hasil.status, hasil.error);
    await simpanStatus(env, jobId, "gagal_memicu", by, `GitHub: ${hasil.status} ${hasil.error}`);
    await ubahPesan(
      env,
      chatId,
      pesanId,
      `Gagal memicu render: ${jobId}\n` +
        `GitHub menjawab: ${hasil.status || "-"} ${hasil.error}\n` +
        "Cek secret GITHUB_TOKEN di worker.\n" +
        `Oleh: ${by} pada ${waktu()}`,
      pakaiCaption,
    );
    return;
  }

  const status = aksi === "tunda" ? "ditunda" : "ditolak";
  const catatan =
    aksi === "tunda"
      ? "Job ditunda. Tidak ada render. Kirim ulang preview bila siap."
      : "Job ditolak. Tidak ada render.";
  await simpanStatus(env, jobId, status, by, catatan);
  await jawabTombol(env, callback.id, LABEL[aksi]);
  await ubahPesan(
    env,
    chatId,
    pesanId,
    `${LABEL[aksi]}: ${jobId}\n${catatan}\nOleh: ${by}\nWaktu: ${waktu()}`,
    pakaiCaption,
  );
}

const BANTUAN = [
  "Bot Studio Konten Otomatis",
  "",
  "Perintah:",
  "/status - 3 run produksi terakhir dan status job",
  "/batal - batalkan job yang masih menunggu keputusan",
  "/help - tampilkan bantuan ini",
  "/lupakan - hapus ingatan percakapan, mulai dari awal",
  "/ingat <teks> - simpan catatan ke memori agent (pakai 'user' di depan untuk catatan tentang Farhan)",
  "/memori <agent> - lihat memori agent",
  "/lupamemori <agent> - hapus memori agent",
  "/skill - daftar aturan kerja agent (lengkap: /skill penulis)",
  "/peringatan - catatan penting dan penolakan terakhir",
  "",
  "Tombol Setuju memicu render di GitHub Actions, jadi laptop boleh mati.",
].join("\n");

const BANTUAN_GRUP = [
  "Agent di grup ini:",
  "- Orchestrator: pecah perintah jadi tugas. Contoh: '@orchestrator buatkan episode besok'",
  "- Analis: cari ide topik. Contoh: '@analis topik apa yang bagus minggu ini'",
  "- Penulis: tulis naskah. Contoh: '@penulis buatkan naskah soal baterai ponsel'",
  "- Render: buat klip dan render. Contoh: '@render buat klip'",
  "Perintah lain: status, setuju, /perkenalan. Bisa pakai @nama atau nama:",
  "Ganti nama panggilanmu sendiri: /alias riset = analis  (lihat: /panggilan, hapus: /hapusalias riset)",
  "Pasang agent ke topic ini: /pakai analis (atau Orchestrator/Penulis/Render)",
  "Hapus ingatan percakapan di topic ini: /lupakan",
  "Lihat aturan kerja agent: /skill (daftar semua) atau /skill penulis (isi lengkap)",
  "Memori: /ingat <teks> (tambah 'user' untuk catatan tentang Farhan), /memori penulis, /lupamemori penulis",
  "Buat klip: tombol 'Buat klip' di rencana, atau /klip <job_id> (tambah 'kualitas' untuk mode lambat)",
  "Rantai agent jalan otomatis: tulis perintah tanpa awalan. Stop: /stop. Lanjut: lanjut",
].join("\n");

/** Chat pribadi: perilaku lama persis, plus teks bebas dijawab agent. */
async function onMessage(env, message, chatId) {
  const teks = String(message.text || "").trim();
  if (!teks) return;
  const by = (message.from && (message.from.username || message.from.first_name)) || "Farhan";
  if (!teks.startsWith("/")) {
    // Teks bebas di chat pribadi: jawab sebagai agent (tetap diawali nama agent).
    const entri = {
      jalur: "pribadi",
      chat_id: chatId,
      thread_id: null,
      dari: by,
      text_in: potong(teks, 500),
      agent: "Orchestrator",
      text_out: "",
    };
    const nyata = await perintahNyata(env, teks, by);
    if (nyata) {
      await balasAgent(env, chatId, null, nyata.agent, nyata.teks, entri);
      await simpanKonteks(env, chatId, null, [
        { role: "user", text: teks.slice(0, 500) },
        { role: "model", text: String(nyata.teks).slice(0, 800) },
      ]);
      await catatMemoriOtomatis(env, chatId, null, nyata.agent, teks, nyata.teks);
      await catatLog(env, entri);
      return;
    }
    const { agent, teks: t } = await agentDariTeks(env, teks);
    await jawabDenganOtak(env, chatId, null, agent, t, entri, teks);
    return;
  }
  const perintah = teks.split(/\s+/)[0].split("@")[0].toLowerCase();

  if (perintah === "/status") {
    await kirim(env, chatId, await aksiStatus(env));
    return;
  }

  if (perintah === "/batal") {
    const jobs = await statusJob(env);
    const menunggu = jobs.find((job) => job.status === "menunggu");
    if (!menunggu) {
      await kirim(env, chatId, "Tidak ada job yang menunggu keputusan.");
      return;
    }
    await simpanStatus(env, menunggu.job_id, "dibatalkan", "Farhan", "dibatalkan lewat /batal");
    await kirim(env, chatId, `Dibatalkan: ${menunggu.job_id}\nTidak ada render yang dimulai.`);
    return;
  }

  if (perintah === "/help" || perintah === "/start" || perintah === "/bantu") {
    await kirim(env, chatId, BANTUAN);
    return;
  }

  if (perintah === "/lupakan" || perintah === "/reset") {
    await hapusKonteks(env, chatId, null);
    await kirim(env, chatId, "Ingatan percakapan sudah dihapus. Mulai dari awal.");
    return;
  }

  // Perintah lain (/pakai, /alias, /panggilan, /perkenalan) tetap dilayani
  // lewat jalur grup, walau diketik di chat pribadi.
  await onMessageGrup(env, message, chatId, null);
}

/** Grup + Topics: router agent. Semua balasan diawali nama agent. */
async function onMessageGrup(env, message, chatId, ctx = null) {
  const teks = String(message.text || "").trim();
  if (!teks) return;
  const threadId = message.message_thread_id || null;
  const by = (message.from && (message.from.username || message.from.first_name)) || "Farhan";
  const entri = {
    jalur: "grup",
    chat_id: chatId,
    thread_id: threadId,
    dari: by,
    text_in: potong(teks, 500),
    agent: "Orchestrator",
    text_out: "",
  };

  if (/^\/(help|start|bantu)\b/i.test(teks)) {
    await balasAgent(env, chatId, threadId, "Orchestrator", BANTUAN_GRUP, entri);
    await catatLog(env, entri);
    return;
  }

  if (/^\/perkenalan\b/i.test(teks)) {
    // Tepat 4 pesan: satu per agent, ke topic masing-masing.
    await kirimPerkenalan(env, chatId, threadId, "perkenalan");
    return;
  }

  // --- Memori jangka panjang ----------------------------------------------
  // /ingat <teks>        simpan ke memori kerja agent di topic ini
  // /ingat user <teks>   simpan ke memori tentang Farhan
  const mIngat = teks.match(/^\/ingat\s+(.+)$/is);
  if (mIngat) {
    const isi = mIngat[1].trim();
    const agentTopic = (await agentDariTopic(env, threadId)) || "Orchestrator";
    const keUser = /^user\s+/i.test(isi);
    const isiBersih = keUser ? isi.replace(/^user\s+/i, "").trim() : isi;
    const baris = `${jamSingkat()} ${satuBaris(isiBersih, 200)}`;
    const hasil = await tambahMemori(env, agentTopic, keUser ? "user" : "work", baris);
    const sisa = batasMem(keUser ? "user" : "work") - [...hasil].length;
    await balasAgent(
      env,
      chatId,
      threadId,
      agentTopic,
      `Diingat oleh ${agentTopic}: ${satuBaris(isiBersih, 120)}\nSisa ruang memori: ${sisa} karakter.`,
      entri,
    );
    await catatLog(env, entri);
    return;
  }

  // /memori penulis  -> isi memori agent itu, maksimal 15 baris
  const mMemori = teks.match(/^\/memori\s+(@?\S+)\s*$/i);
  if (mMemori) {
    const nama = NAMA_AGENT.find((a) => a.toLowerCase() === normalAlias(mMemori[1]));
    if (!nama) {
      await balasAgent(env, chatId, threadId, "Orchestrator", "Pilih agent: Orchestrator, Analis, Penulis, atau Render.\nContoh: /memori penulis", entri);
      await catatLog(env, entri);
      return;
    }
    const mem = await bacaMemori(env, nama);
    const baris = [];
    if (mem.user) baris.push("Tentang Farhan:", mem.user);
    if (mem.work) baris.push("Catatan kerja:", mem.work);
    if (mem.shared) baris.push("Proyek:", mem.shared);
    const tampil = baris.slice(0, 15);
    const isi = tampil.length
      ? `Memori ${nama} (${[...(mem.user + mem.work + mem.shared)].length} karakter):\n${tampil.join("\n")}`
      : `Memori ${nama} masih kosong. Isi dengan: /ingat <teks>`;
    await balasAgent(env, chatId, threadId, nama, isi, entri);
    await catatLog(env, entri);
    return;
  }

  // /lupamemori penulis  -> hapus memori agent itu
  const mLupaMem = teks.match(/^\/lupamemori\s+(@?\S+)\s*$/i);
  if (mLupaMem) {
    const nama = NAMA_AGENT.find((a) => a.toLowerCase() === normalAlias(mLupaMem[1]));
    if (!nama) {
      await balasAgent(env, chatId, threadId, "Orchestrator", "Pilih agent: Orchestrator, Analis, Penulis, atau Render.\nContoh: /lupamemori penulis", entri);
      await catatLog(env, entri);
      return;
    }
    try {
      if (env.STATE) {
        await env.STATE.delete(kunciMem(nama, "user"));
        await env.STATE.delete(kunciMem(nama, "work"));
      }
    } catch (exc) {
      console.log("Gagal hapus memori:", String(exc));
    }
    await balasAgent(env, chatId, threadId, nama, `Memori ${nama} (tentang Farhan dan catatan kerja) sudah dihapus.`, entri);
    await catatLog(env, entri);
    return;
  }

  // --- Perhatian: catatan penting dan penolakan terakhir -------------------
  if (/^\/peringatan(?:@\w+)?\s*$/i.test(teks)) {
    let isi = "";
    try {
      if (env.STATE) isi = (await env.STATE.get("mem:shared")) || "";
    } catch {}
    const baris = isi.split("\n").filter((s) => s.trim()).slice(-8);
    const pesan = baris.length
      ? `Peringatan terakhir:\n${baris.join("\n")}`
      : "Belum ada peringatan tercatat.";
    await balasAgent(env, chatId, threadId, "Orchestrator", pesan, entri);
    await catatLog(env, entri);
    return;
  }

  // --- Tampilkan aturan kerja agent ---------------------------------------
  // /skill              -> daftar 4 agent + status di KV + panjang isi
  // /skill penulis      -> isi lengkap (maksimal 3 pesan bila panjang)
  // /skill@Kuahcilok_bot penulis -> bentuk yang sama
  const mSkill = teks.match(/^\/skill(?:@\w+)?(?:\s+(@?\S+))?\s*$/i);
  if (mSkill) {
    const diminta = mSkill[1] || "";
    if (!diminta) {
      const baris = ["Aturan kerja agent:"];
      for (const namaAgent of NAMA_AGENT) {
        const isiAgent = await bacaSkill(env, namaAgent);
        if (!isiAgent) baris.push(`- ${namaAgent} — belum diunggah`);
        else {
          baris.push(`- ${namaAgent} — ada, ${isiAgent.length} karakter — "${barisIsiSkill(isiAgent)}"`);
        }
      }
      baris.push("", "Lihat lengkap: /skill penulis");
      await balasAgent(env, chatId, threadId, "Orchestrator", baris.join("\n"), entri);
      await catatLog(env, entri);
      return;
    }
    const nama = NAMA_AGENT.find((a) => a.toLowerCase() === normalAlias(diminta));
    if (!nama) {
      await balasAgent(env, chatId, threadId, "Orchestrator", "Pilih agent: Orchestrator, Analis, Penulis, atau Render.\nContoh: /skill penulis", entri);
      await catatLog(env, entri);
      return;
    }
    const isi = await bacaSkill(env, nama);
    if (!isi) {
      await balasAgent(env, chatId, threadId, nama, `Aturan ${nama} belum diunggah. Jalankan worker/scripts/upload-skills.mjs.`, entri);
      await catatLog(env, entri);
      return;
    }
    const bagian = pecahSkill(isi);
    for (let i = 0; i < bagian.length; i += 1) {
      const kepala =
        bagian.length > 1
          ? `Aturan ${nama} (${i + 1}/${bagian.length}):\n`
          : `Aturan ${nama}:\n`;
      await balasAgent(
        env,
        chatId,
        threadId,
        nama,
        `${kepala}${bagian[i]}`,
        i === 0 ? entri : null,
      );
    }
    await catatLog(env, entri);
    return;
  }

  // --- Pasang agent ke topic ini ------------------------------------------
  // /pakai analis  (ketik di dalam topic yang mau dipakai Analis)
  const mPakai = teks.match(/^\/pakai\s+(@?\S+)\s*$/i);
  if (mPakai) {
    const nama = NAMA_AGENT.find((a) => a.toLowerCase() === normalAlias(mPakai[1]));
    if (!nama) {
      await balasAgent(env, chatId, threadId, "Orchestrator", "Pilih agent: Orchestrator, Analis, Penulis, atau Render.\nContoh: /pakai analis", entri);
      await catatLog(env, entri);
      return;
    }
    if (threadId) await catatTopic(env, threadId, nama, chatId);
    await balasAgent(env, chatId, threadId, nama, `Topic ini sekarang dipakai ${nama}.`, entri);
    await catatLog(env, entri);
    return;
  }
  if (/^\/pakai\b/i.test(teks)) {
    const dariTopic = await agentDariTopic(env, threadId);
    const info = dariTopic ? `Topic ini sekarang: ${dariTopic}.` : "Topic ini belum dipasang ke agent.";
    await balasAgent(env, chatId, threadId, "Orchestrator", `${info}\nCara pasang: /pakai analis (atau Orchestrator/Penulis/Render)`, entri);
    await catatLog(env, entri);
    return;
  }

  // --- Edit nama panggilan sendiri dari Telegram ---------------------------
  // /alias analis = riset   /alias riset = capital
  // /hapusalias riset
  // /panggilan  = lihat daftar
  const mAlias = teks.match(/^\/alias\s+(@?\S+)\s*=\s*(\S+)\s*$/i);
  if (mAlias) {
    const panggilan = normalAlias(mAlias[1]);
    const agentBaru = mAlias[2];
    const simpan = env.STATE
      ? await simpanAlias(env, panggilan, agentBaru)
      : { ok: false, error: "penyimpanan tidak aktif" };
    const pesan = simpan.ok
      ? `Panggilan @${simpan.alias} sekarang menuju ${simpan.agent}.\nContoh: '@${simpan.alias} halo'`
      : `Gagal simpan panggilan: ${simpan.error}`;
    await balasAgent(env, chatId, threadId, "Orchestrator", pesan, entri);
    await catatLog(env, entri);
    return;
  }
  if (/^\/alias\b/i.test(teks)) {
    await balasAgent(
      env,
      chatId,
      threadId,
      "Orchestrator",
      "Cara ganti panggilan: /alias <panggilan> = <agent>\nContoh: /alias riset = analis\nLihat daftar: /panggilan",
      entri,
    );
    await catatLog(env, entri);
    return;
  }
  const mHapus = teks.match(/^\/hapusalias\s+(@?\S+)\s*$/i);
  if (mHapus) {
    const hapus = env.STATE
      ? await hapusAlias(env, mHapus[1])
      : { ok: false, error: "penyimpanan tidak aktif" };
    const pesan = hapus.ok
      ? `Panggilan @${hapus.alias} dihapus.`
      : `Tidak bisa hapus: ${hapus.error}`;
    await balasAgent(env, chatId, threadId, "Orchestrator", pesan, entri);
    await catatLog(env, entri);
    return;
  }
  if (/^\/(panggilan|aliaslist|listalias)\b/i.test(teks)) {
    const alias = await bacaAlias(env);
    const bawaan = {
      orchestrator: "Orchestrator",
      orkestrator: "Orchestrator",
      analis: "Analis",
      penulis: "Penulis",
      render: "Render",
    };
    let extra = {};
    try {
      extra = env.STATE ? JSON.parse((await env.STATE.get("grp:alias")) || "{}") || {} : {};
    } catch {}
    const baris = Object.entries(alias)
      .sort()
      .map(([kata, nama]) => {
        const tag = extra[kata] ? " (kustom)" : bawaan[kata] ? " (bawaan)" : "";
        return `@${kata} -> ${nama}${tag}`;
      });
    const teksDaftar = ["Nama panggilan agent:", ...baris].join("\n");
    await balasAgent(env, chatId, threadId, "Orchestrator", teksDaftar, entri);
    await catatLog(env, entri);
    return;
  }

  if (/^\/(lupakan|reset)\b/i.test(teks)) {
    await hapusKonteks(env, chatId, threadId);
    await balasAgent(env, chatId, threadId, "Orchestrator", "Ingatan percakapan topic ini sudah dihapus. Mulai dari awal.", entri);
    await catatLog(env, entri);
    return;
  }

  // --- Hentikan atau lanjutkan rantai --------------------------------------
  if (/^\/stop\b/i.test(teks)) {
    const state = await bacaRantai(env, chatId, threadId);
    if (state && state.status !== "selesai") {
      state.status = "stop";
      await simpanRantai(env, chatId, threadId, state);
    }
    try {
      if (env.STATE) await env.STATE.delete(kunciLockRantai(chatId, threadId));
    } catch {}
    await balasAgent(env, chatId, threadId, "Orchestrator", "Rantai dihentikan. Tidak ada pesan berikutnya.", entri);
    await catatLog(env, entri);
    return;
  }

  if (/^\/?lanjut\b/i.test(teks)) {
    const state = await bacaRantai(env, chatId, threadId);
    if (!state || !(state.selesai || []).length) {
      await balasAgent(env, chatId, threadId, "Orchestrator", "Tidak ada rantai untuk dilanjutkan.", entri);
      await catatLog(env, entri);
      return;
    }
    if (state.status === "selesai") {
      await balasAgent(env, chatId, threadId, "Orchestrator", "Rantai ini sudah selesai.", entri);
      await catatLog(env, entri);
      return;
    }
    state.status = "jalan";
    await simpanRantai(env, chatId, threadId, state);
    await balasAgent(env, chatId, threadId, "Orchestrator", "Lanjut dari langkah berikutnya.", entri);
    await catatLog(env, entri);
    const tugas = jalanRantai(env, chatId, threadId, state.perintah);
    if (ctx && typeof ctx.waitUntil === "function") ctx.waitUntil(tugas);
    else await tugas;
    return;
  }

  const nyata = await perintahNyata(env, teks, by);
  if (nyata) {
    await balasAgent(env, chatId, threadId, nyata.agent, nyata.teks, entri);
    await simpanKonteks(env, chatId, threadId, [
      { role: "user", text: teks.slice(0, 500) },
      { role: "model", text: String(nyata.teks).slice(0, 800) },
    ]);
    await catatMemoriOtomatis(env, chatId, threadId, nyata.agent, teks, nyata.teks);
    await catatLog(env, entri);
    return;
  }

  // Urutan pilih agent: awalan teks > nama topic > tebakan kata kunci > Orchestrator.
  const dariTeks = await agentDariTeks(env, teks);
  let agent = dariTeks.agent;
  let isi = dariTeks.teks;

  // Perintah tanpa awalan agent (atau ke Orchestrator) menjalankan rantai
  // supaya agent terlihat saling mengobrol. Sapaan pendek tidak dirantai.
  const obrolanPendek = /^(halo|hai|hi|pagi|siang|malam|makasih|terima kasih|tes|test|ok|oke)\b/i.test(teks);
  if (!obrolanPendek && (!dariTeks.eksplisit || agent === "Orchestrator")) {
    const ditangani = await mulaiRantai(env, ctx, chatId, threadId, teks);
    if (ditangani) return;
  }

  if (!dariTeks.eksplisit) {
    const dariTopic = await agentDariTopic(env, threadId);
    if (dariTopic) agent = dariTopic;
  }

  await jawabDenganOtak(env, chatId, threadId, agent, isi, entri, teks);
}

/** Jawab dengan otak + riwayat percakapan, lalu simpan giliran ini. */
async function jawabDenganOtak(env, chatId, threadId, agent, isi, entri, teksMasuk) {
  const riwayat = await bacaKonteks(env, chatId, threadId);
  const jawab = await tanyaGemini(env, agent, isi, "", riwayat);
  const teks = jawab || "otak sedang penuh, coba lagi nanti";
  await balasAgent(env, chatId, threadId, agent, teks, entri);
  await simpanKonteks(env, chatId, threadId, [
    { role: "user", text: String(teksMasuk || isi).slice(0, 500) },
    { role: "model", text: String(teks).slice(0, 800) },
  ]);
  await catatMemoriOtomatis(env, chatId, threadId, agent, teksMasuk || isi, teks);
  await catatLog(env, entri);
}
