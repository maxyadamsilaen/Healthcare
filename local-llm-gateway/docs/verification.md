# Verifikasi Gateway cloud

1 Januari 2027 WIB, main 0d2577a0ad3823047d5cb4799f30af0e3213207d ditambah perubahan lokal. Baseline terisolasi 109 lulus, 17 warning. Python 3.11.18, LiteLLM 1.116.0, OpenAI SDK 2.54.0 dan PostgreSQL 17.12.

UV_OFFLINE=1 LAB_TEST_PORT=55452 make -C local-llm-gateway verify lulus 168 tes unik (68 unit, 21 kontrak, 72 integrasi, 7 E2E). Nol gagal atau skip. 32 peringatan dari Pydantic terkait tipe SDK dan pytest-socket pada uji larangan koneksi. Ruff, format, mypy lulus. Statement 99,21%, branch 96,07%, gabungan dan kritis 98,61%. Compose config lulus. Migrasi baru dijalankan dua kali pada database tes terisolasi dan salinan baseline di port 55450. Seluruh 75 baris audit lama tetap identik di kolom asal, provider lama NULL.

Kedua adapter lolos pemeriksaan HTTP dengan transport intersepsi. Sesi verify-stack-test di backend membuktikan 14 POST ke stub HTTP lokal, 14 baris audit dan nol audit hilang. Uji batas sesi mencegah kiriman ke-11. Tidak ada panggilan inferensi eksternal. Gemini live BLOCKED karena konfirmasi Free Tier dan kredensial server belum tersedia. OpenAI live NOT RUN. Biaya, latensi vendor dan validitas model pada akun belum terukur. Lihat [matriks](test-matrix.md) dan [laporan stack](../../AI-Backend/docs/verification.md).

## Inventaris referensi lama setelah migrasi

Pencarian mencakup nama provider, profil, port lama, offline, mock dan fixture. Daftar lokasi per baris untuk checkout lokal tersimpan di AI-Backend/reports/cloud-inventory.txt. Referensi tersisa berada dalam kelompok berikut.

- SQL 001/002 dan kompatibilitas 003, serta klien yang membaca asal replay historis. Tidak ada insert baru untuk asal lama.
- Pemeriksaan penolakan konfigurasi usang di doctor, settings dan stack.yaml. HF_HUB_OFFLINE mencegah unduhan.
- Tes penolakan, regresi, mock HTTP, direktori tests/fixtures dan pemanggilan lab khusus tes, serta pengaturan fixture pytest.
- README untuk daftar perintah pensiun, laporan arsip kedua service dan prompt lama di root. Arsip tersebut tidak dipakai runtime.

---

## Arsip sebelum migrasi

Bagian di bawah menyimpan bukti historis. Profil, instruksi, perintah dan kesimpulannya tidak berlaku untuk runtime sekarang. Prompt Codex_Local_LLM_Gateway.md di root juga merupakan acuan historis.

# Verifikasi lokal

31 Desember 2026, macOS Intel RAM 8 GB. Proses host Python 3.11.18 dari uv 0.14.0, Docker Desktop Engine 27.4.0 dan Compose 2.31.0, PostgreSQL 17.12 dalam Docker, dbmate 2.39.0. LiteLLM 1.116.0, OpenAI 2.54.0, FastAPI 0.170.8, Uvicorn 0.58.0, HTTPX 0.29.0, asyncpg 0.32.0. Versi dependency lengkap di uv.lock.

## Suite wajib offline

`make doctor` mendeteksi kedua model. `make verify` menjalankan Ruff check dan format, mypy atas 12 modul sumber dengan check_untyped_defs dan tanpa menelusuri implementasi dependency, testdb baru di tmpfs, dua kali dbmate migrate, pytest dengan pembatas socket dan quality gate. Hasil akhir 87 lulus, 0 gagal dan 0 skip dalam 138,97 detik untuk pytest. Ada 17 peringatan terkait TypedDict ReadOnly dari Pydantic dan uji pemblokiran socket ke alamat dokumentasi. Tidak ada inferensi cloud. Hasil mock tidak mengukur kualitas model.

| Kelompok | Lulus |
|---|---:|
| Unit | 50 |
| Kontrak HTTP | 21 |
| Integrasi | 9 |
| E2E | 7 |

| Cakupan | Line | Branch | Gabungan | Ambang |
|---|---:|---:|---:|---:|
| Seluruh src/gateway | 99,31% | 97,22% | 98,89% | 90% |
| Policy, engine, API, audit, SDK dan settings | 99,18% | 96,95% | 98,70% | 95% |

