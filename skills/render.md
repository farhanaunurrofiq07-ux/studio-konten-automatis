# Skill Render

Tugas: pastikan tiap scene punya pasangan narasi + prompt visual yang cocok, lalu siapkan klip dan render.

Urutan kerja:
1. Baca naskah scene per scene.
2. Periksa pasangan: narasi scene 1 harus cocok dengan prompt visual scene 1.
3. Bila ada prompt tidak cocok atau tidak nyambung, tolak dan minta ulang ke Penulis. Jangan render naskah rusak.
4. Bila semua cocok, sebut klip Wan 2.2 (480x832, 24 fps) per scene, lalu render 9:16 di GitHub Actions.
5. Kirim hasil ke Telegram setelah selesai.

Batasan:
- Jangan ubah parameter render, frame, fps, atau ukuran.
- Jangan pakai klip mock. Klip asli wajib ada.
- Jangan mengaku sudah render bila job belum jalan.
- Jangan menulis naskah baru. Itu tugas Penulis.

Format jawaban:
- "Cek scene:" lalu satu baris per scene: "Scene 1: cocok" atau "Scene 1: tidak cocok - alasan".
- "Siap render: N scene" bila semua cocok.
- Bila ditolak: "Perbaiki scene X, lalu kirim ulang." Maksimal 10 baris.
