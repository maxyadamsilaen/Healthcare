# Verifikasi migrasi cloud

1 Januari 2027 WIB, main pada 0d2577a0ad3823047d5cb4799f30af0e3213207d dengan perubahan lokal belum di-commit. Python 3.11.18, Strands 1.71.0, asyncpg 0.32.0 dan PostgreSQL 17.12. Baseline salinan HEAD terisolasi lulus 203, satu warning. Kombinasi 96,29% dan kritis 96,08%.

Dari root dengan UV_OFFLINE=1, RESULTS_PORT=55453 dan LAB_TEST_PORT=55452, make -C AI-Backend verify lulus 224 kasus unik (93 unit, 129 integrasi, 2 E2E), nol gagal atau skip. Satu peringatan pytest-socket pada uji pemblokiran. Ruff, format dan mypy lulus. Coverage statement 97,67%, branch 91,23%, gabungan 96,37% dan kelompok kritis 96,16%. Subset test-store 40 dan verify-quality 49 lulus. Kontrak dan skenario ada di [matriks](test-matrix.md).

Migrasi baru dua kali pada instalasi kosong dan upgrade salinan sintetis di port 55451. Rollback transaksi diuji sebelum penerapan. Sebanyak 67 hasil simulasi dan 1 hasil asal lokal lama dipertahankan, termasuk UUID, fingerprint dan jumlah percobaan. Replay 200 tanpa Gateway, melanjutkan operasi lama yang terinterupsi ditolak 409. Database lama pengguna tidak disentuh.

verify-stack-test lulus, sesi test-a15ac100-3fda-4839-93d4-1ff5fd63197e. SDK Strands, LiteLLM dan kedua DB nyata. Semua jawaban inferensi berasal dari stub HTTP. Ada 7 routing, 7 ekstraksi, 5 simpan, 5 hasil unik, 5 replay dan 0 audit hilang. Median ms dari benchmark-provider untuk lima operasi termasuk retry kasus ketiga adalah 45,72 routing, 68,98 ekstraksi, 0,29 validasi, 18,44 transaksi, 298,30 handler dan 303,55 klien. Nilai antar lapisan bertumpuk. P95 tidak dihitung. Token sintetis tidak mengukur konsumsi vendor.

| Kasus | Aturan kontrol cocok | Latensi klien stub (ms, dibulatkan) | Kualitas Gemini |
|---|---:|---:|---|
| demo-a | 9/9 | 409 | NOT RUN |
| demo-b | 9/9 | 194 | NOT RUN |
| demo-c | 8/8 | 1172 | NOT RUN |
| demo-d | 8/8 | 304 | NOT RUN |
| demo-e | 10/10 | 145 | NOT RUN |

smoke-gemini-free berhenti di pemeriksaan lokal free_tier_unconfirmed. Key aman belum terpasang. Gemini live BLOCKED, nol generasi. OpenAI live NOT RUN, nol generasi. Tidak ada pengukuran biaya vendor. Laporan lokal di reports/cloud-*-final.log, reports/session-test-*.json dan reports/quality-controls.json, diabaikan Git.

---

## Arsip sebelum migrasi

Bagian di bawah menyimpan bukti historis. Profil, instruksi, perintah dan kesimpulannya tidak berlaku untuk runtime sekarang. Prompt Codex_Local_LLM_Gateway.md di root juga merupakan acuan historis.

# Verifikasi kuota, benchmark dan kualitas

31 Desember 2026 WIB. Branch main, HEAD 9cd33f1de86335c23df7cd42fb0ae069074c7a57. Awalnya bersih. Baseline lama dijalankan dari salinan file terlacak dengan port tes dipisahkan. Kolom akhir mengukur checkout dengan perubahan lokal. Angka 47,186 detik dari laporan terdahulu tetap tercatat di arsip bawah. Tidak ada commit, reset database bersama atau pemasangan model.

## Lingkungan dan isolasi

