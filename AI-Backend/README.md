# AI-Backend

Satu POST untuk satu catatan Jerman. Satu Strands Agent menjalankan ekstraksi dan langsung menyimpan hasil pertama yang lulus validasi teknis. HTTP 200 berasal dari baris yang sudah di-commit. Tidak tersedia endpoint simpan. Gunakan data sintetis lokal saja. Lima field hasil tetap bisa sensitif. Validasi struktur tidak membuktikan kebenaran klinis, persetujuan manusia atau kepatuhan regulasi.

## Demo offline

Gunakan Python 3.11, uv, Make, Docker Compose v2 dan PostgreSQL image 17. Dependensi Python tiap service dikunci terpisah. Instalasi awal membutuhkan paket lokal atau akses registri paket. Pada macOS Intel, build dependency cryptography 51.0.1 dari source dapat membutuhkan Rust, OpenSSL dan alat build. Setelah paket dan image tersedia, tes offline tidak memerlukan model, AWS atau koneksi eksternal.

Dari root checkout, jalankan perintah pertama hanya jika lab Gateway belum aktif dan 18000, 18111 serta 55433 tersedia. Target tersebut memulai ulang proses lab Gateway. Jangan gunakan pada lab yang sedang melayani pekerjaan lain. Jika Gateway offline sudah siap di 18000, mulai dari baris kedua.

```sh
make -C local-llm-gateway serve-test-offline
cd AI-Backend
make demo
OP=$(.venv/bin/python -c 'import uuid; print(uuid.uuid4())')
.venv/bin/python scripts/client.py tests/synthetic.json --port 18001 --index 1 --key "$OP"
make inspect OP="$OP"
```

Ulangi perintah client dengan OP dan catatan yang sama untuk menguji replay. Hilangkan --index dan --key untuk lima operasi independen. Klien mencetak UUID sebelum POST agar dapat digunakan kembali bila respons hilang. Jangan mengulang otomatis. Swagger ada di http://127.0.0.1:18001/docs. Hentikan proses demo backend dengan `BACKEND_PORT=18001 make down`. Hanya jika Anda memulai sendiri lab Gateway dan sudah tidak dipakai, jalankan `make -C ../local-llm-gateway stop-test-offline`.

Alternatif dengan satu POST curl dari AI-Backend. Gunakan shell tanpa tracing. Header otorisasi dibaca lewat stdin. Body respons tidak dicetak.

```sh
. ./.env
OP=$(.venv/bin/python -c 'import uuid; print(uuid.uuid4())')
printf 'Authorization: Bearer %s\n' "$AI_BACKEND_API_KEY" |
curl --noproxy '*' --max-time 60 -sS -D - -o /dev/null -H @- \
  -H "Idempotency-Key: $OP" -H 'Content-Type: application/json' \
  -d '{"id":"demo-01","language":"de","text":"Kontrolle am Freitag vereinbart."}' \
  http://127.0.0.1:18001/v1/tools/metadata_extraction
make inspect OP="$OP"
```

## Alur

```mermaid
sequenceDiagram
    participant C as Server frontend
    participant B as FastAPI
    participant A as Strands
    participant R as Adapter pengarah
    participant E as metadata_extraction
    participant G as Gateway chat-fast
    participant S as save_result
    participant D as PostgreSQL hasil
    C->>B: POST + Idempotency-Key
    B->>D: Claim per principal + operasi, cek fingerprint dan kuota
    alt Sudah tersimpan dan cocok
        D-->>B: Hasil dan ID asli
        B-->>C: 200 already_saved
    else Terminal gagal
        D-->>B: Kode aman tanpa inferensi
        B-->>C: HTTP semula
    else Operasi baru atau dilanjutkan
        B->>A: invoke_async sesudah readiness
        loop Maksimal 10 selama belum valid
            A->>R: Dua spesifikasi tool dan status tepercaya
            R->>G: agent_routing dengan schema aksi jika live
            G-->>R: Pilihan ekstraksi
            R-->>A: toolUse
            A->>E: Satu eksekusi
            E->>D: Reservasi atomik satu kuota
            E->>G: metadata_extraction dengan schema klinis
            G-->>E: Jawaban model
            E-->>A: toolResult berisi status dan kode aman
        end
        alt VALID pada percobaan 1 atau sesudah retry
            A->>R: VALID
            R->>R: Periksa toolResult dan snapshot, policy_enforced
            R-->>A: toolUse save_result setelah guard
            A->>S: Tanpa argumen
            S->>D: Validasi ulang, periksa eksekusi, SAVED dan INSERT satu transaksi
            D-->>S: Baris tersimpan
            S-->>A: SAVED atau ALREADY_SAVED
            A-->>B: Terminal lokal
            B-->>C: 200 dengan lima field hasil DB
        else EXHAUSTED
            A-->>B: Terminal lokal tanpa simpan
            B->>D: Catat EXHAUSTED tanpa baris hasil
            B-->>C: 502 invalid_model_output
        end
    end
```

