# Bangun satu LLM Gateway generik untuk berbagai aplikasi lokal

Kamu adalah Codex, senior Python backend engineer yang bertanggung jawab atas implementasi dan pengujian. Bangun **satu service LLM Gateway mandiri** bernama `local-llm-gateway` di mesin lokal saya. Selesaikan dalam satu penugasan end-to-end. Tulis kode, pasang dependensi terisolasi, jalankan migrasi, hidupkan service, uji, perbaiki kegagalan dan serahkan hasil yang dapat dijalankan ulang.

Saya memiliki aplikasi dan logika bisnis sendiri. Perlakukan semua pemanggil sebagai client eksternal. Implementasi harus dapat dipakai dari backend, CLI, worker, atau program apa pun yang bisa mengirim HTTP. Saya tidak perlu memberi tahu kamu jenis bisnis, skema database atau alur kerja aplikasi saya untuk menyelesaikan proyek ini.

Langsung kerjakan sampai selesai. Jangan berhenti pada desain, scaffolding, atau daftar pekerjaan. Jangan menunggu persetujuan antarbagian untuk langkah rutin dalam ruang lingkup ini. Bila ada hambatan eksternal, lanjutkan semua pekerjaan independen, coba pemulihan yang aman dan laporkan bagian yang belum terverifikasi. Jangan mengarang hasil.

## Batas tanggung jawab

| Pemilik | Tanggung jawab |
|---|---|
| Aplikasi pemanggil, di luar proyek | Menyiapkan prompt dan konteks, mengelola pengguna akhir, mengakses data bisnis, menentukan alur kerja, menjalankan fungsi yang diminta model, dan memakai jawaban model. |
| Gateway, satu-satunya produk yang dibangun | Menerima satu permintaan inferensi, mengautentikasi service, memvalidasi kontrak, memilih deployment, mengendalikan batas waktu dan percobaan, meneruskan request, menormalkan hasil serta mencatat penggunaan. |
| Provider | Menjalankan model yang dipilih. Untuk pengujian offline, gunakan server HTTP tiruan yang terisolasi. |

Gateway stateless terhadap isi percakapan. Tidak ada penyimpanan riwayat, pengambilan dokumen, database bisnis, orkestrasi tugas, eksekusi fungsi, penyisipan prompt domain atau pemilihan model berdasarkan kata kunci dalam pesan. Jangan membangun aplikasi konsumen, frontend, chatbot, dashboard, atau service bisnis kedua. Script contoh harus pendek, berada di `examples/` atau `scripts/`, dan tidak menjadi dependensi runtime Gateway.

Gunakan kontrak Chat Completions sebagai format HTTP generik untuk inferensi teks. Nama endpoint tidak mengharuskan aplikasi berupa chat. Pengguna dapat mengirim satu permintaan tanpa sesi atau mengirim sendiri seluruh konteks. Jangan menambah API per kasus bisnis. Fitur lain seperti audio dan gambar berada di luar cakupan implementasi ini.

## Sasaran yang harus bisa saya demonstrasikan

- Menghubungkan aplikasi baru cukup dengan base URL, API key service dan alias model. Menambahkan client atau mengubah pemetaan alias hanya melalui konfigurasi dan restart terkontrol, tanpa perubahan pada source code Gateway.
- Memanggil endpoint yang sama melalui curl, HTTPX dan OpenAI Python SDK. Request minimal cukup berisi `model` dan `messages`. Semua metadata khusus Gateway bersifat opsional.
- Membandingkan dua model melalui dua request terpisah yang dikirim script contoh. Satu request inferensi hanya memilih satu target awal. Gateway tidak mengirim setiap prompt ke semua model.
- Menunjukkan routing, retry, failover, fallback, output JSON terstruktur, SSE, dan penanganan stream putus tanpa menduplikasi teks atau fragmen tool call.
- Menunjukkan dua service dengan key berbeda memakai satu Gateway serentak, masing-masing dengan daftar alias dan audit terisolasi. Telusuri satu trace, beberapa request dan semua percobaan provider di PostgreSQL.
- Menjalankan semua tes wajib tanpa akun cloud, API key eksternal, GPU, atau biaya inferensi. Menjalankan dua model lokal sungguhan jika sudah terpasang. Bedakan hasil simulasi dan hasil inferensi sungguhan secara eksplisit.

## Batas kerja dan biaya

Kerjakan hanya di proyek lokal mandiri bernama `local-llm-gateway`. Periksa direktori aktif, instruksi proyek, status Git bila tersedia, Python, Docker Compose, port, dan sumber daya lokal sebelum mengubah apa pun. Jika direktori aktif adalah proyek khusus ini, gunakan langsung. Jika berada di direktori kerja biasa, buat subdirektori baru. Jika workspace adalah repository lain atau perusahaan, jangan mengubah repository itu. Gunakan direktori terpisah yang diizinkan. Pertahankan perubahan pengguna, hindari menimpa berkas yang tidak dikenal, dan jangan melakukan commit, push, PR, deploy, atau perubahan di Notion, GitHub maupun AWS.

Gunakan pola arsitektur dari studi RevComm di bawah sebagai spesifikasi mandiri. Tulis implementasi orisinal. Tidak perlu membuka repository privat atau PDF. Jangan menyalin kode internal, konfigurasi, kredensial, data pelanggan atau identitas perusahaan. Semua contoh memakai data sintetis. Jangan mengakses profil AWS, keychain, atau file rahasia milik proyek lain.

Anggaran layanan model adalah **Rp0**. Instalasi paket dan image publik yang diperlukan boleh dilakukan di lingkungan proyek. Jangan mendaftar layanan, mengaktifkan billing, membeli kredit, memakai API berbayar, atau mengirim prompt ke internet selama pengerjaan. Jangan mengunduh bobot model berukuran besar secara otomatis. Pertahankan semua volume, database dan model Ollama pengguna. Batasi penghapusan data ke resource sementara khusus tes yang kamu buat sendiri. Hanya kelola container milik lab. Gunakan nama resource Compose khusus proyek. Jangan memakai perintah pembersihan global.

