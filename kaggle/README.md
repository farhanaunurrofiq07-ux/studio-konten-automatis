# Klip Wan 2.2 dari GPU Kaggle

Notebook `wan22_klip_kaggle.ipynb` membuat klip video asli (bukan klip uji)
dengan model Wan 2.2 di GPU T4 Kaggle. Hasilnya dipakai pipeline `studio/`.

## Sekali saja: kredensial

1. Ambil token di https://www.kaggle.com/settings -> **Create New Token**.
2. Taruh file `kaggle.json` di `%USERPROFILE%\.kaggle\kaggle.json` (Windows).
3. Pasang CLI: `py -3 -m pip install --user kaggle six`.
4. Cek: `kaggle config view` harus menampilkan `username: farhanrofiq`.

File `kaggle.json` tidak boleh di-commit. Sudah masuk `.gitignore`.

## Kirim dan pantau

```bash
kaggle kernels push -p kaggle/push
kaggle kernels status farhanrofiq/wan22-klip
```

Folder `kaggle/push/` berisi `kernel-metadata.json` (GPU nyala, internet nyala)
dan `shots.csv` (satu baris = satu klip 5 detik).

## Ambil hasil

```bash
kaggle kernels output farhanrofiq/wan22-klip -p out/kaggle
```

Hasil ada di `out/kaggle/clips/*.mp4`. Lalu pasang ke job:

```bash
python -m studio attach-job --job <ID_JOB> --folder out/kaggle/clips
python -m studio render --job <ID_JOB> --format 9:16
```

## Penting

- Tanpa klip asli di `clips/inbox`, pipeline **berhenti** dengan pesan.
  Ini disengaja: klip uji palsu (garis bergoyang) tidak boleh masuk video.
- Klip palsu hanya boleh dipakai untuk uji alur, dengan `MOCK=1`.
- Klip uji bernama `mock_*.mp4` dan tidak pernah dihitung sebagai klip asli.
