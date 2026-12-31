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

## Orkestrasi dan penyimpanan

Jalankan make verify untuk keseluruhan matriks. make test-store menjalankan bagian PostgreSQL dan integrasi pemanggil. Semua SQL hasil runtime berada di src/clinical/repository.py. Koneksi administratif dan pemeriksaan operator berada di scripts/results.py. test_malformed memakai limit 1 secara eksplisit.

| File | Pengujian utama | Bukti yang diperiksa |
|---|---|---|
| tests/integration/test_agent.py | test_loop, test_default_ten_and_empty | Agent SDK per operasi, registry dua tool, ID event, urutan before/after, jumlah keputusan, terminal lokal, status dan baris DB pada batas 1, 3, 10 |
| tests/integration/test_agent.py | test_bad_action, test_sdk_untrusted_events | Usul save terlalu awal, aksi asing, klaim sukses, argumen palsu dan dua blok SDK ditolak sebelum efek samping |
| tests/integration/test_agent.py | test_policy, test_guard_and_stream, test_snapshot | Sumber policy_enforced atau model_selected, input kosong, kontrol status, kuota, kepemilikan, trace, snapshot prompt, config invalid |
| tests/integration/test_agent.py | test_integrity, test_duplicate_and_refusal, test_protocol_after_validation, test_distinct_post_ids_required | Meta dan UUID harus cocok, refusal mendahului length, kegagalan setelah VALID tetap tanpa save |
| tests/integration/test_agent.py | test_fake_deadline, test_terminal_quota_not_timeout, test_router_cancel, test_failed_final_routing | Jam palsu, dua invalid sebelum 504, kuota habis 502, batal dan kegagalan pengarah akhir |
| tests/integration/test_agent.py | test_safe_regeneration, test_batch | Koreksi dari konstanta, 17 POST ekstraksi untuk 5 hasil atau 4 hasil pada file campuran |
| tests/integration/test_store.py | test_db_race_and_privileges | Barrier dua transaksi nyata, konflik snapshot, SELECT terotorisasi, JSONB, CHECK, role dan pemisahan DB |
| tests/integration/test_store.py | test_parallel, test_restart_offline, test_lost_reply_after_commit | Reservasi per key, antrean dua detik, replay saat Gateway mati, respons hilang sesudah commit |
| tests/integration/test_store.py | test_rollback_and_cancel, test_db_faults, test_db_recovery_before_model | Cancel sesudah INSERT sebelum commit, rollback, retry terbatas dan pembacaan commit ambigu. Pulih setelah kegagalan koneksi awal |
| tests/integration/test_store.py | test_bad_inputs_and_isolation, test_different_principals_and_display_id, test_client_no_false_success | ID tampilan dan principal terpisah, sentinel, tidak ada POST simpan publik, respons tanpa metadata tidak dianggap sukses |
| scripts/stack.py | make verify-offline-stack | HTTP lintas proses dengan Strands, fixture generik dipotong dua kali dari pipe tes, seluruh UUID audit dan kecocokan respons dengan hasil JSONB |

## Rubrik isi sintetis

scripts/quality.py hanya memeriksa lima fixture setelah inferensi sukses. test_quality memeriksa kontrol positif dan lima objek berisi semua array kosong sebagai kontrol negatif. Delapan indikator bersifat heuristik. Periksa juga sinonim dan susunan kalimat secara terpisah. Gunakan kategori sesuai, kurang lengkap, bertentangan, atau tidak dapat ditentukan per fakta. Jangan ubah hasil tersimpan berdasarkan evaluasi ini.

1. Gejala positif dan durasi dipertahankan. Negasi tidak menjadi gejala. Kondisi dan ambang kontrol tetap bersyarat.
2. Bedakan terapi aktif, penghentian dan perubahan yang masih dibahas. Pertahankan efek yang disebut tanpa menambah sebab.
3. Waktu relatif dan informasi dari pihak lain harus tetap relatif dan bersumber. Jangan mengarang tanggal atau data laporan.
4. Alergi yang dicurigai belum terkonfirmasi. Pertahankan resep sekali pakai dan syarat kontrol.
5. Fragmen obat tidak dilengkapi secara spekulatif. Dosis meragukan tetap null, status uncertain, tanggal dan kebutuhan klarifikasi dipertahankan.