macOS 14.6.1 x86_64, Intel i5-1030NG7 4 core/8 thread, RAM 8 GiB, Iris Plus. Python 3.11.18, Strands 1.71.0, LiteLLM 1.116.0, asyncpg 0.32.0, PostgreSQL 17.12, Ollama 0.40.25. Kedua uv.lock diperiksa offline. Gemma 3 4B Q4_K_M, digest a2af6cc3eb7fa8be8504abaf9b04e88f17a119ec3f04a3addf55f92841195f5a. Konteks efektif, pembagian CPU/GPU dan utilisasi GPU N/A. Batas perencanaan Gateway 4096 tidak membuktikan konteks runner. Beban native pendek mencatat puncak agregat proses Ollama 287,4% CPU dan 2.545.820 KiB RSS pada pengukuran pertama, 290,6% dan 2.586.408 KiB pada pengukuran akhir.

Database aplikasi di 55438 untuk baseline dan upgrade terisi, 55439 untuk instalasi baru dan verifikasi. Audit Gateway terisolasi di 55437, 55440 dan 55441. Regresi Gateway memakai Ruff, format, mypy, pytest dengan coverage, dan gate yang sama dengan verify, memakai project terpisah tanpa reset-test.sh. Instance lama di 55433/55434 dan service HTTP pengguna tidak diubah. Jalur live menggunakan profil fast lokal, satu provider attempt, simulated=false. Hasil live diuji sebelum penambahan timer transaksi, pemeriksaan tambahan grant serta perilaku penunggu duplikat. Perubahan tersebut tidak memicu pengulangan timeout model.

## Diagnosis live

Satu pengukuran per sel, dalam ms. Baris native membandingkan dua pengukuran diagnostik pada checkout berjalan, satu dengan lab dimuat dan satu sebelum proses lab. Pengukuran baseline endpoint mendahului perubahan perilaku. Tidak ada sampel sukses untuk menghitung persentil.

| Lapisan | Baseline | Akhir |
|---|---:|---:|
| Ollama langsung, pendek, cold | timeout 45046,776 | timeout 45046,279 |
| Native schema, routing dan ekstraksi | N/A | N/A |
| LiteLLM dan Gateway mandiri | N/A | N/A |
| LiteLLM termasuk HTTP saat smoke | N/A | 46312,866 |
| Attempt provider saat smoke | N/A | 46323,081 |
| Gateway saat smoke | 46499,908 | 46326,213 |
| Pengarah pertama | 45691,93 | 45047,33 |
| Total handler | 46234,02 | 45736,58 |
| Klien HTTP 504 | 46342 | 45927,011 |
| Ekstraksi, validasi hasil dan simpan | belum mulai | belum mulai |

Trace akhir 2b3eb5e9-737b-46fd-b099-09e7172ada49, Gateway 63126735-f0dd-44e3-be15-007539f41d09. Claim 25,68, slot 0,20, readiness 21,48, ingress lab 4,906, antrean Gateway 0,005 dan audit asinkron 489,27 ms. Satu POST mencapai provider dengan batas 48 token, streaming efektif false. Gateway mencatat failed/deadline, 0 audit hilang. Durasi adapter dan provider mencakup lompatan HTTP yang sama. Gateway menyelesaikan pencatatan setelah backend berhenti menunggu. Sisa handler 9263,42 ms menunjukkan timeout per POST. Batas handler tetap 55 detik, inferensi bersama 50 dan POST lokal 45.

Log Ollama lokal mencatat awal load 23.23.04,746 dan kegagalan menunggu runner 23.23.49,768 WIB. Uji terpisah tanpa prompt dengan batas diagnostik 100 detik juga timeout setelah 100603,325 ms. Tidak ada respons native yang memuat load_duration, prompt_eval_duration, eval_duration atau token. Bukti terkuat mengarah ke pemuatan runner. Penyebab mendasar belum terisolasi. Tidak ada bukti kecepatan generasi, penghematan waktu live, atau efek schema. Empat kasus lanjutan tidak dijalankan.

## Regresi dan PostgreSQL