## Arsitektur dan stack

Ikuti pola service Gateway pada studi RevComm. Implementasikan dengan stack berikut untuk berjalan lokal.

- Satu aplikasi FastAPI pada `127.0.0.1:8000` di host dengan satu API publik. Gunakan Python 3.11, FastAPI, Starlette, Uvicorn, Pydantic v2, pydantic-settings, PyYAML safe loader dan HTTPX. Gunakan satu proses Uvicorn secara default agar ukuran pool dan batas per proses mudah diamati.
- Gunakan LiteLLM **Python SDK** di adapter lewat `await litellm.acompletion(...)`. Buat port untuk completion non-stream dan pembukaan stream. Gateway mengendalikan pemilihan target melalui aturan Python dan YAML. Jangan memakai LiteLLM Proxy, LiteLLM Router atau LLM tambahan untuk memilih target. Gunakan OpenAI Python SDK untuk contoh client dan contract test.
- Gunakan PostgreSQL 17 hanya untuk audit serta pemakaian model. Gunakan `asyncpg` dan SQL berparameter. Migrasi SQL berversi memakai dbmate melalui job terpisah sebelum aplikasi siap. Pisahkan role migrasi dan runtime, batasi hak akses runtime. Database pengujian harus terisolasi dari database demo.
- Gunakan Docker Compose, Dockerfile non-root, `uv`, `pyproject.toml`, lockfile yang benar-benar dihasilkan, pytest, pytest-asyncio, pytest-cov, Ruff dan mypy atau Pyright.
- Susun `src/gateway/` dengan lapisan `domain` untuk model dan aturan, `usecase` untuk koordinasi request, `infrastructure` untuk adapter serta persistensi, `interface` untuk FastAPI, kontrak dan SSE. Domain tidak mengimpor FastAPI, LiteLLM atau koneksi database. Injeksikan provider, clock, RNG, sleeper, logger dan repository untuk tes. Gunakan lifespan untuk membuka, memakai ulang dan menutup client, pool serta task.
- Letakkan file lain di `config/`, `migrations/`, `examples/`, `scripts/`, `tests/{unit,contract,integration,e2e,live,fixtures}/` dan `docs/`. Server tiruan adalah fixture HTTP untuk tes dan demo offline. Jangan menjadikannya aplikasi kedua yang harus hidup dalam mode model sungguhan.
- Adaptasi lokal menggantikan EKS, Bedrock, RDS Proxy dan Aurora dengan Compose, Ollama serta PostgreSQL. Gunakan log JSON, metrik lokal dan SQL untuk observabilitas. Jangan mewajibkan Langfuse, Datadog, Redis, OpenSearch, akun cloud, atau layanan tambahan. Jelaskan perbedaan dari pola acuan di dokumentasi.

Periksa signature paket sesuai versi yang terpasang dan kunci versi kompatibel. Verifikasi dengan tes HTTP bahwa adapter tidak mengganti tujuan secara diam-diam. Pastikan mode Ollama cukup dijalankan dengan Gateway, PostgreSQL dan Ollama setelah migrasi selesai.

## Mode eksekusi dan provider

Sediakan konfigurasi yang jelas dan dapat direproduksi. Gunakan nama mode berikut di CLI, README, log, dan pengujian.

| Mode | Perilaku |
|---|---|
| `offline`, default | Jalankan server tiruan lokal yang kompatibel dengan OpenAI Chat Completions, dua ID model berbeda, respons terprogram, SSE, tool calls dan skenario kegagalan. Panggil lewat adapter LiteLLM asli dengan base URL eksplisit ke server lokal. Seluruh demo dan tes wajib harus berjalan dalam mode ini setelah instalasi. |
| `ollama` | Panggil dua model chat sungguhan, misalnya `qwen3:1.7b` dan `qwen3:4b`, melalui LiteLLM dan Ollama lokal. Sediakan pilihan tag yang bisa diganti di YAML. Periksa model yang terpasang dan kemampuan model yang dibutuhkan request sebelum demo. Gunakan hanya model lokal, tolak tag cloud. |
| `cloud_free`, opsional | Sediakan konfigurasi dan adapter untuk Groq Free dan OpenRouter gratis. Jangan aktifkan atau panggil keduanya saat mengerjakan proyek. |

- Server tiruan hanya menggantikan provider. Ia menerima HTTP melalui adapter LiteLLM asli, memvalidasi payload, mengembalikan ID model sesuai request serta mendukung respons teks, structured output, fragmen tool call, SSE bertahap, timeout dan error terkontrol. Jalankan FastAPI, LiteLLM dan PostgreSQL sungguhan saat demo. Tandai hasil tiruan dengan `simulated=true`. Jangan membuat cabang kode bisnis atau jawaban tetap di Gateway untuk meloloskan tes.
- Untuk Ollama, dukung Ollama di host dari proses lokal serta dari Compose pada macOS, Windows dan Linux. Dokumentasikan alamat host versus alamat container, pilihan container Ollama lokal bila perlu, perintah pull manual, pemeriksaan model, dan cara memilih model lebih kecil. Jangan membuka port publik. Jika dua model belum tersedia, nyatakan model mana yang hilang. Jangan mengaku menguji model asli menggunakan respons tiruan.
- Untuk Groq, berikan contoh ID LiteLLM `groq/openai/gpt-oss-20b`, `groq/openai/gpt-oss-120b` dan `groq/qwen/qwen3.8-27b` sebagai kandidat yang harus diverifikasi ulang. Model Groq tidak membuktikan jenis paket akun. Wajib ada mode cloud eksplisit, flag izin, pengakuan pengguna bahwa akun Groq masih Free, dan key khusus dari environment. Jika ragu, jangan kirim request.
- Untuk OpenRouter, izinkan hanya ID katalog dengan akhiran `:free` yang masuk allowlist atau router gratis `openrouter/free` dengan prefix LiteLLM yang sesuai. Larang paid fallback, add-on berbayar dan target yang disuplai client. Jangan memakai router acak untuk perbandingan dua model yang harus berbeda. Pakai kuota konservatif yang dapat dikonfigurasi per proses untuk demo cloud, termasuk retry. Jangan menjanjikan tarif permanen.
- Mode offline dan Ollama tidak boleh berpindah ke cloud, sekalipun ada API key di environment. Batasi endpoint provider ke daftar konfigurasi tepercaya. Tolak override URL, key, header autentikasi, provider, alias fisik dan parameter tambahan tak dikenal dari request publik. Matikan telemetri eksternal, pengambilan katalog harga jarak jauh dan retry implisit yang dapat menimbulkan trafik tersembunyi. Terapkan sebelum import SDK jika diperlukan. Uji pembatasan koneksi keluar setelah dependency dan image tersedia.
- Buat `.env.example` tanpa rahasia. Bootstrap menghasilkan dua Bearer key acak lokal untuk `client-a` dan `client-b`. Simpan di file lokal yang diabaikan Git dengan izin terbatas. Jangan menimpa key yang sudah ada atau menampilkannya di console dan laporan. Pisahkan kredensial client dari kredensial untuk provider.