Pada simulasi, adapter memilih secara terprogram tanpa POST pengarah. Strands 1.71.0, kedua callable, HTTP ekstraksi, validasi dan PostgreSQL tetap berjalan. Profil Ollama memakai model lokal yang sama untuk kedua jenis POST. Adapter mengirim schema aksi tertutup, deskripsi dari registry, prompt AGENT_PROMPT_V2, status dan sisa kuota. Tidak ada native tools pada Gemma. Setiap aksi menjadi satu event toolUse dengan input kosong. SDK mencocokkan toolResult dan meminta keputusan berikutnya. Hook memeriksa seluruh blok dan fungsi memeriksa status lagi. Executor berjalan serial. Callback cetak, sesi persisten, telemetry dan retry SDK dimatikan. Pada VALID, Router dan Simulation memeriksa toolUseId, status serta snapshot beku sebelum menerbitkan toolUse save_result secara lokal. Tidak ada POST pengarah setelah VALID. Protokol rusak, refusal, kegagalan jaringan dan kesalahan autentikasi menghentikan operasi.

| Contoh | Urutan | POST pengarah live | POST ekstraksi | Baris baru |
|---|---|---:|---:|---:|
| Valid langsung | E, S | 1 | 1 | 1 |
| Dua invalid lalu valid | E, E, E, S | 3 | 3 | 1 |
| Valid terakhir | E × 10, S | 10 | 10 | 1 |
| Sepuluh invalid | E × 10 | 10 | 10 | 0 |

E berarti metadata_extraction, S berarti save_result. Untuk N percobaan ada maksimal N keputusan model, N+1 tool dan satu terminal lokal tanpa inferensi. Kuota EXTRACTION_MAX_ATTEMPTS bernilai 1–10, default 10. Percobaan pertama termasuk kuota. Hanya konten yang tidak valid atau terpotong yang bisa diulang. Prompt koreksi berasal dari kode server terbaru dan catatan asli. Tanpa riwayat hasil invalid. Retry dan fallback Gateway selalu nol dan none. Ekstraksi menggunakan 512 token, pengarah 48 token.

## Kontrak HTTP

POST /v1/tools/metadata_extraction memakai Bearer key backend dan JSON UTF-8 dengan tepat id 1–128 karakter, language de, de-DE, de-AT atau de-CH, serta text 1–20.000 karakter. Batas body dan respons Gateway masing-masing 262.144 byte. Key duplikat, angka nonfinite, properti ekstra dan input kosong ditolak. Hanya text masuk pesan user klinis. Hasil langsung memuat tepat symptoms, medications, allergies_or_warnings, follow_up_actions dan uncertainty_flags. Semua array wajib. Nama obat dan semua string harus berisi karakter selain spasi. Dosis boleh null. Status active, stopped, prescribed atau uncertain. Semua kategori boleh kosong. Lihat [schema](src/clinical/clinical_notes_de.json).

Setiap respons memakai Cache-Control no-store, X-Request-ID dan X-Trace-ID. POST menerima Idempotency-Key opsional berupa UUID v4. Server membuat UUID ketika tidak ada key. Selalu buat key sebelum pengiriman bila memerlukan pemulihan setelah respons hilang.

| Header POST | Arti |
|---|---|
| X-Operation-ID | Key untuk satu catatan dalam scope principal dan database mode |
| X-Result-ID, X-Save-Status | UUID baris dan saved atau already_saved saat sukses |
| X-Gateway-Request-ID | UUID ekstraksi terakhir yang terverifikasi. Replay memakai UUID ekstraksi lama |
| X-Extraction-Attempts, X-Agent-Model-Calls, X-Save-Calls | POST ekstraksi, POST pengarah dan eksekusi logis save untuk request ini. Replay bernilai 0, 0, 0 |
| X-Saved-Attempts | Jumlah reservasi historis ketika hasil disimpan |
| X-Operation-Attempts-Used, X-Operation-Status | Reservasi kumulatif dan status operasi jika teridentifikasi. Disembunyikan saat konflik input |
| X-Action-Sources | Urutan sumber per tool, kosong pada replay |
| X-Action-Source | Sumber aksi terakhir model_selected, policy_enforced, scripted atau none |
| X-Simulated, X-All-Empty | Label simulasi dan indikator semua kategori kosong pada sukses |
| Server-Timing | Waktu kumulatif per tahap aktif dan total handler dalam ms |