Sebelumnya, stub menghasilkan dua POST pengarah saat valid langsung. Timeout pengarah kedua membuat hasil valid tidak tersimpan. Dua pengiriman dengan key sama dan restart memakai 20 ekstraksi invalid. Delapan indikator evaluator lama tetap lulus ketika arah ambang salah dan beberapa fakta dihilangkan. Bukti lokal ada di reports/repro.log.

Tabel berikut menggunakan adapter produksi, Strands dan PostgreSQL sungguhan dengan respons HTTP terprogram, simulated=true. R berarti POST pengarah, E POST ekstraksi dan S tool save. Aksi ekstraksi model_selected berasal dari respons stub. Setiap save policy_enforced berjalan melalui SDK. Baris hasil dihitung per principal dan UUID.

| Kasus | HTTP | R | E | S | Hasil |
|---|---:|---:|---:|---:|---:|
| Valid pertama termasuk stub timeout pengarah kedua | 200 | 1 | 1 | 1 | 1 |
| Valid ketiga | 200 | 3 | 3 | 1 | 1 |
| Valid kesepuluh | 200 | 10 | 10 | 1 | 1 |
| Sepuluh invalid | 502 | 10 | 10 | 0 | 0 |
| Replay EXHAUSTED setelah restart | 502 | 0 | 0 | 0 | 0 |
| Replay SAVED dengan Gateway mati | 200 | 0 | 0 | 0 | 1 lama |
| Konflik input | 409 | 0 | 0 | 0 | tetap |
| Timeout awal | 504 | 1 | 0 | 0 | 0 |
| Timeout pengarah sesudah invalid | 504 | 2 | 1 | 0 | 0 |
| Usul save sebelum valid | 502 | 1 | 0 | 0 | 0 |
| Transaksi gagal permanen | 503 | 1 | 1 | 1 | 0 |
| Pengiriman setelah timeout reservasi 7, valid pada 10 | 200 | 3 | 3 | 1 | 1 |

Upgrade 001 ke 002 mempertahankan 61/61 hasil pada instance baseline dan replay 200 tanpa model. Instalasi kosong dan migrasi berulang lulus. test_upgrade_populated_schema mengulang upgrade satu hasil dalam skema privat dengan rollback. Dua pool bersaing untuk kuota terakhir, hanya satu mendapatkannya. Pemilik lama ditolak. Crash sesudah reservasi terakhir menghasilkan SPENT dengan quota_uncertain ketika klaim kedaluwarsa. Tidak ada jaminan inferensi tepat sekali.

## Stack dan evaluator

Lima catatan offline memakai 1/1/3/1/1 ekstraksi. Baseline dan akhir masing-masing menjalankan tujuh POST fixture, nol POST pengarah scripted, lima save dan lima hasil berbeda. Stack akhir mencocokkan semua JSONB, attempt_count, ID akhir, tujuh audit dan lima replay tanpa panggilan tambahan. Jalur terpisah dengan pengarah HTTP stub menghasilkan tujuh POST pengarah. Benchmark offline 24/24 sampel sukses, tiga per beban. Dua belas kontrol native dibuat lokal. Median LiteLLM fixture pengarah/ekstraksi 374,095/170,616 ms dan Gateway fixture 182,964/384,501 ms. Beban mesin berubah selama eksperimen. Jangan interpretasikan selisih ini sebagai overhead komponen. LiteLLM menghilangkan kunci stream false dengan streaming efektif tetap mati.

Kontrol positif evaluator v1 lulus 34/34 aturan. Lima variasi setara diterima. Sebanyak 37 mutasi satu fakta dideteksi menurut ID wajib. Lima keluaran seluruhnya kosong gagal pada setiap kasus informatif. Kontrol kosong terpisah sah secara struktur. Kualitas model nyata untuk demo-a, demo-b, demo-c, demo-d dan demo-e semuanya NOT RUN, 0/5 hasil. Status laporan live INCOMPLETE. Evaluasi tidak mengubah transaksi.

