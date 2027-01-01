# Healthcare · AI-Backend

Eksperimen perangkat lunak lokal untuk lima catatan **sintetis** berbahasa Jerman. FastAPI dan PostgreSQL berjalan lokal. Inferensi berjalan di **cloud** lewat satu Gateway loopback. Jangan masukkan data pasien, informasi pribadi, rahasia atau unggahan. Hasil teknis tidak menetapkan kebenaran klinis. Dilarang menggunakan demo ini untuk praktik, nasihat atau keputusan medis dan untuk layanan publik.

## Verifikasi tanpa key vendor

Jalankan dari root repo dengan Python 3.11, uv, Docker Compose, PostgreSQL 17 dan dbmate 2.39.0. Bootstrap pertama memerlukan dependensi, image dan alat yang belum ada. Setelah cache lengkap, gunakan `UV_OFFLINE=1`. Periksa port bebas dahulu. Gunakan `LAB_TEST_PORT` dan `RESULTS_PORT` baru bila perlu. Jangan arahkan tes ke database bersama.

```sh
make -C local-llm-gateway verify
make -C AI-Backend verify
make -C AI-Backend test-store
make -C AI-Backend verify-quality
make -C AI-Backend verify-stack-test
make -C AI-Backend benchmark-provider
```

Dua subset tengah sudah masuk dalam verify. Tes memblokir internet dan memakai transport khusus tes. Stack memakai Gateway dan SDK asli dengan respons HTTP sintetis, PostgreSQL audit 55452 dan hasil 55453. Port menentukan project Compose terisolasi. `gateway_test` menggunakan tmpfs. Hasil tes disimpan di `healthcare_results_test`. Tidak ada pilihan simulasi pada konfigurasi aplikasi.

## Uji pertama dengan Gemini

1. Jalankan `make -C local-llm-gateway bootstrap` dan `make -C AI-Backend bootstrap`. Berkas .env lama dipertahankan. Ikuti [panduan key dan Billing Tier](../local-llm-gateway/README.md). Batalkan key yang pernah dibagikan dan simpan pengganti hanya di Gateway. Pertahankan OpenAI nonaktif.
2. Di AI-Backend/.env gunakan `LLM_EXPECTED_GATEWAY_MODE=gemini`, `LLM_MODEL=chat-fast`, `LLM_GATEWAY_BASE_URL=http://127.0.0.1:8000/v1` dan `EXTRACTION_MAX_ATTEMPTS=10`. Hapus mode lama dan konflik local-only hanya setelah memutuskan mengizinkan cloud. `LLM_REQUIRE_LOCAL_PROCESSING=true` memblokir inferensi.
3. Setelah verifikasi lokal lulus dan operator mengonfirmasi proyek Free Tier, jalankan sekali dari root.

```sh
make -C AI-Backend smoke-gemini-free
```

Smoke menjalankan dua proses sementara pada port dinamis, kredensial internal sementara, DB audit tes dan DB hasil nyata `healthcare_results` di port khusus 55454. Konfigurasi ini tidak membutuhkan server pengguna di 8000/8001. Port hasil smoke harus ≥55442 dan berbeda dari tes. Gateway membatasi sesi hingga **10 kiriman generasi** termasuk pengarah dan regenerasi. Satu kasus lebih dulu, lanjutkan berurutan bila berhasil dan sisa cukup untuk sepasang panggilan. Berhenti saat kegagalan teknis pertama atau 429. Jangan mengulangi smoke untuk melewati batas. Status INCOMPLETE berarti sampel kurang. Konfirmasi tier tidak menjamin biaya atau ketersediaan. Tidak ada pemulihan dengan vendor lain.

Setiap sesi memiliki `reports/session-<mode>-<uuid>.json` dan .md. Benchmark membaca sesi terakhir saja tanpa inferensi baru. Periksa mode dan tanggal. Waktu per tahap dalam ms bertumpuk, misalnya transaksi termasuk dalam save. P95 hanya untuk ≥20 sampel. Token stub sintetis dan biaya tak diketahui. `reports/quality-gemini-<uuid>.*` memakai keluaran aktual sesudah verifikasi transaksi. Kontrol evaluator terpisah di `quality-controls.*`. Hasil kualitas gagal tidak membatalkan commit dan membuat smoke keluar nonzero.

## Menjalankan aplikasi secara terpisah

Untuk sesi lain, setelah pemeriksaan biaya dan izin, gunakan dua terminal. Pastikan port 55432 dan 55434 serta volume benar-benar milik deployment ini. Perintah up menjalankan migrasi. Gunakan salinan atau volume baru saat upgrade. Di AI-Backend/.env set `LLM_GATEWAY_API_KEY` sama dengan CLIENT_A_KEY internal melalui editor lokal. AI_BACKEND_API_KEY harus berbeda. Jangan salin key vendor. Layanan biasa tidak memiliki anggaran khusus runner smoke.

```sh
make -C local-llm-gateway up
# terminal kedua
make -C AI-Backend up
(cd AI-Backend && .venv/bin/python scripts/client.py tests/synthetic.json --index 1)
make -C AI-Backend inspect OP=<uuid-operasi>
make -C AI-Backend down
```

Ganti placeholder OP dengan UUID yang tercetak. Hentikan Gateway foreground milik sesi ini dengan Ctrl-C. Untuk mengulang setelah respons hilang tambahkan `--key UUID` yang sama dan pilih indeks yang sama. Klien menolak seluruh file jika ada isi di luar manifest. Satu POST tiap catatan. Ia berhenti pada error, tidak mencetak jawaban atau mengulang otomatis.

## Kontrak