Trace dan request ID baru untuk tiap POST backend. Semua panggilan Gateway dalam satu request memakai trace dan ID induk yang sama, dengan UUID Gateway unik. Alias, model, deployment, mode, simulasi, attempts=1 dan fallback=false diverifikasi. GET /health memeriksa proses. GET /health/readiness memeriksa DB, izin, mode, kesiapan dan akses chat-fast. Kedua jenis POST menggunakan kapabilitas json_schema yang sama dalam profil tepercaya. Readiness tidak menjalankan inferensi atau insert dan tidak menjamin model selesai tepat waktu.

| HTTP | Arti |
|---|---|
| 400, 401, 413, 415, 422 | JSON atau key invalid, otorisasi, ukuran, media type, kontrak atau context_length_exceeded |
| 409 | idempotency_conflict untuk key yang dipakai pada input atau snapshot konflik |
| 429 | operation_busy, extraction_busy atau rate_limited, perhatikan Retry-After |
| 502 | invalid_model_output saat kuota habis, agent_protocol_error atau gateway_error |
| 503 | result_store_unavailable, gateway_configuration_error, gateway_unavailable atau local_processing_required |
| 504 | gateway_timeout, cek penghitung dan tahap terakhir sebelum memutuskan pengiriman ulang |

Satu worker, satu operasi inferensi aktif, satu penunggu maksimal dua detik. Request key yang sama mengikuti reservasi dalam proses lalu membaca DB. Satu deadline monotonic membatasi handler 55 detik dan seluruh komunikasi Gateway termasuk readiness 50 detik. Maksimum per POST 25 detik offline dan 45 detik Ollama, dikurangi sesuai sisa anggaran dengan margin 500 ms. Batas inferensi berakhir paling lambat satu detik sebelum deadline handler. Pemeriksaan sebelum simpan menyisakan minimal 300 ms dan timeout transaksi menyisakan 200 ms untuk respons. Timer tidak dimulai ulang. Sepuluh percobaan belum tentu muat. Timeout frontend 60 detik. Disconnect membatalkan pekerjaan yang masih bisa dibatalkan. Model mungkin masih menyelesaikan komputasi internal.

## PostgreSQL dan bootstrap

`make setup` menyinkronkan uv.lock. `make bootstrap` membuat key backend jika .env belum ada. `make db-test` menyiapkan dan memigrasikan DB tes dua kali. `make migrate` menyiapkan kedua DB. `make up` memakai default Gateway 8000 dan backend 8001, dapat diubah dengan LLM_GATEWAY_BASE_URL dan BACKEND_PORT. Lihat [.env.example](.env.example). Launcher membaca key Gateway dari LLM_GATEWAY_API_KEY atau CLIENT_A_KEY di .env Gateway. Gunakan key yang berbeda.

Compose healthcare-results memetakan PostgreSQL 17 ke 127.0.0.1:55434 dengan volume persisten sendiri. shared_buffers 32 MiB dan maksimal 25 koneksi. Pengamatan docker stats sekitar 39,45 MiB sesudah demo, bukan batas RAM. Script results.py membuat .results.env berizin 0600 sekali. Simpan file secara aman bersama volume. Jangan mengganti secret atau key backend sembarangan karena scope principal dan perbandingan HMAC dapat berubah. Proses backend hanya menerima password runtime mode aktif dan secret fingerprint terpisah. Tidak ada DSN tujuan dari klien.

| Mode | DB | Pemilik migrasi | Runtime |
|---|---|---|---|
| offline | healthcare_results_test | results_owner_test | results_runtime_test |
| ollama | healthcare_results | results_owner | results_runtime |

Bootstrap memakai results_admin untuk membuat role dan database. Migrasi SQL tambahan di migrations/ dijalankan sesuai urutan nama dalam transaksi terkunci dan dicatat di public.schema_migrations. Runtime hanya CONNECT, USAGE schema clinical, SELECT dan INSERT pada extraction_results. Pool asyncpg 0–3 koneksi, timeout akuisisi dan query 1,5 detik. Batas mode juga ditegakkan CHECK. Tidak ada koneksi DB selama inferensi. Data sumber, ID catatan mentah, nama file, prompt dan jawaban invalid tidak disimpan. Database Gateway hanya menyimpan audit teknis terpisah.

