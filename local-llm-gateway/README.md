# Gateway lokal dengan inferensi cloud

FastAPI, LiteLLM dan audit PostgreSQL 17. Satu deployment memilih satu provider. Hanya Gateway berkomunikasi dengan vendor. Klien live ClinicOS memakai http://127.0.0.1:8000/v1 dan alias chat-fast. Demo offline ClinicOS tidak memerlukan Gateway. Semua perintah berikut dari root repo. Gunakan Python 3.11, uv dan Docker Compose.

## Default Gemini Developer API

1. Jalankan `make -C local-llm-gateway bootstrap`. Ini menyiapkan lockfile environment dan dbmate, serta membuat .env privat dengan rahasia internal acak bila belum ada. Jangan menimpa .env sebelumnya. Bandingkan nama variabel dengan [.env.example](.env.example). Hapus konfigurasi mode lama secara sadar.
2. Buka [Google AI Studio](https://aistudio.google.com/api-keys). Cabut key yang pernah terekspos. Buat key baru untuk proyek yang sesuai. Periksa **Billing Tier** proyek di AI Studio dan [panduan billing](https://ai.google.dev/gemini-api/docs/billing). Bila belum terkonfirmasi Free Tier, berhenti sebelum smoke. Jangan mengaktifkan billing atau melewati pemeriksaan akun.
3. Melalui editor lokal isi GEMINI_API_KEY hanya di local-llm-gateway/.env dengan izin 0600. Gunakan LLM_PROVIDER=gemini, GEMINI_MODEL=gemini-3.5-flash-lite dan OPENAI_ENABLED=false. Setelah memeriksa proyek itu sendiri, operator dapat mengubah GEMINI_FREE_TIER_CONFIRMED dari false ke true. Ini pernyataan operator satu kali, tidak memeriksa akun otomatis. Key dan nama model tidak membuktikan tier. Hindari menyimpan rahasia di shell history, chat, log atau URL.
4. Jalankan `make -C local-llm-gateway doctor` untuk memeriksa konfigurasi tanpa inferensi. Baca [kontrak klien](docs/client-integration.md) dan [panduan live ClinicOS](../ClinicOS-Backend/README.md#optional-live-run). Sesi smoke dibatasi sepuluh kiriman generasi. Hentikan sesi pada kegagalan teknis atau HTTP 429. Jangan jalankan layanan biasa untuk mengatasi batas sesi smoke.

Hanya untuk eksperimen privat atas lima sampel sintetis. Jangan kirim data pasien, rahasia atau data pribadi. [Ketentuan Gemini](https://ai.google.dev/gemini-api/terms) membatasi penggunaan klinis dan penggunaan layanan tanpa biaya, termasuk ketersediaan aplikasi di EEA, Swiss dan Inggris. Bahasa fixture tidak memberi izin peluncuran di wilayah tertentu. Jangan publikasikan aplikasi.

## Aktivasi OpenAI di kemudian hari

Sebelum perubahan operator, OpenAI tetap nonaktif dan tidak perlu key. Untuk aktivasi yang disengaja di kemudian hari, pilih LLM_PROVIDER=openai, OPENAI_ENABLED=true dan OPENAI_MODEL=gpt-6-luna di Gateway, isi OPENAI_API_KEY hanya di server tersebut, dan gunakan klien yang mendukung OpenAI. Klien live ClinicOS hanya menerima Gemini. Hapus rahasia provider nonaktif dari deployment. Mulai ulang Gateway dan periksa readiness. Tes OpenAI di repo menggunakan HTTP terintersepsi dan kredensial dummy. Tidak ada target live OpenAI.

## Operasi dan verifikasi

- `make -C local-llm-gateway verify` menjalankan Ruff, format, mypy, pytest, integrasi HTTP, E2E dan coverage. Tes memblokir koneksi non-loopback. Setelah cache dependensi dan image siap gunakan UV_OFFLINE=1.
- `make -C local-llm-gateway testdb` menyiapkan gateway_test di LAB_TEST_PORT default 55452, project healthcare-audit-PORT terisolasi dan tmpfs. Kredensial di .run. Identitas database dan owner diperiksa sebelum migrasi berulang. Tidak ada reset. Mematikan kontainer tmpfs akan mengakhiri data tes.
- `make -C local-llm-gateway migrate` untuk gateway_demo di 55432 menjalankan dbmate sebagai gateway_owner. Verifikasi kepemilikan port dan volume, cadangkan dahulu. Migrasi 202701010001 menambah provider nullable. Audit lama tetap berlabel asal, provider yang tidak diketahui tetap NULL. Untuk rollback setelah commit pulihkan salinan backup secara terisolasi agar riwayat baru tidak hilang.
- `make -C local-llm-gateway up` menjalankan migrasi lalu server foreground di loopback. Ctrl-C menghentikan server itu. Alternatif container dari direktori Gateway memakai `docker compose -f compose.yaml -f stack.yaml up --build api` hanya dengan volume dan port yang sudah diverifikasi. Shell mengungguli dotenv. Gunakan satu key aktif saja. Local-only serta MODE, PROFILE dan flag provider lama ditolak.
- Dihapus bersama registry Ollama/Gemma/Llama, Groq dan OpenRouter termasuk profil fast dan cloud_free, perintah demo, compare, trace, demo-clients, serve-ollama-fast, demo-ollama, demo-concurrency, demo-failover, test-live, serve-test-offline, stop-test-offline dan down lama. Tidak ada fallback, provider offline/mock/fixture atau unduhan model di aplikasi.

Lihat [arsitektur](docs/architecture.md), [kontrak](docs/client-integration.md), [matriks](docs/test-matrix.md) dan [hasil](docs/verification.md).
