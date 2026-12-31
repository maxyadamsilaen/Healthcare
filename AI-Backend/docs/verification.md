# Verifikasi Strands dan penyimpanan otomatis

31 Desember 2026, main 31e663570687deb1a4847add620cc9de11cc809e. Checkout awal bersih. macOS Intel, Python 3.11.18, uv 0.14.0, strands-agents 1.71.0, asyncpg 0.32.0, Docker 27.4.0, PostgreSQL 17. Tidak ada AI-Frontend dalam checkout. Pemanggil yang diuji adalah client Python dan FastAPI. Tidak ada pemasangan model, permintaan inferensi cloud, commit, push atau deploy.

## Bukti eksekusi

Baseline sebelum perubahan menghasilkan 83 tes backend dan 108 tes Gateway lulus. Gateway menggunakan perintah Ruff, mypy, pytest dan gate yang sama dengan target verify, dengan Compose terpisah dan migrasi dbmate di 55435 untuk baseline dan 55436 untuk regresi. reset-test.sh tidak dijalankan pada 55433 yang sudah dipakai. Proses lama pada 8000, 8111, 8001, 18000 dan 18111 dibiarkan berjalan. Kedua instance audit sementara dihentikan. Skema dan kode produksi Gateway tidak berubah.

| Service | Unit | Contract | Integrasi | E2E | Lulus | Gagal / skip | Statement | Branch | Gabungan | Kritis |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| AI-Backend | 42 | dalam unit | 99 | 2 | 143 | 0 / 0 | 761/771 = 98,70% | 179/190 = 94,21% | 97,81% | 98,24% |
| Gateway | 64 | 21 | 16 | 7 | 108 | 0 / 0 | 783/789 = 99,24% | 198/204 = 97,06% | 98,79% | 98,79% |

Ruff check, format --check, mypy --follow-imports=skip src dan git diff --check lulus. Ambang gabungan runtime 90% dan kelompok kritis 95%. Kelompok backend mencakup agent, extraction, models, prompt, protocol dan repository. Satu peringatan pemblokiran socket di backend dan 17 peringatan Gateway. make test-store lulus 14 tes yang juga termasuk dalam suite backend. Pemeriksaan kredensial lokal tidak menemukan nilainya di file kandidat Git kedua service atau laporan akhir. Tidak ada teks catatan lengkap pada laporan akhir yang diperiksa.

Laporan lokal masing-masing service tersedia di reports/coverage.json, reports/coverage.xml, reports/html/index.html dan reports/junit.xml. Log backend berada di reports/baseline.log, reports/verify-agent.log, reports/stack-final.log, reports/store.log dan reports/live-agent.log. Log Gateway berada di reports/check-before.log dan reports/check-final.log. Semua laporan diabaikan Git.

## Jalur keputusan

E berarti metadata_extraction, S berarti save_result. Angka DB menunjukkan baris untuk operasi tersebut. Stub HTTP mengembalikan pilihan tindakan lewat kontrak Gateway kepada adapter produksi. Pengujian ini menggunakan SDK dan PostgreSQL sungguhan, dengan simulated=true. Pengujian terpisah memalsukan event SDK untuk menguji hook.

| Kasus | HTTP | Tool | POST pengarah | POST ekstraksi | Save | Baris | Sumber |
|---|---:|---|---:|---:|---:|---:|---|
| Valid langsung | 200 | E S | 2 | 1 | 1 | 1 | Stub model_selected |
| Valid ketiga | 200 | E E E S | 4 | 3 | 1 | 1 | Stub model_selected |
| Valid ke-10 | 200 | E × 10 S | 11 | 10 | 1 | 1 | Stub model_selected |
| Invalid ke-10 | 502 | E × 10 | 10 | 10 | 0 | 0 | Stub model_selected |
| Save terlalu awal | 502 | Tidak ada | 1 | 0 | 0 | 0 | Stub ditolak |
| Pengarah berhenti atau mengulang setelah VALID | 200 | E S | 2 | 1 | 1 | 1 | Stub policy_enforced |
| Transaksi gagal permanen | 503 | E S | 2 | 1 | 1 | 0 | Stub model_selected |
| Timeout pengarah kedua | 504 | E | 2 | 1 | 0 | 0 | Stub, keputusan kedua gagal |
| Timeout pengarah pertama | 504 | Tidak ada | 1 | 0 | 0 | 0 | Gemma, tidak ada keputusan |
| Replay setelah restart | 200 | Tidak ada | 0 | 0 | 0 | 1 lama | DB simulasi |