## Pemakaian bersama oleh beberapa aplikasi

Buat `config/clients.example.yaml` dengan identitas service, referensi nama environment variable untuk key, status aktif, daftar alias dan hak akses audit sendiri. Tolak key yang dipakai dua identitas berbeda. Principal adalah identitas service hasil autentikasi server. Daftarkan dua principal untuk demo tanpa membuat backend konsumen.

| Principal | Alias yang boleh dipakai | Data yang boleh dibaca |
|---|---|---|
| `client-a` | `chat-auto`, `chat-fast`, `chat-smart` | Penggunaan dan detail request milik A |
| `client-b` | `chat-auto`, `chat-fast` | Penggunaan dan detail request milik B |

- Identitas berasal dari Bearer key. Jangan menerima `client_id`, `tenant_id`, label atau header pilihan pemanggil sebagai bukti otorisasi. Permintaan yang tidak menyebut tenant tetap valid. Bila ada pembatasan akses provider eksternal per principal, terapkan juga ke seluruh kandidat pengganti.
- Izin alias berlaku atas semua deployment yang dikonfigurasi untuk alias itu. Pastikan alias bersama hanya berisi target yang boleh dipakai oleh kedua client, termasuk saat failover dan fallback otomatis. Alias alternatif yang dikirim client untuk fallback wajib lolos aturan akses. Bedakan izin alias dengan capability target.
- Semua query untuk ringkasan, hitung, filter, pagination, detail request dan join ke attempt harus dibatasi oleh identitas autentikasi. Jangan memuat seluruh data untuk difilter setelah query. ID yang sama atau trace yang sengaja disamakan oleh dua service tidak boleh menyatukan data.
- Berikan petunjuk menambah principal ketiga melalui YAML dan environment saja. Buktikan dengan tes yang memuat ulang konfigurasi aplikasi. Tidak boleh ada cabang kode produksi khusus nama client.

## Kontrak HTTP Gateway

Implementasikan subset OpenAI Chat Completions yang konsisten dan dokumentasikan batasnya. Semua endpoint `/v1/` memerlukan Bearer key valid. Gunakan perbandingan secret yang aman. Endpoint health hanya mengungkap informasi operasional minimum.

| Endpoint | Perilaku yang diwajibkan |
|---|---|
| `GET /health` | Status proses, versi aplikasi dan mode, tanpa secret atau panggilan model. |
| `GET /health/readiness` | Validasi registry, koneksi database dan dependency lokal yang diperlukan. Kembalikan 503 bila belum siap. Jangan mengonsumsi kuota inferensi. |
| `GET /v1/models` | Kembalikan daftar alias aktif yang boleh dipakai principal, dalam format daftar model OpenAI. |
| `POST /v1/chat/completions` | Terima permintaan inferensi teks biasa, SSE, definisi tool dan output terstruktur bila capability sesuai. Kembalikan hasil ke client. |
| `GET /v1/usage` | Filter waktu, alias, trace dan status, agregasi request, token, latency dan biaya dengan pagination untuk detail. Isolasi principal wajib. |
| `GET /v1/requests/{request_id}` | Detail request, urutan attempt, keputusan routing dan outcome tersanitasi. ID milik principal lain tidak boleh terlihat. |

Buat dua contract test dari contoh berikut. Request minimal harus berhasil tanpa field tambahan, session ID, header domain, atau konfigurasi khusus aplikasi.

```json
{
  "model": "chat-fast",
  "messages": [
    {"role": "user", "content": "Tulis kata contoh dengan huruf kapital."}
  ]
}
```

Contoh kedua memakai SSE dan metadata opsional. Terima `gateway_options` di body tingkat atas. OpenAI SDK dapat mengirimnya melalui `extra_body`. Pisahkan field tersebut sebelum meneruskan permintaan ke provider.

```json
{
  "model": "chat-auto",
  "messages": [
    {"role": "user", "content": "Sebutkan tiga warna dalam satu kalimat."}
  ],
  "stream": true,
  "stream_options": {"include_usage": true},
  "max_tokens": 256,
  "gateway_options": {
    "client_trace_id": "demo-trace-001",
    "client_request_id": "demo-call-001",
    "caller_app": "sample-client",
    "caller_feature": "stream-test",
    "fallback_strategy": "auto",
    "require_local_processing": true,
    "retry": 1,
    "timeout_ms": 30000,
    "labels": {"purpose": "demo"}
  }
}
```