HMAC-SHA256 membandingkan input terstruktur. Pencarian berdasarkan principal dan operation_id terjadi sebelum readiness Gateway. Constraint UNIQUE melindungi race antarproses. INSERT ON CONFLICT DO NOTHING membaca ulang baris sesuai pemilik. Commit ambigu diperiksa melalui key terlebih dahulu. Maksimal satu retry transaksi sementara dengan snapshot sama bila waktu cukup. Jika proses mati sebelum commit, pengiriman baru mungkin perlu inferensi baru. Jumlah panggilan model tidak dijamin tepat sekali.

### Migrasi 002 dan pemulihan

Hentikan pengiriman baru ke worker lama dan tunggu operasi aktif selesai sebelum upgrade terkoordinasi. Jalankan `make migrate` pada project hasil yang benar. Runner mempertahankan 001, menyalin metadata hasil lama ke status SAVED di `clinical.extraction_operations` dan memeriksa akses runtime. Runtime menerima SELECT, INSERT dan UPDATE terbatas pada kolom status, penghitung, eksekusi, lease, error dan waktu operasi. Tidak ada UPDATE/DELETE/TRUNCATE hasil. Jangan menjalankan worker lama yang masih bisa melewati reservasi.

| Status DB | Pengiriman ulang dengan principal, key dan payload sama |
|---|---|
| ACTIVE | Penunggu lokal maksimal 3 detik. Claim lintas worker yang masih hidup menghasilkan 429 operation_busy dan Retry-After 2 |
| INTERRUPTED | Pengiriman eksplisit bisa memakai sisa kuota setelah timeout, pembatalan, error infrastruktur atau simpan gagal |
| EXHAUSTED | 502 invalid_model_output, tanpa POST tambahan |
| SPENT | Kuota habis karena interupsi terakhir. Pertahankan error semula, misalnya 504. Bila worker mati dengan reservasi terakhir, 503 quota_uncertain |
| FATAL | Ulangi error terminal seperti protokol rusak atau konteks terlalu panjang |
| SAVED | 200 already_saved dari JSONB dan UUID lama, meski Gateway mati |

Payload berubah selalu 409. Batas saat claim pertama tetap berlaku setelah perubahan konfigurasi atau restart. Lease 60 detik menurut jam PostgreSQL melampaui deadline handler 55 detik. Saat kedaluwarsa, worker baru mendapat UUID eksekusi baru. Reservasi dan finalisasi memeriksa eksekusi serta lease. Reservasi yang sudah commit tetap terpakai bila proses terputus sebelum diketahui apakah POST dikirim. Misalnya setelah interupsi ke-7, sukses pada reservasi terakhir memuat 3 POST ekstraksi baru dan 10 reservasi kumulatif. Tidak ada pemulihan snapshot dari memori setelah crash. Jangan mengganti key untuk melewati kuota.

Query read-only untuk operator lokal di psql pada DB mode terkait, gunakan variabel principal terotorisasi dan op berisi UUID teknis. Perintah make inspect membaca metadata tanpa isi hasil.

```sql
BEGIN READ ONLY;
SELECT operation_id, simulated, attempt_count, count(*) AS rows
FROM clinical.extraction_results
WHERE principal_id = :'principal' AND operation_id = :'op'::uuid
GROUP BY operation_id, simulated, attempt_count;
COMMIT;
```

## Pemanggil server frontend

Simpan key backend hanya di server. Buat dan simpan UUID tiap operasi di sisi pemanggil sebelum mengirim. Gunakan key dan input yang sama untuk mengulang setelah respons hilang. Jangan log body. Contoh sekuensial berikut mempertahankan pasangan catatan walau satu gagal.

```js
async function processNotes(jobs) {
  for (const job of jobs) {
    job.status = "processing"
    try {
      const r = await fetch("http://127.0.0.1:18001/v1/tools/metadata_extraction", {
        method: "POST", cache: "no-store", redirect: "error",
        signal: AbortSignal.timeout(60000),
        headers: {Authorization: "Bearer " + process.env.AI_BACKEND_API_KEY,
                  "Idempotency-Key": job.operation, "Content-Type": "application/json"},
        body: JSON.stringify(job.note)
      })
      const h = name => r.headers.get("X-" + name)
      job.attempts = h("Extraction-Attempts")
      job.calls = h("Agent-Model-Calls")
      job.used = h("Operation-Attempts-Used")
      if (!r.ok) { job.status = "failed"; continue }
      if (!["saved", "already_saved"].includes(h("Save-Status")) ||
          !["true", "false"].includes(h("Simulated")) ||
          h("Operation-ID") !== job.operation || !h("Result-ID") ||
          !h("Request-ID") || !h("Gateway-Request-ID") || !h("Trace-ID") ||
          !job.attempts || !job.calls || !job.used || job.used !== h("Saved-Attempts")) {
        job.status = "unverified"
        continue
      }
      job.result = await r.json()
      job.resultId = h("Result-ID")
      job.simulated = h("Simulated") === "true"
      job.status = h("Save-Status")
    } catch { job.status = "unknown" }
  }
  return jobs
}
const jobs = notes.map((note, index) => ({note, index, id: note.id, operation: crypto.randomUUID()}))
```