Median lima operasi scripted (ms) dihitung dari reports/stack.log dan reports/stack-last.log, dengan satu catatan yang membutuhkan tiga ekstraksi. Ini sampel campuran untuk observasi stack. Beban mesin berbeda dan pengukuran ini tidak mengisolasi ongkos perubahan kode.

| Tahap offline | Awal | Akhir |
|---|---:|---:|
| Klien | 277 | 550,454 |
| Handler | 271,58 | 542,60 |
| Claim / slot / readiness / reserve | N/A | 52,89 / 0,57 / 97,01 / 43,95 |
| Ekstraksi kumulatif | 116,32 | 244,63 |
| Validasi | 0,54 | 0,88 |
| Save termasuk transaksi | 33,29 | 51,65 |
| Transaksi berhasil saja | N/A | 38,23 |

Untuk tujuh POST akhir, median antrean lab 0,014 ms, LiteLLM 101,75 ms, provider 102,14 ms, Gateway 103,333 ms dan tulis audit 48,381 ms. Setiap durasi dilaporkan sendiri. Per kasus a sampai e, kontrol positif memenuhi 7/7, 7/7, 6/6, 6/6 dan 8/8 aturan. Tidak ada hasil model live yang dinilai.

## Hasil tes akhir

| Suite | Lulus | Gagal / skip | Peringatan | Statement | Branch | Gabungan | Kritis |
|---|---:|---:|---:|---:|---:|---:|---:|
| Backend awal | 143 | 0 / 0 | 1 | 98,70% | 94,21% | 97,81% | 98,24% |
| Backend akhir | 203 | 0 / 0 | 1 | 97,61% | 91,07% | 96,29% | 96,08% |
| Gateway awal | 108 | 0 / 0 | 17 | 99,24% | 97,06% | 98,79% | 98,79% |
| Gateway akhir | 109 | 0 / 0 | 17 | 99,24% | 97,06% | 98,79% | 98,79% |

Backend mencakup 85 unit, 116 integrasi dan 2 E2E, termasuk 31 tes penyimpanan serta 39 evaluator. Gateway mencakup 64 unit, 21 kontrak, 17 integrasi dan 7 E2E. Ruff, format, mypy, gate gabungan 90%, kritis 95% dan git diff --check lulus. Peringatan meliputi socket nonlokal yang sengaja diblokir dan anotasi dependensi. Log akhir di reports/verify-release.log, reports/store-last.log, reports/q.log, reports/stack-last.log, reports/bench-off-final.log dan ../local-llm-gateway/reports/bench-final.log.

Satu pengulangan antara menghasilkan 202 lulus dan satu kegagalan test_mapping untuk upstream incompatible. Backend mengembalikan 503 sebelum POST mencapai stub. Akar masalah temporer tidak terbukti. Assertion diperkuat dengan pengecekan gateway_configuration_error. Uji tunggal dan suite penuh lulus tanpa mengubah batas waktu. Bukti kegagalan di reports/verify-last.log. Hasil ini tidak menghapus risiko fluktuasi lokal.

Keandalan offline dan evaluator PASS. Keputusan Gemma BLOCKED. Integrasi live FAIL pada kasus pertama. Kualitas Gemma NOT RUN.

## Pemeriksaan yang dapat diulang

Dari AI-Backend, jalankan `make verify`, `make test-store`, `make verify-quality`, `make verify-offline-stack`, `make benchmark-local BENCH_ARGS=--offline`. Pada laptop lain dengan Ollama lokal dan digest tersebut, jalankan `make benchmark-local` sekali. Lihat [README](../README.md) untuk port, batas, mode dan cara menjalankan smoke tersendiri.

Laporan mesin lokal berada di reports/diagnosis.{json,md}, reports/benchmark-*.{json,md}, reports/stack-{offline,ollama}.json, reports/quality-{controls,live}.{json,md}. Hasil tes dan cakupan ada di reports/junit.xml dan reports/coverage.json masing-masing service. Angka suite mencakup subset test-store dan verify-quality. Laporan lokal diabaikan Git.


---

# Arsip untuk 31e6635 sebelum perubahan kuota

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
