/**
 * Bot persetujuan Telegram untuk Studio Konten Otomatis.
 *
 * Tugas worker ini hanya satu: menjadi telinga bot Telegram saat laptop mati.
 * Saat Farhan menekan tombol "Setuju", worker memanggil GitHub Actions
 * (repository_dispatch tipe `setuju`) supaya workflow produksi.yml berjalan.
 *
 * Rahasia yang dipakai (semua lewat `wrangler secret put`, bukan di file ini):
 *   TELEGRAM_BOT_TOKEN  token bot dari BotFather
 *   TELEGRAM_CHAT_ID    angka chat Farhan
 *   TELEGRAM_SECRET     nilai secret_token webhook (dicek di setiap request)
 *   GITHUB_TOKEN        fine-grained token repo ini, izin Actions read/write
 * KV:
 *   STATE   menyimpan status job: job_id, status, waktu, siapa yang menekan
 */

const REPO = "farhanaunurrofiq07-ux/studio-konten-automatis";
const DEFAULT_FORMAT = "both";
const TZ = "Asia/Jakarta";

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/telegram") {
      if (request.method !== "POST") {
        return json({ ok: false, error: "method not allowed" }, 405);
      }
      return handleWebhook(request, env);
    }
    if (url.pathname === "/") {
      return new Response("Bot Studio Konten aktif. Webhook ada di POST /telegram.\n", {
        headers: { "content-type": "text/plain; charset=utf-8" },
      });
    }
    return json({ ok: false, error: "not found" }, 404);
  },
};

// --- kecil-kecil ----------------------------------------------------------

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "content-type": "application/json; charset=utf-8" },
  });
}

/** Bandingkan dua string tanpa membocorkan panjang lewat waktu. */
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

function kirim(env, chatId, text) {
  return tg(env, "sendMessage", {
    chat_id: chatId,
    text: potong(text),
    disable_web_page_preview: true,
  });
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
  // Pesan video memakai caption, pesan teks memakai text. Coba cara lain sekali.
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

/** Picu workflow produksi.yml lewat repository_dispatch tipe `setuju`. */
function picuProduksi(env, jobId) {
  return github(env, `/repos/${REPO}/dispatches`, {
    method: "POST",
    body: JSON.stringify({
      event_type: "setuju",
      client_payload: { job_id: jobId, format: DEFAULT_FORMAT },
    }),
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

// --- update dari Telegram -------------------------------------------------

async function handleWebhook(request, env) {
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

  const callback = update.callback_query;
  const message = update.message || update.edited_message;
  const chatId = String(env.TELEGRAM_CHAT_ID || "");
  const dari = String(
    (callback && callback.message && callback.message.chat && callback.message.chat.id) ||
      (message && message.chat && message.chat.id) ||
      "",
  );

  if (chatId && dari !== chatId) {
    console.log("Abaikan update dari chat lain");
    return json({ ok: true, ignored: "chat lain" });
  }

  try {
    if (callback) await onCallback(env, callback, dari || chatId);
    else if (message) await onMessage(env, message, dari || chatId);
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

async function onCallback(env, callback, chatId) {
  const data = String(callback.data || "");
  const by = (callback.from && (callback.from.username || callback.from.first_name)) || "Farhan";
  const message = callback.message || {};
  const pesanId = message.message_id;
  const pakaiCaption = Boolean(message.video || message.document || message.caption !== undefined);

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

  // tunda dan tolak: tidak memicu GitHub, hanya catat dan ubah pesan.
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
  "",
  "Tombol Setuju memicu render di GitHub Actions, jadi laptop boleh mati.",
].join("\n");

async function onMessage(env, message, chatId) {
  const teks = String(message.text || "").trim();
  if (!teks.startsWith("/")) return;
  const perintah = teks.split(/\s+/)[0].split("@")[0].toLowerCase();

  if (perintah === "/status") {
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
    await kirim(env, chatId, baris.join("\n"));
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

  await kirim(env, chatId, "Perintah tidak dikenal. Kirim /help.");
}
