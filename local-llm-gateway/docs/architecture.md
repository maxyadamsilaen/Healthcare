# Gateway generik

```mermaid
sequenceDiagram
    participant C as Klien loopback
    participant G as FastAPI
    participant P as Policy
    participant L as LiteLLM dan transport
    participant V as Satu endpoint HTTPS
    participant D as PostgreSQL audit
    C->>G: POST chat/completions, Bearer internal
    G->>P: alias, hak klien, opsi dan deadline
    alt local-only, retry, fallback, tujuan tidak sah
        P-->>G: tolak sebelum pengiriman
    else target siap
        P-->>G: provider dan model tunggal
        G->>L: messages dan schema
        L->>V: POST terikat tujuan dan key vendor
        V-->>L: respons atau error
        L-->>G: validasi envelope, finish reason dan usage
    end
    G-->>C: alias dan metadata atau error aman
    G--)D: ringkasan teknis dan attempt
```

Policy memetakan semua alias yang diizinkan ke satu target. Client A dapat memakai chat-fast, chat-auto dan chat-smart. Client B hanya chat-fast dan chat-auto. Deadline kebijakan dan target 45000 ms. Estimasi konteks konservatif lokal dibatasi 65536 token. Ini batas aplikasi. Health dan daftar alias hanya memeriksa konfigurasi, izin dan konektivitas audit. access=untested berarti akses model belum terbukti. observed_success mencatat pernah berhasil dalam proses tersebut. simulated menandai transport injeksi tes.

[settings.py](../src/gateway/infrastructure/settings.py) membaca kredensial aktif. [sdk.py](../src/gateway/infrastructure/sdk.py) mengikat LiteLLM 1.116.0 ke AsyncOpenAI 2.54.0 sebagai protokol HTTP. Satu request, tanpa redirect, proxy environment, retry SDK, fallback, callback isi, telemetry atau unduhan harga. Transport memeriksa URL HTTPS persis, Bearer dan kesetaraan model, pesan serta schema. Header internal dibuang. Format vendor diuji pada request keluar yang dicegat. Model dengan nama lain termasuk suffix snapshot yang belum diverifikasi ditolak.

| Provider | Endpoint | Model | Parameter keluar |
|---|---|---|---|
| Gemini Developer API | https://generativelanguage.googleapis.com/v1beta/openai/chat/completions | gemini-3.5-flash-lite | max_tokens, tanpa override thinking |
| OpenAI | https://api.openai.com/v1/chat/completions | gpt-6-luna | max_completion_tokens, reasoning_effort none |

Acuan [Gemini Flash-Lite](https://ai.google.dev/gemini-api/docs/models/gemini-3.5-flash-lite) dan [kompatibilitas Google](https://ai.google.dev/gemini-api/docs/openai). Tidak diasumsikan ada padanan thinking lintas vendor. Penerimaan batas token dan schema oleh proyek Google masih membutuhkan smoke. Rujukan [GPT-6 Luna](https://developers.openai.com/api/docs/models/gpt-6-luna) dan [Chat Completions](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create). Akses model vendor belum diuji.

Audit asinkron scoped principal menyimpan UUID request baru per POST, trace, ID induk, fitur teknis, provider, alias, deployment, model, status, durasi dan token bila tersedia. Detail menghitung retry dan fallback dari jenis attempt. Tidak ada prompt, isi pesan, jawaban atau key. Token yang tidak diberikan tetap NULL. Kolom biaya lama dipertahankan, biaya baru tidak dihitung. Sukses Gateway tidak membuktikan transaksi aplikasi. Pantau audit_lost dan audit_queued via /v1/metrics.
