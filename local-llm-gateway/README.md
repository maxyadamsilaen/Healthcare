# local-llm-gateway

[**Menghubungkan aplikasi saya**](docs/client-integration.md) · [Arsitektur](docs/architecture.md) · [Matriks tes](docs/test-matrix.md) · [Verifikasi](docs/verification.md)

Gunakan `LLM_GATEWAY_BASE_URL=http://127.0.0.1:8000/v1`, `LLM_GATEWAY_API_KEY` dari key service di .env, dan `LLM_MODEL=chat-auto`. Kirim model serta messages ke POST chat/completions. Aplikasi mengurus konteks dan keputusan lanjutan.

## Mulai dari nol

macOS Intel/Apple Silicon atau Linux dengan Docker Compose v2 aktif, Make, curl dan Python 3 dengan pip atau uv. Di Windows gunakan WSL2 dan integrasi Docker Desktop. Siapkan internet untuk unduhan pertama saja. Dari root proyek jalankan berikut.

```sh
make doctor
make demo
make compare
make demo-clients
make trace TRACE_ID=salin-uuid-demo
make trace CLIENT=b TRACE_ID=salin-uuid-demo-clients
```

Jalur utama memakai Python 3.11 host di .venv, uv.lock, dbmate 2.39.0 di .tools, PostgreSQL 17 dalam Compose, fixture lokal dan satu Uvicorn. Bootstrap menjaga .env yang ada, mode 0600. Setelah readiness, contoh keluaran memuat `mode=offline simulated=true model=synthetic-small`. Swagger di http://127.0.0.1:8000/docs. Liveness /health dan readiness /health/readiness tidak melakukan inferensi. `make down` menghentikan proses lab dan database tanpa menghapus volume. Jangan gunakan ulang password volume yang berbeda.

### Konfigurasi

Edit config/clients.example.yaml untuk menambah service dengan id unik, key berupa nama environment misalnya CLIENT_C_KEY, active, audit dan aliases. Buat secret dengan `printf 'CLIENT_C_KEY=%s\\n' "$(openssl rand -hex 24)" >> .env` hanya sekali lalu export CLIENT_C_KEY dari .env sebelum restart. Untuk Compose tambahkan referensi environment yang sama pada api. A mendapat chat-auto/fast/smart, B hanya auto/fast. Izin alias mencakup semua kandidat. Ubah daftar target di config/models.offline.yaml atau models.ollama.yaml, naikkan version, jalankan ulang demo terkait. Client tetap sama. Prioritas angka kecil dahulu, nilai sama diacak. Alias hanya dapat menunjuk ID deployment langsung. Untuk provider baru perluas allowlist dan pemetaan URL di policy dan settings, tambahkan adapter untuk protokol lain dan uji transport terisolasi sebelum digunakan.

### Ollama lokal

Gunakan `ollama list`. Konfigurasi saat ini memakai gemma3:4b dan llama3.1:latest. Jika belum ada, instal manual dengan `ollama pull gemma3:4b` dan `ollama pull llama3.1:latest`. Untuk RAM kecil pilih dua tag berbeda misalnya qwen3:1.7b dan qwen3:4b, sesuaikan caps dan context dengan hasil ollama show. Jangan gunakan tag cloud. Jalankan `make demo-ollama` kemudian `make demo` untuk kembali offline. Ollama di host memakai 127.0.0.1:11434. Jalur ini tidak menjalankan fixture. Tidak perlu menghapus model atau volume.

### Alternatif semua container

```sh
make bootstrap
make down
docker compose -f compose.yaml -f stack.yaml --profile offline up --build -d --wait
make compare
docker compose -f compose.yaml -f stack.yaml --profile offline stop
MODE=ollama docker compose -f compose.yaml -f stack.yaml up --build -d --wait
docker compose -f compose.yaml -f stack.yaml --profile offline stop
```

Dalam Compose, db dan fixture memakai DNS internal. Port host hanya loopback. host.docker.internal diarahkan lewat host-gateway di Linux. Bila Ollama hanya mendengarkan loopback host dan bridge tidak dapat menjangkaunya, pakai jalur native atau container Ollama pada jaringan privat dengan alias host.docker.internal dan volume khusus, tanpa publikasi port. Jangan buka listener ke internet. Jaringan fixture internal. Bridge lab diperlukan untuk port host. Jalur native membatasi URL lewat allowlist dan HTTPX tanpa proxy. Suite wajib membatasi socket ke loopback.

### Uji dan diagnosis

`make test-unit` tanpa layanan, `make test-integration`, `make test-e2e`, `make demo-failover`, `make demo-concurrency` atau `make verify`. Verify mengganti hanya testdb tmpfs setelah pemeriksaan identitas. Jangan menjalankannya bersamaan dengan tes lain. Hasil di reports/. Bila port 8000/8111 atau 55432/55433 terpakai, periksa make doctor dan hentikan hanya lab sendiri. Lihat .run/gateway.log, .run/fixture.log dan docker compose logs db. Saat 429 periksa kuota, saat 504 kurangi output atau sesuaikan timeout profil CPU, saat 400 periksa context dan caps. Jika SSE terputus ikuti panduan integrasi.