- Wajibkan model dan daftar pesan tak kosong. Dukung role system, user, assistant dan tool, termasuk assistant dengan content null saat ada tool calls, `tool_call_id`, `tools`, `tool_choice`, `temperature`, batas output, `response_format` dan opsi streaming yang dibutuhkan SDK terpasang. Validasi ukuran body, jumlah pesan, nilai numerik, bentuk definisi fungsi, label, dan opsi yang bertentangan. Jangan diam-diam menghapus fitur wajib.
- Untuk tool calling, Gateway hanya meneruskan definisi dan pesan hasil yang dikirim client, serta mengembalikan `tool_calls` dari model lengkap dengan ID, nama dan argumen. Tool call adalah hasil inferensi yang sah. Jangan mengimpor, mencari atau menjalankan fungsi yang diusulkan model, memanggil URL tool, atau memulai putaran model kedua. Semua keputusan pascarespons berada di sisi pemanggil.
- Untuk `response_format`, dukung JSON object dan JSON Schema pada target yang mendukungnya. Biarkan client menentukan schema. Jangan menambahkan DTO bisnis atau format keluaran khusus aplikasi. Dokumentasikan perilaku bila tidak ada target yang mendukung fitur wajib.
- Tentukan default bila `gateway_options` tidak dikirim. Pakai `auto`, satu retry tambahan untuk error sementara, dan timeout berdasarkan profil server. `require_local_processing=true` memperketat kebijakan. Nilai false tidak bisa membuka cloud jika server melarangnya. `retry` dan `timeout_ms` hanya boleh memperkecil batas server. Tolak nilai yang tidak valid. Batasi metadata pada allowlist, tipe dan panjang yang aman.
- Jaga bentuk respons OpenAI termasuk `id`, `object`, `created`, `model`, `choices`, `finish_reason`, serta `usage` bila diketahui. Sediakan `X-Request-ID` untuk korelasi, kembalikan alias yang diminta dan sertakan `gateway_metadata` berisi request ID, trace, target aktual yang aman, jumlah attempt, status fallback, mode dan status simulasi. Jaga ID dan indeks stabil antar-chunk.
- Sediakan objek error dengan message, type, code, param bila relevan dan request ID. Tetapkan kontrak konsisten untuk 401, 403, 404 alias tidak dikenal, 400 permintaan tidak kompatibel atau konteks berlebih, 422 schema, 429 throttle, 502 upstream gagal, 503 tidak ada target siap dan 504 deadline. Bedakan API key client salah dari autentikasi provider yang gagal. Jangan mengekspos body error mentah, stack trace, secret ataupun isi pesan.

## Registry, routing dan ketahanan

Buat `config/models.offline.yaml`, `config/models.ollama.yaml` dan `config/models.cloud_free.example.yaml`. Validasi dengan Pydantic saat startup. Pisahkan alias publik `chat-fast`, `chat-smart`, `chat-auto` dari target fisik. Gunakan dua model berbeda untuk `chat-fast` dan `chat-smart` dalam perbandingan. Satu deployment dapat dipakai beberapa alias. Setiap deployment memiliki ID unik, provider, model fisik, referensi endpoint dan kredensial, flag aktif, prioritas, scope lokal atau eksternal, capability, kebijakan kuota dan batas waktu. Jangan hardcode nama alias dalam router. Tolak referensi rusak, alias siklik, ID duplikat, mode terlarang atau konfigurasi yang memungkinkan perpindahan ke tujuan tak disetujui.

Urutan pemilihan harus dapat dijelaskan dari log dan diuji secara deterministik.

1. Autentikasi dan validasi. Cari alias persis. Filter izin principal, mode, syarat lokal, readiness, konteks dan capability yang wajib, termasuk tools, streaming dan structured output. Terapkan ulang semua batas untuk setiap kandidat pengganti.
2. Gunakan prioritas konfigurasi, lalu pemilihan di antara varian setara melalui RNG yang bisa diinjeksi. Routing tidak memanggil LLM. Jangan menyamakan `require_local_processing` dengan jaminan geografis suatu region cloud.
3. Retry berarti mengulangi deployment yang sama. Failover berarti mencoba varian setara dengan endpoint atau credential berbeda. Fallback reguler berarti mencoba kandidat lain sesuai kebijakan. Gunakan varian sintetis untuk menguji perpindahan akun tanpa AWS. Jangan menyamarkan dua alias untuk target fisik yang identik sebagai dua model atau sebagai failover berbeda.
4. Terapkan `fallback_strategy=none` untuk melarang perpindahan, `auto` untuk alternatif konfigurasi pada alias yang diminta, dan `specified` untuk daftar `gateway_options.fallback_models` berisi satu sampai tiga alias sesuai urutan client. Validasi seluruh daftar sebelum mencoba. Jangan izinkan loop atau alias tak berizin. Dedup berdasarkan target efektif. Kendalikan retry terpisah dari perpindahan. Catat alasan kandidat dilewati.
5. Gunakan satu pemilik retry di use case Gateway. Nonaktifkan retry otomatis di LiteLLM dan SDK provider yang dipakai, serta pada client contoh dan tes. Verifikasi jumlah panggilan HTTP sebenarnya melalui server tiruan. Default lokal adalah satu retry tambahan per target, maksimal satu failover setara, dua fallback reguler, dan maksimal empat percobaan transport total **termasuk retry** per request. Batas paling ketat yang berlaku menang. Sediakan fixture khusus dengan retry nol dan batas `1 + 3 + 3` untuk menunjukkan pola acuan, tanpa menghabiskan kuota cloud.
6. Ulangi hanya kegagalan sementara seperti koneksi putus, timeout, 429 dan 5xx yang relevan. Hormati `Retry-After`, exponential backoff dan jitter terbatas. Untuk lab, hentikan pada kesalahan izin, input, autentikasi, konteks atau pembatalan. Jangan buat loop antar-alias. Gunakan monotonic clock, timeout tiap attempt dan deadline menyeluruh termasuk waktu menunggu serta streaming. Izinkan timeout lebih panjang untuk CPU lokal. Jangan mulai attempt baru jika budget waktu habis.
7. Dokumentasikan perbedaan ini dari studi RevComm. Acuan memisahkan failover khusus dan fallback reguler serta memakai retry SDK. Lab sengaja memusatkan retry dan memperketat anggaran agar jumlah panggilan bisa diprediksi. Jika semua target gagal, gunakan aturan error akhir yang konsisten, simpan alasan awal dan hasil terakhir dalam audit.

### Streaming yang harus benar-benar bekerja