Lima operasi berurutan dengan 1, 3, 10, 2, 1 percobaan menghasilkan 17 POST ekstraksi, 22 POST pengarah stub dan 5 baris berbeda. Varian dengan catatan ketiga gagal memerlukan 17 ekstraksi, 21 keputusan dan 4 baris. Uji jam palsu berhenti sebelum percobaan ketiga dengan 504. Sepuluh keluaran invalid yang selesai tepat waktu mengembalikan 502. Kontrol positif sintetis lolos delapan indikator fakta, lima objek kosong gagal seluruh indikator meski strukturnya sah.

## Stack offline

LAB_TEST_PORT=55435 make verify-offline-stack menggunakan audit Gateway terisolasi yang sudah dimigrasikan. Jalur meliputi backend Uvicorn, Strands dengan pengarah scripted, kedua tool, Gateway Uvicorn, LiteLLM, provider fixture HTTP dan dua database PostgreSQL. Pengarah scripted tidak mengirim POST keputusan. Tujuh POST ekstraksi memiliki tujuh UUID, tujuh audit dan tujuh panggilan fixture. audit_lost nol. Setiap attempt berjenis initial, deployment a, model synthetic-small dan simulated=true. Tidak ada data klinis yang ditambahkan ke tabel audit.

| Operasi | HTTP | Ekstraksi | Save | Baris | Latensi client ms |
|---|---:|---:|---:|---:|---:|
| 1 | 200 | 1 | 1 | 1 | 1265 |
| 2 | 200 | 1 | 1 | 1 | 260 |
| 3 | 200 | 3 | 1 | 1 | 280 |
| 4 | 200 | 1 | 1 | 1 | 112 |
| 5 | 200 | 1 | 1 | 1 | 115 |

Operasi ketiga menerima dua jawaban terpotong. Hasil tiap operasi cocok dengan JSONB yang disimpan, nomor percobaan dan UUID ekstraksi final. Ini bukti struktur dan transaksi. Fixture tidak menilai isi.

## Penyimpanan

Migrasi 001_results.sql diterapkan dua kali pada healthcare_results dan healthcare_results_test tanpa reset. Keduanya berada di 127.0.0.1:55434 dalam volume healthcare-results_results yang terpisah dari Gateway. Uji menggunakan role runtime tes. Race PostgreSQL memakai barrier dan dua transaksi. Injeksi gangguan mencakup transaksi gagal, commit dengan respons hilang, pembatalan sebelum dan sesudah commit, serta startup koneksi gagal dan pulih. Perintah demo pada 18001 menghasilkan saved dalam 504 ms, replay dalam 15 ms lalu 23 ms sesudah restart nyata. Ketiganya memakai satu result_id dan satu baris dengan attempt_count 1. Proses demo baru dihentikan setelah pemeriksaan.

## Inferensi asli

LAB_TEST_PORT=55435 make smoke-ollama berhenti pada catatan sintetis pertama. Profil fast, gemma3:4b, small, simulated=false. Satu POST agent_routing, satu attempt audit, status failed dengan deadline, audit_lost nol. Penghitung provider dalam skrip lab hanya menghitung fixture HTTP. Untuk Ollama, jumlah attempt diperiksa dari audit Gateway. Waktu audit 46.317,252 ms, pengarah 46.719,37 ms, handler 47.024,73 ms dan pemanggil 47,186 detik. HTTP 504, nol ekstraksi, nol save dan nol baris untuk key tersebut.

Saat pengukuran, Gateway menerima anggaran 45 detik dan backend membatasi total HTTP. Setelah pengukuran, batas per POST juga diterapkan langsung di coroutine HTTP. Varian dengan batas lokal tambahan diverifikasi offline. Uji live tidak diulang sesudah 504. Belum ada bukti keberhasilan keputusan Gemma, latensi sukses, penyimpanan hasil inferensi nyata atau kualitas isi model. Untuk reproduksi pada laptop lain dengan model yang sudah tersedia, jalankan make smoke-ollama dari AI-Backend. Evaluasi isi dilakukan di luar transaksi sesuai [rubrik](test-matrix.md).