## Pengujian dan benchmark

Jalankan dari AI-Backend setelah memeriksa port loopback dan pemilik instance. Target tes dan benchmark offline memakai project hasil terpisah di 55439. Demo, migrasi dan live memakai 55434 secara default. Untuk isolasi tambahan, ekspor `RESULTS_PORT` ke port kosong lain sebelum menjalankan perintah. Setiap port nondefault memiliki project hc-results-PORT, volume dan file rahasia .run/results-PORT.env sendiri. Pertahankan file itu bersama volumenya. Stack memakai HTTP dinamis dan audit tmpfs project clinical-audit di 55441. Bila sudah memiliki DB audit tes yang dimigrasi dan terisolasi, ekspor `LAB_TEST_PORT` untuk melewati bootstrap audit. Jangan menjalankan reset-test.sh Gateway pada DB yang sedang dipakai.

```sh
make verify
make test-store
make verify-quality
make verify-offline-stack
make benchmark-local BENCH_ARGS=--offline
```

Untuk membandingkan laptop, gunakan tag dan digest yang sama, versi kode, sampel, kondisi muat dan opsi yang sama. Pastikan Ollama tersedia di 127.0.0.1:11434 dengan gemma3:4b lokal. Tidak ada unduhan model atau pengalihan ke simulasi. Jalankan satu kali di masing-masing mesin.

```sh
make benchmark-local
```

Runner memakai satu request aktif, batas eksperimen default 720 detik, 3 pengulangan hangat per beban sehat dan satu angkatan maksimum lima kasus. Opsi BENCH_ARGS menerima `--samples 3 --seconds 720 --label baseline`, `--micro` untuk melewati endpoint atau `--preload` untuk uji pemuatan terpisah maksimal 100 detik. Tidak ada forced unload. Kondisi cold/warm dilihat dari /api/ps. Kegagalan menghentikan pengulangan beban tersebut. Model tetap tidak termuat setelah timeout menghentikan beban turunannya. `make smoke-ollama` menguji endpoint saja, berhenti pada kegagalan teknis pertama dan gagal bila kualitas lima sampel belum lulus. Jangan mengulang smoke yang sudah dijalankan benchmark dengan kondisi sama.

Lihat reports/benchmark-{mode}-{label}.{md,json}, reports/stack-{mode}.json dan reports/quality-{controls,live}.{md,json}. Salin dengan label berbeda untuk mempertahankan hasil lama. Ringkasan min/median/max hanya menghitung sampel sukses dalam kondisi sama, p95 mulai 20. Native memakai /api/chat, num_predict dan format. Durasi native ns dikonversi ke ms. Jalur LiteLLM dan Gateway memakai antarmuka kompatibel OpenAI. Bandingkan wire_changes, limit dan streaming efektif. Konteks serta decoding mengikuti default server. Perbedaan antar-inferensi independen tidak mengukur overhead secara pasti.

Server-Timing memisahkan claim, slot, readiness, routing, reserve, extraction, validation, save (termasuk pool dan commit), transaction (bagian save sejak BEGIN hingga COMMIT berhasil), total dan remaining dalam ms. Waktu ingress lab mencakup penerimaan hingga masuk antrean. Queue, adapter LiteLLM, provider dan durasi Gateway bertumpuk. Audit ditulis asinkron. Jangan menjumlahkannya. CPU dan RSS adalah puncak sampel proses Ollama per detik, CPU dapat melebihi 100% pada multicore. Nilai tidak tersedia dihilangkan atau ditandai N/A. Mode offline menjalankan kontrol native buatan, fixture HTTP untuk LiteLLM/Gateway dan pengarah scripted pada stack. Angkanya hanya menguji mekanisme. Lihat [matriks](docs/test-matrix.md) dan [laporan](docs/verification.md).