- Pertahankan dua batas seperti acuan. Gateway boleh berpindah target selama adapter belum mengembalikan iterator. Sesudah iterator tersedia, jangan membuka target lain. Route harus mengambil item pertama sebelum mengirim HTTP 200. Jika pembacaan pertama gagal, kembalikan JSON error HTTP biasa. Tangani iterator kosong atau stream tanpa penutup yang valid sebagai kegagalan.
- SSE memakai `Content-Type: text/event-stream`, tiap event `data: <satu baris JSON>` diikuti dua newline. Pertahankan urutan delta teks, Unicode, fragmen tool call, indeks, finish reason dan chunk usage yang mungkin memiliki `choices=[]`. Sertakan metadata final tanpa menggandakan konten. Akhiri stream sukses dengan `data: [DONE]` tepat sekali. Jangan mengumpulkan seluruh respons sebelum mengirim.
- Sesudah SSE dimulai, jika provider gagal, kirim satu event error tersanitasi jika koneksi masih hidup, tanpa `[DONE]`, retry, atau replay. Bila client putus, hentikan pekerjaan upstream, tutup iterator, lepaskan slot concurrency dan catat `cancelled`. Uji lewat HTTP bahwa client dapat membedakan stream terputus dari selesai normal, termasuk jika fragmen yang diterima baru sebagian argumen tool.

## PostgreSQL, concurrency dan observabilitas

- Gunakan pool `asyncpg` berukuran 1–5 koneksi **per proses Gateway** untuk log. Jangan memegang koneksi selama menunggu model. Batas pool ini tidak membatasi inferensi ke lima request. Gunakan pembatas provider yang berbeda dan dapat dikonfigurasi, minimal tujuh slot untuk skenario offline.
- Buat `llm_gateway.llm_usage_logs` dengan satu baris ringkasan per request yang diterima use case, serta `llm_gateway.provider_attempts` untuk satu baris per percobaan, FK dan unique key `(request_id, ordinal)`. Tambahkan indeks untuk waktu, principal, trace, status dan alias. Gunakan transaksi untuk ringkasan dan detail. Dukung sukses, gagal, partial dan cancelled. Penambahan audit per attempt adalah pengembangan lokal.
- Gunakan `client_trace_id` opsional untuk korelasi beberapa request dari satu service dan `client_request_id` opsional untuk ID panggilan sisi client. Jika tidak disertakan, permintaan tetap berjalan. Buat UUID `request_id` di Gateway sekali per request dan pertahankan sepanjang retry atau failover. Beri ordinal unik per attempt. Gunakan trace otomatis ketika client tidak mengirim trace. ID korelasi tidak memberi hak akses dan tidak membuat request idempoten. Uji propagasi ID saat paralel.
- Catat identitas tepercaya, app, feature, alias, model dan deployment aktual, versi konfigurasi, flag simulasi, alasan perpindahan, klasifikasi error, waktu UTC, durasi total, waktu ke token pertama, jumlah token input/output/cache jika tersedia, dan estimasi USD dengan `Decimal` serta kolom `NUMERIC`. Hindari double counting token cache atau reasoning yang sudah masuk total. Bedakan nilai nol, penggunaan tak dilaporkan, dan harga tidak diketahui. Pisahkan biaya simulasi, estimasi berdasarkan tarif dan tagihan aktual. Jangan mengklaim biaya aktual dari hasil estimasi.
- Gunakan antrean memori terbatas dan beberapa worker async untuk logging best effort. Batasi jumlah task, atur perilaku saat penuh, catat kegagalan secara tersanitasi, ukur jumlah log yang hilang dan lakukan drain berbatas waktu saat shutdown. Jangan memblokir jawaban yang sudah berhasil hanya karena insert gagal. Jelaskan kemungkinan hilangnya data saat proses mati mendadak. Sediakan cara tes menunggu flush secara deterministik.
- Jangan menyimpan isi messages, prompt, output, schema client, argumen tool, key, DSN atau header mentah di log aplikasi, audit, metrik maupun exception. Redaksi juga berlaku untuk error validasi, debug SDK dan upstream. Hanya simpan metadata teknis yang disetujui. Gunakan sentinel unik dalam tes untuk membuktikan konten sensitif tidak muncul.
- Sediakan SQL baca saja berparameter untuk menelusuri satu trace milik satu principal, melihat semua attempt, jumlah error, fallback, token, estimasi biaya, p50/p95 dan penggunaan yang belum lengkap. Hindari penggandaan biaya karena join. Bedakan latency Gateway, latency provider, waktu ke token pertama dan rentang waktu trace dengan request paralel.

## Suite pengujian wajib

Kualitas test adalah prioritas utama saya. Tulis tes bersama implementasi, jalankan sungguhan, baca failure, perbaiki akar masalah dan ulangi sampai hijau. Jangan mengganti tes gagal dengan skip, xfail, assert longgar, hardcode jawaban produksi, atau menurunkan ambang coverage. Jumlah test ditentukan perilaku yang harus dibuktikan. Buat `docs/test-matrix.md` yang memetakan setiap skenario penting ke nama file dan test konkret.

### Unit test yang terisolasi

Unit test tidak memerlukan Docker, PostgreSQL, internet, bobot model, ataupun API key. Pakai pytest parametrization, fake clock, fake sleeper, seeded RNG, async iterator terkontrol, dan spy pada port eksternal. Mock di batas dependency, pertahankan logika yang sedang diuji. Gunakan assertion untuk hasil dan efek samping, termasuk urutan target, jumlah call serta nihilnya call yang dilarang.