### Cloud nonaktif

models.cloud_free.example.yaml memerlukan MODE=cloud_free, ALLOW_CLOUD=true, GROQ_FREE_CONFIRMED=true serta GROQ_API_KEY dan OPENROUTER_API_KEY khusus. Tidak ada target Make untuk mengaktifkannya. Periksa dulu paket dan kuota di console. Kandidat LiteLLM groq/openai/gpt-oss-20b, groq/openai/gpt-oss-120b dan groq/qwen/qwen3.8-27b harus diverifikasi ulang. Untuk OpenRouter hanya openrouter/openrouter/free atau openrouter/meta-llama/llama-3.3-70b-instruct:free dalam notasi LiteLLM. YAML menyimpan ID tanpa prefiks provider. Adapter memakai driver kompatibel OpenAI dengan URL eksplisit. Router gratis tidak untuk compare. Tidak mengizinkan add-on atau fallback berbayar. Kuota contoh tiga attempt per deployment per proses termasuk retry, reset saat restart. Tidak ada jaminan tarif atau status paket. Jangan aktifkan bila ragu.

Rujukan [LiteLLM](https://docs.litellm.ai/docs/providers/openai_compatible), [dbmate](https://github.com/amacneil/dbmate), [Ollama](https://ollama.com/library/qwen3), [Groq](https://console.groq.com/docs/rate-limits), [OpenRouter](https://openrouter.ai/docs/guides/routing/model-variants/free).

Untuk laporan live terpisah, jalankan `make test-live` hanya setelah mode Ollama siap. Tes ini memakai model lokal dan menulis reports/live.xml. Suite wajib tidak memilih tests/live.

## Profil satu model dan integrasi lokal

`make serve-ollama-fast` menjalankan migrasi dan satu Gateway Ollama pada 8000. Profil server fast mengaktifkan hanya small (gemma3:4b di YAML), menjaga referensi alias lain, dan membatasi deadline sampai 45.000 ms. Tidak ada inferensi saat startup. chat-smart tidak ditampilkan karena large tidak aktif. Gunakan `make demo-ollama` untuk profil dua model lama atau `make demo` untuk kembali offline. Perintah ini mengelola proses demo milik proyek. Untuk menghindari port demo yang sedang dipakai, `make serve-test-offline` memakai testdb, port Gateway 18000 dan fixture 18111. Hentikan dengan `make stop-test-offline` sebelum `make verify`. Jangan reset database saat tes lain aktif.

### Readiness

Target awal kosong. GET /health hanya memeriksa proses. GET /health/readiness meminta pemeriksaan DB dan provider baru, tanpa inferensi. Pemeriksaan yang tumpang tindih berbagi satu hasil lewat lock dan nomor generasi. GET /v1/models dan routing memakai snapshot maksimal lima detik lalu memperbaruinya sebelum memakai target. Periksa alias melalui key sendiri karena readiness global cukup dengan satu deployment sehat. Gagal global mengosongkan hasil dan memberi 503. Error satu target hanya mengeluarkan target itu. Coba readiness lagi setelah dependency pulih.

### Kapasitas

Guard membatasi request sampai 262144 byte HTTP, termasuk transfer tanpa Content-Length. HTTP 422 body_limit berbeda dari HTTP 400 context_length_exceeded. Untuk setiap kandidat, estimasi lokal mengambil panjang UTF-8 JSON ringkas dari messages, tools, tool_choice dan response_format termasuk schema sekali. Bagi tiga dan bulatkan ke atas, tambah delapan token per pesan serta delapan token pembingkai. Margin tambahan 10% dibulatkan ke atas ditambah 32 token. Reservasi keluaran memakai max_tokens atau 256 bila tidak ada. Jumlah ini harus muat di context kandidat (4096 untuk Gemma pada lab). Periksa konteks Ollama saat memuat model dengan ollama ps. Ini perkiraan tanpa unduhan tokenizer. Bahasa, karakter khusus dan template model dapat mengubah jumlah aktual. Tidak ada pemotongan. Caller perlu membatasi output bila ingin batas eksplisit.

Fixture json_schema membuat nilai deterministik dan memeriksa Draft 2020-12. Mendukung objek, properti wajib, array homogen, minItems dan maxItems, tipe primitif, kombinasi tipe dengan pilihan pertama, dan enum primitif. Maksimal kedalaman 12, 16 item per array, 256 simpul hasil dan 32768 byte. Fitur lain termasuk referensi ditolak. Hanya untuk verifikasi struktur dengan simulated=true.
