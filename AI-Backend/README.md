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
    B->>D: Cari principal + operasi dan cek fingerprint
    alt Sudah tersimpan dan cocok
        D-->>B: Hasil dan ID asli
        B-->>C: 200 already_saved
    else Operasi baru
        B->>A: invoke_async sesudah readiness
        loop Maksimal 10 selama belum valid
            A->>R: Dua spesifikasi tool dan status tepercaya
            R->>G: agent_routing dengan schema aksi jika live
            G-->>R: Pilihan ekstraksi
            R-->>A: toolUse
            A->>E: Satu eksekusi
            E->>G: metadata_extraction dengan schema klinis
            G-->>E: Jawaban model
            E-->>A: toolResult berisi status dan kode aman
        end
        alt VALID pada percobaan 1 atau sesudah retry
            A->>R: VALID
            R->>G: agent_routing jika live
            G-->>R: Pilihan aksi
            R-->>A: toolUse save_result setelah guard
            A->>S: Tanpa argumen
            S->>D: Validasi ulang, INSERT dan commit
            D-->>S: Baris tersimpan
            S-->>A: SAVED atau ALREADY_SAVED
            A-->>B: Terminal lokal
            B-->>C: 200 dengan lima field hasil DB
        else EXHAUSTED
            A-->>B: Terminal lokal tanpa simpan
            B-->>C: 502 invalid_model_output
        end
    end