| Area | Kasus minimum yang wajib dibuktikan |
|---|---|
| Konfigurasi | Default offline, prioritas konfigurasi, YAML rusak, ID duplikat, alias tak dikenal, referensi putus, siklus, missing credential saat mode membutuhkan, invalid timeout dan limit. |
| Autentikasi dan isolasi | Key hilang, salah, valid, dinonaktifkan atau duplikat, perbedaan 401/403/404, label palsu, daftar alias sesuai izin, akses audit lintas client, dan sanitasi secret dalam respons maupun log. |
| Kendali biaya | Key cloud tersedia di environment saat mode offline, override endpoint, fallback eksternal tersembunyi, tag cloud Ollama, ID OpenRouter berbayar, add-on berbayar, akun Groq belum dikonfirmasi dan kuota habis. Pastikan target terlarang menerima nol panggilan. |
| Request/response | Pesan kosong, role salah, batas parameter, tool calls, schema JSON valid dan invalid, field tambahan terlarang, pemetaan format, metadata, dan error yang aman. |
| Routing | Alias exact, deployment nonaktif, kemampuan tools/streaming/schema tidak cocok, local-only, kandidat setara, prioritas dan urutan YAML, hasil pemilihan dengan RNG terkendali, deduplikasi dan nol kandidat. |
| Retry dan fallback | Sukses pertama, 429 lalu sukses, Retry-After melebihi deadline, timeout, koneksi gagal, 5xx, 4xx permanen, none/auto/specified, budget setiap lapisan, semua gagal, cancelled saat backoff dan pencegahan retry berlapis. |
| Streaming | Kegagalan membuka, iterator kosong, gagal saat pembacaan pertama, error sesudah teks, Unicode, banyak fragmen tool call, stream tool-only, usage terakhir kosong, metadata akhir satu kali, penutupan upstream dan client disconnect. |
| Usage dan biaya | Token nol vs null, cache termasuk total, reasoning termasuk output, harga hilang, matematika Decimal, kebijakan pembulatan, usage parsial, tidak ada penghitungan ganda dari percobaan gagal. |
| Logging async | Queue penuh, insert timeout, flush, drain saat shutdown, worker gagal, callback bersih, log tidak mengubah hasil inferensi yang sudah sukses dan tidak ada task bocor. |
| Penerusan tool call | Definisi dan ID diteruskan utuh, pesan hasil tool dari client, beberapa fragmen argumen, tool-only, tidak ada eksekusi fungsi di server dan tidak ada putaran tambahan dari Gateway. |
| Independensi aplikasi | Request minimal tanpa opsi, dua prompt dengan isi dan bahasa berbeda memakai aturan routing yang sama bila konfigurasi dan parameter teknis sama, tidak ada injeksi system prompt atau konteks lama dan tidak ada penggabungan state antar-request. |
| Korelasi dan audit | Trace sama di dua principal, beberapa request satu trace, satu request dengan beberapa attempt, filter pagination, atribusi yang tepat dan jumlah biaya tidak terduplikasi. |

Uji perintah perbandingan ketika salah satu target gagal. Hasil target lain tetap tersedia. Verifikasi jalur sukses memakai dua ID model aktual yang berbeda dengan fallback dimatikan, sehingga hasil yang dibandingkan jelas.

Tambahkan property-based test untuk invariants penting dengan Hypothesis atau generator deterministik yang setara. Buktikan jumlah attempt tidak melebihi budget, kandidat yang melanggar kebijakan tidak pernah terpilih, tidak ada replay setelah stream terkunci, dan atribusi token nonnegatif. Jangan gunakan jeda waktu nyata untuk menyinkronkan tes konkurensi.

### Contract test, integration test dan end-to-end

- Pakai OpenAI SDK asli untuk memanggil endpoint Gateway. Uji chat non-stream, SSE, tools, structured output, list models, auth, format error, dan metadata. Gunakan server HTTP sungguhan untuk test streaming bertahap, first byte dan disconnect. Tes ASGI in-process saja tidak membuktikan perilaku jaringan.
- Jalankan adapter LiteLLM asli terhadap server lokal tiruan. Rekam permintaan yang diterima server tiruan dan periksa model, header yang diperbolehkan, payload, jumlah retry serta tidak adanya field privat. Untuk adapter Groq dan OpenRouter gunakan mock transport HTTP yang memblokir egress, periksa pemetaan provider sesuai versi terkunci.
- Gunakan PostgreSQL sungguhan di database tes baru. Terapkan migrasi dari nol dan uji menjalankan migrasi lagi. Verifikasi FK, uniqueness, indeks penting, rollback transaksi, isolasi principal, agregasi log dan query trace. Jangan memakai SQLite sebagai pengganti.
- Jalankan Gateway via HTTP dengan server provider tiruan dan database tes. Gunakan dua client independen. Buktikan bahwa konfigurasi alias, autentikasi dan penggunaan tetap benar setelah restart Gateway. Cocokkan jumlah request ke provider dengan detail attempt. Tes tidak boleh bergantung pada instalasi aplikasi pemanggil.
- Paksa kegagalan provider, putusnya stream, database log lambat dan shutdown ketika worker aktif. Gunakan fixture test-only dan dependency injection. Jangan membuka endpoint debug yang mengubah sistem di mode normal.
- Blokir akses internet pada runtime suite wajib. Izinkan hanya loopback, jaringan Compose privat dan database tes yang ditentukan. Pisahkan real-model smoke test dengan marker `live`, opt-in eksplisit dan laporan terpisah. Tidak ada skip diam-diam pada workflow wajib.

### Eksperimen yang harus dapat saya ulang

**Tujuh request serentak dan lima koneksi.** Gunakan barrier untuk membuat tujuh request Gateway mencapai provider tiruan secara bersamaan sebelum ada yang selesai. Verifikasi tujuh panggilan sudah aktif. Lepaskan semuanya lalu gunakan tujuh worker log dan pool lima koneksi. Tahan lima checkout pertama dengan event atau hook khusus tes, amati dua pekerjaan menunggu, lalu lepaskan. Buktikan maksimum lima checkout serentak, tujuh respons berhasil, tujuh baris log unik sesudah drain dan tidak ada deadlock. Uji ini mengukur persaingan akses database. Jangan menarik kesimpulan kapasitas production dari angka simulasi.

