# Matriks pengujian

Semua path relatif ke AI-Backend. Suite wajib memblokir koneksi di luar loopback. Data di tests/synthetic.json dibuat khusus untuk pengujian. Hasil terprogram di tests/support.py hanya dipakai oleh tes.

| File | Nama | Bukti |
|---|---|---|
| tests/unit/test_contract.py | test_parity, test_invalid_output | Kesetaraan struktur OpenAPI, schema statis dan Pydantic, semua array wajib, enum, nullability, tipe dan atribut ekstra |
| tests/unit/test_contract.py | test_invalid_input, test_raw_input | Tanpa coercion, UTF-8, key duplikat, ukuran aktual saat streaming, multipart, field lama dan nihil POST |
| tests/unit/test_contract.py | test_payload | Lima variasi sintetis, batas karakter termasuk emoji, snapshot SHA-256 prompt, URL dan key terpisah, role, metadata, UUID dan timeout offline |
| tests/unit/test_contract.py | test_budget, test_fake_clock | Pengurangan timeout dan pelepasan slot dengan jam terkontrol |
| tests/integration/test_http.py | test_mapping, test_timeout_recovery | Error status upstream, redirect, Retry-After, timeout koneksi, baca dan total tanpa pengulangan POST |
| tests/integration/test_http.py | test_protocol, test_malformed | Metadata tidak valid, refusal, tool, length, jumlah choices, limit byte, key ganda bertingkat, NaN, narasi, JSON terpotong |
| tests/integration/test_http.py | test_health_auth, test_policy | Mode salah, host, key, alias, tidak ada inferensi untuk health, 401 lokal dan 503 konfigurasi |
| tests/integration/test_http.py | test_domain | Stub memberikan fakta sintetis yang mencakup negasi, dosis, penghentian, usulan perubahan, alergi, resep, kontrol bersyarat, tanggal relatif, laporan tertunda dan nama terpotong |
| tests/integration/test_http.py | test_cancel_queue, test_reversed | Event untuk membatalkan request aktif, batas antrean, dua slot khusus tes, teks identik dan ID berbeda, urutan terbalik serta pengulangan |
| tests/e2e/test_network.py | test_retry_only_third | Proses Uvicorn backend ke stub HTTP, hanya POST ketiga gagal 503, readiness tetap hijau, ulang manual satu catatan, total enam POST |
| scripts/stack.py | main, routing, audit | Backend, Gateway, LiteLLM dan DB tes sungguhan. Lima schema dan trace, penghitung POST, anggaran 256/512 terhadap registry fast serta penolakan konteks berlebih |

Untuk review hasil nyata, nilai per kasus secara independen. Periksa gejala positif dan syarat angka, status obat saat ini versus usulan, keterbatasan informasi serta tanggal relatif, alergi belum pasti dan kontrol bersyarat, lalu fragmen nama dengan dosis null dan flag verifikasi. Jangan menyamakan respons stub dengan akurasi Gemma.

Pemeriksaan tambahan di tests/integration/test_http.py mencakup test_header_validation_and_disclosure untuk header dan sentinel, test_disconnect_event untuk pembatalan sebelum respons, serta test_isolation untuk blokir koneksi nonlokal dan pemeriksaan modul. tests/e2e/test_network.py juga memeriksa izin file, output kosong dan idempotensi key melalui test_bootstrap_idempotent.