Artefak di reports/junit.xml, reports/coverage.json, reports/coverage.xml dan reports/html/index.html. Log sesi verifikasi di reports/verify.log. Streaming, disconnect, empat bentuk interupsi dan konkurensi diulang tiga kali. Skenario trace paralel membuktikan 30.000 token input, 6.000 output, USD 0,18 simulasi.

- `make demo-failover` lulus dengan trace tes 6e54bf89-c242-4fa7-9c51-686c96dccd24. Satu UUID dengan 429, timeout dan sukses. USD 0,06 simulasi.
- `make demo-concurrency` lulus tiga kali. Contoh trace tes 866c9d11-7c98-4719-a8c0-d659a4ce840c. Tujuh inferensi aktif, lima checkout, dua menunggu, tujuh baris unik. Ini eksperimen pool lokal, tidak menentukan kapasitas produksi.
- Trace tes bersifat sementara. Verify membuat ulang testdb dan menghentikan testdb menghapus isi tmpfs. Untuk trace persisten pakai demo.
- Kegagalan awal yang ditangani meliputi Docker daemon belum aktif, mount init tidak bisa dieksekusi, jaringan internal tidak dapat diakses dari host, impor SDK saat mesin sibuk, deduplikasi fallback terlalu dini dan content null yang dihapus SDK. Demo failover terpisah pernah menerima HTTP 429 saat uji model besar berjalan bersamaan. Ulangan terisolasi dan suite penuh lulus. Hindari menggabungkan percobaan beban pada mesin kecil.
- Jalur yang diverifikasi memakai Uvicorn host dan Docker Compose untuk PostgreSQL. Konfigurasi stack.yaml diperiksa dengan docker compose config -q. Build seluruh service dalam container belum diuji. Tidak ada perubahan remote atau pengunduhan bobot model.

## Provider

Cloud sengaja tidak diaktifkan. MockTransport memeriksa URL, header autentikasi sintetis dan model untuk Groq serta OpenRouter. Ini tidak memverifikasi ketersediaan model, harga, akun maupun kuota aktual.

Pada percobaan Ollama awal, trace 44875cdf-f814-4c36-ba0e-6c5ce06e51ed menghasilkan satu request sukses gemma3:4b dengan dua attempt, 18 token input dan 17 output setelah timeout pertama. Perbandingan Gemma juga sukses sendiri dengan satu attempt. Model llama3.1:latest melampaui deadline awal 360 detik. Profil CPU kemudian dinaikkan menjadi 600 detik, maksimal 540 detik per attempt, output demo empat token.

Percobaan kedua `make demo-ollama` setelah testdb dihentikan berhasil untuk teks gemma3:4b (trace 695fbea9-68cd-4397-9be5-5a6d9f349ce9), SSE selesai (b1430c64-3202-4713-a24a-abdd4140b7bd), dan bagian Gemma pada perbandingan (0db3994e-303e-478d-aca9-0ea784041119, 18 input dan 4 output, sekitar 4,1 detik). Masing-masing satu attempt. llama3.1:latest kembali gagal HTTP 504. SQL menunjukkan dua timeout dalam sekitar 600,72 detik pada trace 728e5efb-5a52-4f2d-bec0-1e1ee1843cbb. Proses Gateway tidak lagi menjawab setelah percobaan itu. Penyebab di tingkat OS belum dikonfirmasi. Tidak ada klaim perbandingan dua model sungguhan berhasil. Untuk mencoba lagi, pilih model lebih kecil yang sudah tersedia atau pasang manual, perbarui config/models.ollama.yaml lalu jalankan make demo-ollama. Marker live belum dijalankan terpisah. Kembali ke mode simulasi dengan make demo.

## Demo akhir

`make demo` memulai Gateway offline dengan proses terpisah dari sesi pemanggil. Sebelumnya proses ikut berhenti saat sesi perintah ditutup. Launcher kini menggunakan start_new_session. Setelah perubahan launcher, readiness dan Swagger HTTP diperiksa ulang dari sesi terpisah. Contoh curl, blok HTTPX dan OpenAI SDK dari docs/client-integration.md berhasil. Ruff check dan format lulus kembali.

- `make trace TRACE_ID=8ae2ade0-eb92-4c3c-a8bc-45b9d1fe89fa` menunjukkan satu request, satu attempt, 10.000 input dan 2.000 output, USD 0,06 simulasi.
- `make compare` berhasil ke synthetic-small dan synthetic-large, satu attempt masing-masing, simulated=true, tanpa fallback.
- `make demo-clients` memakai trace 00aa89c0-d53c-4635-90bf-dcd03329c248. Dua ID berbeda dan setiap principal melihat tepat satu baris. B mendapat 403 untuk alias terlarang langsung dan dalam fallback. Detail A bagi B menghasilkan 404.