**Dua aplikasi independen, satu endpoint.** Gunakan dua script atau dua proses uji, tanpa membuat aplikasi pengguna. Client A memakai OpenAI SDK untuk teks biasa. Client B memakai HTTPX untuk JSON terstruktur. Keduanya memanggil `POST /v1/chat/completions` dengan alias bersama `chat-auto`, key berbeda dan `client_trace_id` yang sengaja sama. Pada fixture sukses tanpa retry, buktikan ada dua request ID berbeda, dua panggilan upstream, dua baris audit terpisah, dan masing-masing client hanya mendapat satu baris miliknya. B tidak melihat `chat-smart` dari `/v1/models`. Saat B meminta alias itu secara langsung atau lewat fallback eksplisit, pastikan respons 403 tanpa panggilan upstream. Saat B membuka detail request A, kembalikan 404.

**Ganti model tanpa menyentuh aplikasi pemanggil.** Jalankan dua kali script yang sama dengan base URL, key, alias, parameter dan pesan identik. Pada fixture tes terisolasi, ubah pemetaan YAML alias uji dari model tiruan pertama ke model kedua dan restart Gateway. Tunjukkan perubahan target dari audit. Skrip pemanggil harus tetap identik. Jangan mengubah konfigurasi demo pengguna untuk eksperimen ini.

**Satu trace berisi beberapa request.** Kirim tiga request generik paralel dari satu principal dengan trace sama dan tiga client request ID berbeda. Pakai event untuk menunjukkan waktu eksekusi yang bertumpang tindih. Setelah flush, periksa ketiga ringkasan, detail attempt dan agregat token serta biaya. Ulangi satu request dengan korelasi yang sama dan pastikan tetap memperoleh UUID Gateway baru.

**Satu request dengan beberapa attempt.** Pakai fixture A mengembalikan 429, B timeout, C berhasil. Gunakan A sebagai target awal, B sebagai satu varian failover, dan C sebagai fallback reguler. Set retry ke nol, pastikan deadline total cukup dan urutan fixture deterministik. Harus ada tepat tiga panggilan provider, satu UUID Gateway, satu baris ringkasan dan tiga baris attempt berurutan. Tambahkan kasus semua target gagal dengan tiga varian setara dan tiga kandidat reguler untuk membuktikan batas tujuh pada konfigurasi acuan. Uji terpisah untuk kegagalan setelah iterator diterima dan setelah teks diteruskan.

**Biaya contoh.** Untuk tarif sintetis USD 3 per sejuta token input dan USD 15 per sejuta output, 10.000 token input dan 2.000 output menghasilkan USD 0,06. Uji tiga request dengan angka identik menghasilkan USD 0,18, walaupun berjalan paralel. Beri label simulasi pada laporan.

### Kriteria kualitas terukur

- Aktifkan branch coverage untuk seluruh kode runtime milik proyek. Target gabungan statement dan branch minimal 90% di seluruh kode runtime Gateway dari suite wajib. Target minimal 95% untuk kelompok modul routing, retry, streaming, auth, proteksi biaya dan isolasi akses. Tambahkan pemeriksaan otomatis menggunakan laporan coverage JSON atau cara yang ekuivalen. Jangan mengecualikan business logic, jalur gagal atau modul sulit. Laporkan line coverage, branch coverage dan nilai gabungan secara terpisah.
- Sediakan keluaran konsol, JUnit XML, coverage JSON/XML dan HTML. Jalankan lint, format check dan type check. Jangan membuat laporan fiktif atau menonaktifkan pemeriksaan secara global. Ulangi tes concurrency dan streaming kritis sedikitnya tiga kali untuk menemukan flakiness, dengan timeout agar tes macet dapat didiagnosis.
- Pastikan tes unit dapat dijalankan sendiri tanpa layanan eksternal. Definisikan perintah agregat yang gagal dengan exit code nonzero bila tes wajib, quality gate, migrasi, atau demonstrasi integrasi gagal. Jika Docker tidak tersedia, coba PostgreSQL tes lokal yang terisolasi bila tersedia. Laporkan suite terblokir dengan jelas. Jangan menandai hasil parsial sebagai lulus penuh.

## Pengalaman menjalankan proyek

Sediakan Makefile atau wrapper setara dengan nama perintah berikut. Gunakan path relatif dan default yang aman. README harus menjelaskan jalur native Python serta jalur Docker Compose. Pertahankan satu cara utama yang mudah dijalankan dari checkout bersih.

| Perintah | Hasil yang diharapkan |
|---|---|
| `make doctor` | Memeriksa prasyarat, port, versi, kapasitas dasar serta ketersediaan Ollama lokal tanpa menampilkan key. |
| `make demo` | Satu perintah dari proyek bersih. Bootstrap idempoten, build, hidupkan database dan provider tiruan, tunggu database siap, terapkan migrasi, mulai Gateway, tunggu readiness dengan timeout dan kirim request minimal. Biarkan Gateway siap dipakai. Tampilkan URL docs, status simulasi serta trace ID. |
| `make compare` | Script client mengirim prompt identik melalui Gateway ke `chat-fast` dan `chat-smart`, dengan fallback nonaktif. Laporkan ID model aktual, flag simulasi, latency, token, keluaran sintetis singkat dan error masing-masing tanpa menghapus hasil model lain. |
| `make demo-clients` | Buktikan dua aplikasi dapat menggunakan endpoint yang sama dengan hak akses yang berbeda. Tampilkan hasil isolasi tanpa mencetak key. |
| `make demo-failover` dan `make demo-concurrency` | Menjalankan skenario terkontrol di lingkungan tes terisolasi dan mencetak hasil assertion yang dapat diperiksa. |
| `make trace TRACE_ID=...` | Tampilkan semua request dan attempt pada satu trace melalui API audit, dalam batas principal yang sedang dipakai. Gunakan daftar request dari `/v1/usage` yang difilter berdasarkan trace lalu buka `/v1/requests/{request_id}` untuk detail. |
| `make test-unit` | Tes unit mandiri tanpa Docker. |
| `make test-integration` dan `make test-e2e` | Menyiapkan resource tes terisolasi dan menjalankan suite sesuai kelompok. |
| `make verify` | Satu perintah menjalankan lint, format, type check, semua tes wajib, coverage gate dan validasi migrasi dari kondisi bersih. Tidak memerlukan key cloud atau model besar. |
| `make demo-ollama` | Periksa dua model yang dipasang pengguna. Jalankan request standar, perbandingan dan streaming melalui Gateway ke Ollama lokal secara terpisah dari demo offline. Jangan mengganti ke simulasi ketika model gagal. |
| `make down` | Menghentikan hanya service lab tanpa menghapus volume data pengguna. |