```

Pada simulasi, adapter memilih secara terprogram tanpa POST pengarah. Strands 1.71.0, kedua callable, HTTP ekstraksi, validasi dan PostgreSQL tetap berjalan. Profil Ollama memakai model lokal yang sama untuk kedua jenis POST. Adapter mengirim schema aksi tertutup, deskripsi dari registry, prompt AGENT_PROMPT_V1, status dan sisa kuota. Tidak ada native tools pada Gemma. Setiap aksi menjadi satu event toolUse dengan input kosong. SDK mencocokkan toolResult dan meminta keputusan berikutnya. Hook memeriksa seluruh blok dan fungsi memeriksa status lagi. Eksekusi serial, callback cetak, sesi persisten, telemetry dan retry SDK dimatikan. Jika pengarah mencoba mengakhiri operasi atau mengulang ekstraksi sesudah VALID, kebijakan memilih save_result. Protokol rusak, refusal, kegagalan jaringan dan kesalahan autentikasi menghentikan operasi.

| Contoh | Urutan | POST pengarah live | POST ekstraksi | Baris baru |
|---|---|---:|---:|---:|
| Valid langsung | E, S | 2 | 1 | 1 |
| Dua invalid lalu valid | E, E, E, S | 4 | 3 | 1 |
| Valid terakhir | E × 10, S | 11 | 10 | 1 |
| Sepuluh invalid | E × 10 | 10 | 10 | 0 |

E berarti metadata_extraction, S berarti save_result. Untuk N percobaan ada maksimal N+1 keputusan, N+1 tool dan satu terminal lokal tanpa inferensi. Kuota EXTRACTION_MAX_ATTEMPTS bernilai 1–10, default 10. Percobaan pertama termasuk kuota. Hanya konten yang tidak valid atau terpotong yang bisa diulang. Prompt koreksi berasal dari kode server terbaru dan catatan asli. Tanpa riwayat hasil invalid. Retry dan fallback Gateway selalu nol dan none. Ekstraksi menggunakan 512 token, pengarah 48 token.

## Kontrak HTTP

POST /v1/tools/metadata_extraction memakai Bearer key backend dan JSON UTF-8 dengan tepat id 1–128 karakter, language de, de-DE, de-AT atau de-CH, serta text 1–20.000 karakter. Batas body dan respons Gateway masing-masing 262.144 byte. Key duplikat, angka nonfinite, properti ekstra dan input kosong ditolak. Hanya text masuk pesan user klinis. Hasil langsung memuat tepat symptoms, medications, allergies_or_warnings, follow_up_actions dan uncertainty_flags. Semua array wajib. Nama obat dan semua string harus berisi karakter selain spasi. Dosis boleh null. Status active, stopped, prescribed atau uncertain. Semua kategori boleh kosong. Lihat [schema](src/clinical/clinical_notes_de.json).

Setiap respons memakai Cache-Control no-store, X-Request-ID dan X-Trace-ID. POST menerima Idempotency-Key opsional berupa UUID v4. Server membuat UUID ketika tidak ada key. Selalu buat key sebelum pengiriman bila memerlukan pemulihan setelah respons hilang.

| Header POST | Arti |
|---|---|
| X-Operation-ID | Key untuk satu catatan dalam scope principal dan database mode |
| X-Result-ID, X-Save-Status | UUID baris dan saved atau already_saved saat sukses |
| X-Gateway-Request-ID | UUID ekstraksi terakhir yang terverifikasi. Replay memakai UUID ekstraksi lama |
| X-Extraction-Attempts, X-Agent-Model-Calls, X-Save-Calls | POST ekstraksi, POST pengarah dan eksekusi logis save untuk request ini. Replay bernilai 0, 0, 0 |
| X-Saved-Attempts | Jumlah ekstraksi historis pada hasil tersimpan |
| X-Action-Source | Sumber aksi terakhir model_selected, policy_enforced, scripted atau none |
| X-Simulated, X-All-Empty | Label simulasi dan indikator semua kategori kosong pada sukses |
| Server-Timing | Waktu kumulatif per tahap aktif dan total handler dalam ms |

Trace dan request ID baru untuk tiap POST backend. Semua panggilan Gateway satu operasi memakai trace dan ID induk yang sama, dengan UUID Gateway unik. Alias, model, deployment, mode, simulasi, attempts=1 dan fallback=false diverifikasi. GET /health memeriksa proses. GET /health/readiness memeriksa DB, izin, mode, kesiapan dan akses chat-fast. Kedua jenis POST menggunakan kapabilitas json_schema yang sama dalam profil tepercaya. Readiness tidak menjalankan inferensi atau insert dan tidak menjamin model selesai tepat waktu.

| HTTP | Arti |
|---|---|
| 400, 401, 413, 415, 422 | JSON atau key invalid, otorisasi, ukuran, media type, kontrak atau context_length_exceeded |
| 409 | idempotency_conflict untuk key yang dipakai pada input atau snapshot konflik |
| 429 | extraction_busy atau rate_limited, perhatikan Retry-After |
| 502 | invalid_model_output saat kuota habis, agent_protocol_error atau gateway_error |
| 503 | result_store_unavailable, gateway_configuration_error, gateway_unavailable atau local_processing_required |
| 504 | gateway_timeout, cek penghitung dan tahap terakhir sebelum memutuskan pengiriman ulang |

Satu worker, satu operasi inferensi aktif, satu penunggu maksimal dua detik. Request key yang sama mengikuti reservasi dalam proses lalu membaca DB. Satu deadline monotonic membatasi handler 55 detik dan seluruh komunikasi Gateway termasuk readiness 50 detik. Maksimum per POST 25 detik offline dan 45 detik Ollama, dikurangi sesuai sisa anggaran dengan margin 500 ms. Ekstraksi live menyisakan satu detik tambahan untuk keputusan akhir. Sisakan waktu untuk transaksi dan serialisasi. Timer tidak dimulai ulang. Sepuluh percobaan belum tentu muat. Timeout frontend 60 detik. Disconnect membatalkan pekerjaan yang masih bisa dibatalkan. Model mungkin masih menyelesaikan komputasi internal.

## PostgreSQL dan bootstrap

`make setup` menyinkronkan uv.lock. `make bootstrap` membuat key backend jika .env belum ada. `make db-test` menyiapkan dan memigrasikan DB tes dua kali. `make migrate` menyiapkan kedua DB. `make up` memakai default Gateway 8000 dan backend 8001, dapat diubah dengan LLM_GATEWAY_BASE_URL dan BACKEND_PORT. Lihat [.env.example](.env.example). Launcher membaca key Gateway dari LLM_GATEWAY_API_KEY atau CLIENT_A_KEY di .env Gateway. Gunakan key yang berbeda.

Compose healthcare-results memetakan PostgreSQL 17 ke 127.0.0.1:55434 dengan volume persisten sendiri. shared_buffers 32 MiB dan maksimal 25 koneksi. Pengamatan docker stats sekitar 39,45 MiB sesudah demo, bukan batas RAM. Script results.py membuat .results.env berizin 0600 sekali. Simpan file secara aman bersama volume. Jangan mengganti secret atau key backend sembarangan karena scope principal dan perbandingan HMAC dapat berubah. Proses backend hanya menerima password runtime mode aktif dan secret fingerprint terpisah. Tidak ada DSN tujuan dari klien.

| Mode | DB | Pemilik migrasi | Runtime |
|---|---|---|---|
| offline | healthcare_results_test | results_owner_test | results_runtime_test |
| ollama | healthcare_results | results_owner | results_runtime |

Bootstrap memakai results_admin untuk membuat role dan database. Migrasi SQL tambahan di migrations/ dijalankan sesuai urutan nama dalam transaksi terkunci dan dicatat di public.schema_migrations. Runtime hanya CONNECT, USAGE schema clinical, SELECT dan INSERT pada extraction_results. Pool asyncpg 0–3 koneksi, timeout akuisisi dan query 1,5 detik. Batas mode juga ditegakkan CHECK. Tidak ada koneksi DB selama inferensi. Data sumber, ID catatan mentah, nama file, prompt dan jawaban invalid tidak disimpan. Database Gateway hanya menyimpan audit teknis terpisah.

HMAC-SHA256 membandingkan input terstruktur. Pencarian berdasarkan principal dan operation_id terjadi sebelum readiness Gateway. Constraint UNIQUE melindungi race antarproses. INSERT ON CONFLICT DO NOTHING membaca ulang baris sesuai pemilik. Commit ambigu diperiksa melalui key terlebih dahulu. Maksimal satu retry transaksi sementara dengan snapshot sama bila waktu cukup. Jika proses mati sebelum commit, pengiriman baru mungkin perlu inferensi baru. Jumlah panggilan model tidak dijamin tepat sekali.

Query read-only untuk operator lokal di psql pada DB mode terkait, gunakan variabel op berisi UUID teknis. Perintah make inspect membaca metadata tanpa isi hasil.

```sql
BEGIN READ ONLY;
SELECT operation_id, simulated, attempt_count, count(*) AS rows
FROM clinical.extraction_results
WHERE operation_id = :'op'::uuid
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
      if (!r.ok) { job.status = "failed"; continue }
      if (!["saved", "already_saved"].includes(h("Save-Status")) ||
          !["true", "false"].includes(h("Simulated")) ||
          h("Operation-ID") !== job.operation || !h("Result-ID") ||
          !h("Request-ID") || !h("Gateway-Request-ID") || !h("Trace-ID") ||
          !job.attempts || !job.calls || !h("Saved-Attempts")) {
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

## Pengujian

Jalankan `make verify`, `make test-store` atau `make verify-offline-stack` dari AI-Backend. Stack memakai port HTTP dinamis dan testdb Gateway. Jika testdb terisolasi sudah disiapkan, berikan LAB_TEST_PORT untuk memakai port tersebut tanpa bootstrap Gateway. Hindari make verify milik Gateway pada testdb yang dipakai karena reset-test.sh mengganti instance.

Gunakan `make smoke-ollama` hanya di mesin dengan Ollama lokal dan gemma3:4b sudah tersedia. Profil fast menonaktifkan large. Smoke menguji satu catatan lebih dahulu, berhenti pada kegagalan pertama lalu menilai fakta jika lima operasi selesai. Tidak ada pengalihan ke simulasi. Lihat [matriks](docs/test-matrix.md) dan [laporan](docs/verification.md).
