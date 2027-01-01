# Matriks AI-Backend

Dari root jalankan `make -C AI-Backend verify`. Unit dan integrasi menggunakan loop Strands asli dengan respons terkendali dari adapter HTTP atau model terprogram khusus tes. Bukti berikut menggunakan router produksi, PostgreSQL tes dan stub. Kolom hitungan menunjukkan request HTTP ini.

| Kasus | HTTP | Routing | Ekstraksi | Save | Hasil per operasi |
|---|---:|---:|---:|---:|---:|
| Valid pertama | 200 | 1 | 1 | 1 | 1 |
| Valid ketiga | 200 | 3 | 3 | 1 | 1 |
| Valid kesepuluh | 200 | 10 | 10 | 1 | 1 |
| Sepuluh invalid | 502 | 10 | 10 | 0 | 0 |
| EXHAUSTED setelah restart | 502 | 0 | 0 | 0 | 0 |
| SAVED saat Gateway mati | 200 | 0 | 0 | 0 | 1 lama |
| 429 pengarah | 429 | 1 | 0 | 0 | 0 |
| 429 ekstraksi | 429 | 1 | 1 | 0 | 0 |
| Save prematur | 502 | 1 | 0 | 0 | 0 |
| Timeout pengarah awal | 504 | 1 | 0 | 0 | 0 |
| Transaksi gagal permanen | 503 | 1 | 1 | 1 | 0 |
| Payload berubah atau asal operasi aktif berbeda | 409 | 0 | 0 | 0 | tetap |

- test_agent memeriksa registry dua tool, hook, ID, urutan, snapshot, penolakan keputusan ganda, koreksi aman, deadline dan terminal lokal. Tidak boleh ada keputusan LLM sesudah VALID.
- test_operations, test_store dan test_cloud membuktikan tujuh reservasi diikuti maksimal tiga lagi, balapan worker, expiry, lease, pembatalan, restart, commit ambigu, pemisahan principal, perpindahan vendor, manifest, 429, DDL dan replay. Jalankan subset dengan `make -C AI-Backend test-store`.
- test_http, test_contract dan test_network memeriksa auth, input, JSON Schema, OpenAPI, korelasi, redaksi, antrean dan pemulihan. test_benchmark memisahkan kegagalan dan menghindari p95 sampel kecil.
- `make -C AI-Backend verify-stack-test` memakai transport loopback di bawah LiteLLM. Kasus ketiga mendapat dua keluaran tidak valid. Urutan 1,1,3,1,1 menghasilkan 7 routing dan 7 ekstraksi. Cocokkan semua UUID dan urutan audit, JSONB, 5 save lokal dan 5 replay tanpa pengiriman baru.
- `make -C AI-Backend verify-quality` memeriksa [44 aturan v2](../tests/facts-v2.json), variasi setara termasuk nicht gesichert, 42 mutasi satu fakta, input parsial, lima keluaran kosong, satu kontrol benar-benar kosong serta boolean ketat. Angka 1 dan 1.0 ditolak. Mutasi mencakup negasi usulan, riwayat tanpa rawat inap, kontrol dilarang, ambang terbalik, gejala dan alergi tambahan. Setiap mutasi wajib terdeteksi pada ID yang tepat. Pencocokan pola terbatas pada variasi dan kasus acuan. Kualitas klinis umum tidak dapat disimpulkan.
- `make -C AI-Backend smoke-gemini-free` khusus operator setelah prasyarat terpenuhi. Lima kasus wajib dinilai terpisah dari integrasi. Fakta kritis hilang, bertentangan atau tambahan yang tak didukung menggagalkan kualitas. Sampel kurang atau fakta tak bisa dinilai menghasilkan INCOMPLETE.

Ambang gabungan 90% dan 95% untuk agent, demo, repository, extraction, models, protocol dan prompt. Lihat [hasil](verification.md).