Jangan mengandalkan `localhost` milik host dari dalam container. Gunakan DNS service Compose dan pisahkan port host, jaringan serta volume untuk demo dan tes. Atur urutan boot supaya migrasi database selesai sebelum pemeriksaan readiness Gateway. Jalankan test database dengan role dan DSN khusus tes. Tolak reset bila identitas database tidak cocok dengan resource tes milik proyek. Gunakan network terisolasi untuk runtime offline. Jika dependency butuh unduhan saat build, bedakan itu dari runtime yang tidak boleh mengirim prompt keluar.

## Dokumentasi dan serah terima

Tulis README dalam bahasa Indonesia yang sederhana untuk developer Python. Gunakan nama variabel, fungsi dan test dalam bahasa Inggris. Sertakan hal-hal berikut.

- Quickstart dari nol, prasyarat, contoh output berlabel, file konfigurasi dan cara mengganti model tanpa perubahan aplikasi client. Sertakan instruksi instalasi bobot Ollama manual, cara menjalankan tes, cara melihat audit, dan troubleshooting port, koneksi host, 429, timeout, capability dan stream putus.
- Buat `docs/client-integration.md` berjudul “Menghubungkan aplikasi saya”. Letakkan panduan ringkas ini di awal README. Gunakan `LLM_GATEWAY_BASE_URL=http://127.0.0.1:8000/v1`, `LLM_GATEWAY_API_KEY` dan `LLM_MODEL=chat-auto`. Berikan contoh curl, HTTPX dan OpenAI SDK yang diuji, dengan `max_retries=0` pada SDK. Tunjukkan URL relatif agar tidak terjadi duplikasi `/v1/v1`. Jangan menaruh service key di frontend atau di source code.
- Sertakan contoh request minimal, non-stream, SSE, JSON Schema, penerusan definisi tool, opsi fallback, dukungan metadata opsional, penelusuran trace dan perilaku ketika client membatalkan stream. Sertakan tabel field yang didukung, default, batas ukuran, kode error dan kapan client boleh mencoba lagi. Jangan mewajibkan library Python atau paket internal Gateway di aplikasi pemanggil.
- Sertakan panduan menambahkan provider dan principal baru, contoh konfigurasi cloud yang nonaktif serta penjelasan bahwa kuota dan status paket gratis perlu diverifikasi di console masing-masing. Jangan menyertakan key asli.
- Buat `docs/architecture.md` dengan diagram Mermaid beberapa client menuju satu Gateway, sequence diagram untuk request sukses, retry/failover dan SSE gagal, serta ERD tabel audit. Bedakan pola dari studi RevComm, adaptasi lokal dan pengembangan audit per attempt. Jelaskan pemisahan tanggung jawab client, Gateway dan provider.
- `docs/test-matrix.md`, contoh SQL read-only, dan `docs/verification.md` yang mencatat perintah aktual, hasil, versi runtime, jumlah tes per kategori, kegagalan atau skip, cakupan, jalur laporan dan mode model yang benar-benar diuji. Jangan menyertakan rahasia atau data pengguna.
- Konfigurasi CI lokal yang bisa dipanggil lewat `make verify`. Bila membuat workflow GitHub Actions, tulis file lokal saja. Tidak perlu mengaktifkan workflow eksternal atau membuat repository remote.

Gunakan dokumentasi resmi ini untuk memeriksa detail sesuai versi yang terpasang bila akses tersedia. Proyek harus tetap dapat digunakan tanpa akses ke materi internal.

- [LiteLLM Python SDK](https://docs.litellm.ai/docs/python_sdk), [endpoint OpenAI-compatible](https://docs.litellm.ai/docs/providers/openai_compatible), [Groq](https://docs.litellm.ai/docs/providers/groq) dan [OpenRouter](https://docs.litellm.ai/docs/providers/openrouter)
- [Ollama Qwen3](https://ollama.com/library/qwen3) dan [dbmate](https://github.com/amacneil/dbmate)
- [Kuota Groq](https://console.groq.com/docs/rate-limits), [dukungan tools Groq](https://console.groq.com/docs/tool-use/overview) dan [varian gratis OpenRouter](https://openrouter.ai/docs/guides/routing/model-variants/free)

## Ketentuan selesai

Jalankan sendiri `make doctor`, `make demo`, `make compare`, `make demo-clients`, `make demo-failover`, `make demo-concurrency`, `make trace` dengan ID hasil demo dan `make verify`. Periksa hasil nyata, perbaiki masalah dan jalankan ulang pemeriksaan terkait setelah perubahan terakhir. Jika dua model lokal sudah tersedia, jalankan juga `make demo-ollama` dan kembalikan demo default ke mode offline. Jangan memicu cloud. Periksa bahwa tidak ada secret atau perubahan di luar ruang lingkup proyek.

Saat menyerahkan hasil, jawab dalam bahasa Indonesia. Berikan lokasi proyek, perintah untuk menjalankan Gateway, satu URL Swagger, cara mengambil key dari konfigurasi lokal tanpa menampilkan nilainya, satu contoh integrasi minimal untuk aplikasi saya, serta hasil uji dua client. Tampilkan trace dengan jumlah request dan attempt, tabel hasil tes, coverage dan batasan yang masih ada. Beri status terpisah untuk **suite offline**, **inferensi Ollama sungguhan** dan **integrasi cloud yang sengaja tidak dipanggil**. Bila ada bagian yang belum berjalan, tulis alasan konkret dan perintah verifikasinya. Jangan menyatakan proyek selesai penuh bila suite wajib gagal atau belum dijalankan.

Mulai sekarang di workspace yang tersedia. Implementasikan, jalankan, uji dan perbaiki proyek dalam satu penugasan ini. Serahkan hanya Gateway beserta konfigurasi, dokumentasi, contoh pemanggilan dan pengujiannya.