`POST /v1/tools/metadata_extraction` memakai Bearer internal dan header opsional Idempotency-Key UUID v4. Klien membuat key sebelum pengiriman. Input JSON persis id, language dan text. Batas dan validasi di [models.py](src/clinical/models.py) serta /docs. Bahasa de, de-DE, de-AT dan de-CH. Manifest SHA-256 [demo.py](src/clinical/demo.py) memeriksa semua field sebelum inferensi terpisah dari validasi struktur dan penilaian fakta. Hasil lama dapat direplay dengan principal dan fingerprint identik.

HTTP 200 mengembalikan tepat lima array symptoms, medications, allergies_or_warnings, follow_up_actions dan uncertainty_flags sesuai [schema](src/clinical/clinical_notes_de.json). Obat memuat name, dose string atau null, status active/stopped/prescribed/uncertain. X-Provider, X-Provider-Model, X-Simulated dan X-Gateway-Request-ID berasal dari hasil persisten. X-Operation-ID, X-Result-ID, X-Request-ID, X-Trace-ID dan Server-Timing untuk korelasi. X-Agent-Model-Calls, X-Extraction-Attempts dan X-Save-Calls menghitung request ini. X-Operation-Attempts-Used dan X-Saved-Attempts bersifat kumulatif. X-Action-Sources mencatat keputusan dan save lokal. X-Save-Status bernilai saved atau already_saved hanya setelah commit terbukti.

```mermaid
sequenceDiagram
  participant C as Klien
  participant A as Backend + Strands
  participant E as metadata_extraction
  participant G as Gateway + LiteLLM
  participant V as Vendor aktif
  participant S as save_result
  participant D as PostgreSQL hasil
  C->>A: POST satu operasi
  A->>D: Claim atau replay
  loop READY atau RETRYABLE_INVALID selama kuota tersedia
    A->>G: agent_routing (status dan spesifikasi tool)
    G->>V: schema aksi, 48 token
    V-->>G: aksi
    G-->>A: metadata dan aksi
    A->>E: toolUse tanpa argumen
    E->>D: Reservasi atomik
    E->>G: satu ekstraksi, 512 token
    G->>V: schema hasil dan teks sintetis
    V-->>G: keluaran
    G-->>E: metadata dan keluaran
    E-->>A: toolResult aman setelah validasi
  end
  alt VALID pada percobaan 1 sampai 10
    A->>S: toolUse lokal policy_enforced
    S->>D: INSERT dan finalisasi SAVED
    D-->>S: commit
    S-->>A: SAVED
    A-->>C: 200 dari JSONB
  else 10 invalid
    A->>D: EXHAUSTED
    A-->>C: 502 tanpa hasil
  end
```

Satu Agent Strands 1.71.0 per eksekusi, dua tool serial di [agent.py](src/clinical/agent.py). [extraction.py](src/clinical/extraction.py) dan [protocol.py](src/clinical/protocol.py) memisahkan keluaran yang bisa dikoreksi dari kesalahan jaringan, penolakan, safety, metadata dan kredensial. Hanya keluaran yang dapat diperbaiki memakai koreksi statis. Setelah VALID tidak ada inferensi. Tidak ada endpoint atau persetujuan simpan. Satu slot aktif dan satu penunggu maksimal dua detik. Deadline handler 55 s, anggaran Gateway bersama 50 s, tiap POST maksimal 45 s. Sepuluh kesempatan tidak menjamin ada cukup waktu.

## Migrasi dan pemulihan

`make -C AI-Backend migrate` menjalankan SQL berversi dua kali untuk memeriksa idempotensi. PostgreSQL 17 memakai role owner dan runtime terpisah. Simpan .results.env atau .run/results-PORT.env beserta kunci fingerprint secara aman. Mengganti kunci fingerprint atau principal mengubah identitas operasi. [003](migrations/003_cloud_origin.sql) mengganti CHECK database lama pada kedua tabel, mengikat mode, provider, model dan simulasi, serta mempertahankan UUID dan asal hasil lama. Trigger menolak insert asal pensiun. Kegagalan migrasi me-rollback transaksi. Untuk kembali setelah commit, pulihkan backup konsisten ke instance terpisah. Jangan membuang kolom atau menandai ulang hasil cloud.

| Status | Pengiriman ulang dengan principal dan key sama |
|---|---|
| SAVED | 200 dari DB tanpa readiness model, termasuk setelah beralih vendor |
| ACTIVE | Tunggu terbatas atau 429 Retry-After. Lease 60 s dan execution UUID melindungi commit |
| INTERRUPTED | Kirim ulang eksplisit hanya dengan input dan asal yang sama, memakai sisa kuota |
| EXHAUSTED | 502 invalid_model_output tanpa usaha tambahan |
| SPENT atau FATAL | Kembalikan error terminal. Reservasi yang tidak pasti tetap terpakai |
| Konflik | 409 idempotency_conflict untuk perubahan input atau operation_origin_conflict saat melanjutkan dengan asal lain |

Tidak ada transaksi selama inferensi. Crash setelah reservasi dapat mengurangi kuota meski pengiriman belum pasti. Snapshot yang hilang sebelum commit dapat membutuhkan inferensi baru. Setelah commit ambigu, repository membaca berdasarkan key sebelum maksimal satu retry DB yang aman. Gagal menyimpan menghasilkan 503. Pemeriksaan read-only dengan parameter terikat oleh server juga tersedia melalui inspect.

```sql
SELECT provider, model, simulated, attempt_count, count(*)
FROM clinical.extraction_results
WHERE principal_id = $1 AND operation_id = $2
GROUP BY provider, model, simulated, attempt_count;
```

Perintah lama demo, verify-offline-stack, smoke-ollama dan benchmark-local telah dihapus. Lihat [matriks](docs/test-matrix.md), [verifikasi](docs/verification.md) dan [arsitektur Gateway](../local-llm-gateway/docs/architecture.md).
