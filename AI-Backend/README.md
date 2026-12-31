# AI-Backend

Satu POST menerima satu catatan Jerman dan menghasilkan lima array langsung. Layanan tidak menyimpan catatan. Validasi struktur tidak menjamin kebenaran isi. Perlu pemeriksaan manusia. Gunakan hanya data sintetis di lab ini.

## Mulai lokal

Jalankan dari checkout dengan Python 3.11 atau uv, Make dan Docker Desktop aktif. Gunakan dua terminal. Dari root, jalankan `cd local-llm-gateway && make demo` untuk port 8000, kemudian `cd AI-Backend && make doctor && make up` untuk port 8001. Perintah demo Gateway memulai ulang proses demo milik proyek. Hindari bila port sudah dipakai. Alternatif terisolasi di bawah tidak menghentikan demo yang ada.

```sh
# Dari root, pakai port 18000 dan 18111, DB tes pada 55433
make -C local-llm-gateway serve-test-offline
cd AI-Backend
LLM_GATEWAY_BASE_URL=http://127.0.0.1:18000/v1 make up
curl -fsS http://127.0.0.1:8001/health/readiness
.venv/bin/python scripts/client.py tests/synthetic.json
```

`make up` membuat key acak backend di .env berizin 0600 bila belum ada. Proses hanya menerima key Gateway dari LLM_GATEWAY_API_KEY atau entri CLIENT_A_KEY di .env Gateway. Jangan gunakan key sama. Referensi pengaturan ada di .env.example. Jangan aktifkan shell tracing, logging body atau akses browser ke key. Swagger lokal di http://127.0.0.1:8001/docs.

```sh
# Dari AI-Backend, uji status satu objek sintetis tanpa mencetak hasil
. ./.env
curl --noproxy '*' -sS -o /dev/null -w 'HTTP %{http_code}\\n' \
 -H "Authorization: Bearer $AI_BACKEND_API_KEY" -H 'Content-Type: application/json' \
 -d '{"id":"synthetic","language":"de","text":"Kontrolle am Freitag vereinbart."}' \
 http://127.0.0.1:8001/v1/tools/metadata_extraction
```

Hentikan hanya backend dengan `make down`. Untuk jalur terisolasi, jalankan `make -C ../local-llm-gateway stop-test-offline`. Database tes sementara dipertahankan untuk audit sampai dihentikan dengan `docker compose -f ../local-llm-gateway/compose.yaml stop testdb`. Hentikan hanya jika sudah tidak dipakai. Jalur biasa dapat dihentikan dari direktori Gateway dengan make down. Tidak diperlukan migrasi data backend. Kontrak lama berbasis template atau batch tidak tersedia.

## Kontrak server frontend

Contoh ini untuk route server tepercaya. Browser mengirim satu objek per panggilan ke route tersebut. Simpan pasangan indeks lokal dan hasil promise. ID masukan tidak dikembalikan backend. Jangan otomatis mengulang POST atau mencatat body.

```js
async function extract(note) {
  const r = await fetch("http://127.0.0.1:8001/v1/tools/metadata_extraction", {
    method: "POST", cache: "no-store", redirect: "error",
    signal: AbortSignal.timeout(60000),
    headers: {Authorization: "Bearer " + process.env.AI_BACKEND_API_KEY,
              "Content-Type": "application/json"},
    body: JSON.stringify(note)
  })
  const body = await r.json()
  if (!r.ok) throw new Error(body.error.code)
  return {simulated: r.headers.get("X-Simulated") === "true", result: body}
}
```

Input harus tepat id (1–128), language (de, de-DE, de-AT, de-CH) dan text (1–20.000 karakter Unicode). Batas input dan respons Gateway masing-masing 262.144 byte. Hanya text diteruskan dalam pesan user. Skema tetap di src/clinical/clinical_notes_de.json. Hasil berisi symptoms, medications, allergies_or_warnings, follow_up_actions dan uncertainty_flags. Dosis null dan daftar kosong dipertahankan. Hanya format json_schema didukung.

Setiap respons memakai Cache-Control no-store, X-Request-ID, X-Trace-ID dan X-Gateway-Request-ID bila tervalidasi. X-Simulated hanya untuk sukses. true menandakan simulasi struktur. GET /health memeriksa proses. GET /health/readiness memeriksa mode, readiness global dan akses chat-fast. local_only menunjukkan kebijakan tujuan lokal, bukan kualitas hasil.

| HTTP | Kode | Tindakan |
|---|---|---|
| 400 / 415 | invalid_json / unsupported_media_type | Periksa UTF-8, key duplikat dan application/json |
| 401 | unauthorized | Periksa key backend |
| 413 / 422 | payload_too_large / invalid_note / context_length_exceeded | Periksa ukuran dan kontrak. Batas karakter tidak menjamin muat dalam konteks. Tidak ada pemotongan otomatis |
| 429 | extraction_busy / rate_limited | Tunggu Retry-After jika tersedia, pilih sendiri permintaan yang perlu diulang |
| 502 | invalid_model_output / gateway_error | Periksa format, penolakan provider, redirect atau kontrak internal termasuk 422 dari Gateway |
| 503 | gateway_configuration_error / gateway_unavailable / local_processing_required | Periksa key upstream, capability, kesiapan dan profil. 401, 403 dan 404 upstream menjadi kesalahan konfigurasi |
| 504 | gateway_timeout | Batas waktu habis. Permintaan baru dapat mengulang inferensi |

Satu worker memproses satu inferensi dengan maksimal satu penunggu selama dua detik. Handler 55 detik, total HTTP Gateway maksimal 50 detik termasuk pemeriksaan empat detik. Gateway dibatasi 25 detik offline atau 45 detik Ollama dan sisa waktu aktual. Tidak ada retry atau fallback untuk ekstraksi. Pembatalan melepaskan slot dan menutup HTTP. Penghentian komputasi internal model tidak dijamin.

## Verifikasi

Dari AI-Backend jalankan `make verify`, kemudian `make verify-offline-stack`. Tersedia make test-unit, make test-integration dan make test-e2e. Jalankan `make -C ../local-llm-gateway verify` secara terpisah sebelum menghidupkan jalur terisolasi karena perintah itu mengganti testdb. Smoke stack membuat server sementara di port dinamis, menutupnya saat selesai, dan membiarkan testdb siap. [Matriks tes](docs/test-matrix.md) dan [hasil](docs/verification.md).

Untuk Gemma lokal yang sudah terpasang, jalankan `make smoke-ollama` saat tidak ada tes lain. Perintah memakai server terpisah dan berhenti pada kegagalan pertama. Untuk penggunaan interaktif, dari direktori Gateway jalankan `make serve-ollama-fast`, lalu dari AI-Backend jalankan `make down` dan `LLM_EXPECTED_GATEWAY_MODE=ollama make up`. Kembali dengan make demo dari Gateway, lalu make down dan make up dari backend tanpa override. Profil default offline tidak beralih otomatis ke model nyata.
