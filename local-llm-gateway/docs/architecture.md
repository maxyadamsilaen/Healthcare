# Arsitektur lokal

```mermaid
flowchart LR
  A[Service A] --> G[FastAPI]
  B[Service B] --> G
  C[CLI] --> G
  G --> R[Registry dan budget Python]
  R --> L[LiteLLM acompletion]
  L --> P[Fixture atau Ollama atau cloud opt-in]
  R --> Q[Antrean audit]
  Q --> W[7 worker]
  W --> D[(PostgreSQL 17)]
  G -->|audit per principal| D
```

Client menyusun konteks, memilih alias, menjalankan tool yang diizinkan dan memakai hasil. Gateway memeriksa Bearer, validasi, izin, capability, konteks dan readiness. Provider menjalankan model. Tidak ada penyimpanan percakapan. Konfigurasi dipercaya hanya setelah validasi startup. Tag lokal diperiksa melalui api/show. Flag lokal membatasi tujuan, tidak menyatakan lokasi geografis cloud.

Pola RevComm mengilhami pemisahan failover varian, fallback reguler dan batas iterator. Di lab, host/Compose mengganti EKS, Ollama mengganti Bedrock, asyncpg langsung ke PostgreSQL mengganti RDS Proxy dan Aurora. Retry dipusatkan di use case, retry SDK nol. Audit per attempt merupakan tambahan lokal.

```mermaid
sequenceDiagram
 participant C as Client
 participant G as Gateway
 participant P as Provider
 participant Q as Antrean
 C->>G: alias dan messages
 G->>P: satu target
 P-->>G: teks, JSON atau tool_calls
 G->>Q: ringkasan dan attempts
 G-->>C: alias dan metadata
```

```mermaid
sequenceDiagram
 participant G as Gateway
 participant A
 participant B
 participant C
 G->>A: initial
 A-->>G: 429
 G->>A: retry setelah backoff
 A-->>G: 503
 G->>B: failover credential berbeda
 B-->>G: timeout
 G->>C: fallback model lain
 C-->>G: sukses
```

Default maksimal satu retry tambahan per target, satu failover dan dua fallback, total empat termasuk retry. Jitter hingga 50 ms di atas 100 ms dikali dua pangkat indeks retry, minimum mengikuti Retry-After. Deadline monotonic mencakup antre slot, backoff dan pembacaan stream. Timeout attempt 15 detik offline dan 540 detik Ollama. Kesalahan permanen menghentikan routing. Error terakhir menentukan respons, deadline menang saat habis. Urutan ordinal dan reason merekam asal perpindahan. Deduplikasi mempertimbangkan endpoint, model dan kredensial efektif. Varian prioritas sama diacak.

```mermaid
sequenceDiagram
 participant C as Client
 participant G as Gateway
 participant P as Provider
 G->>P: buka stream
 P-->>G: iterator
 Note over G: target terkunci
 alt pembacaan pertama gagal
 G-->>C: error HTTP JSON
 else sudah ada delta
 P-->>G: delta
 G-->>C: 200 SSE
 P--xG: stream putus
 G-->>C: event error tanpa DONE
 G->>P: tutup iterator
 end
```

```mermaid
erDiagram
 llm_usage_logs ||--o{ provider_attempts : mencatat
 llm_usage_logs {
 uuid request_id PK
 text principal
 text trace
 text alias
 timestamptz started
 float duration
 float ttft
 numeric usd
 }
 provider_attempts {
 uuid request_id PK,FK
 int ordinal PK
 text deployment
 text kind
 text reason
 text status
 float duration
 }
```

Pool 1–5 koneksi per proses, terpisah dari 12 slot inferensi. Antrean 256 item menolak entri baru saat penuh. Log JSON audit_lost melaporkan kehilangan. Worker menyimpan ringkasan dan attempt dalam satu transaksi dengan timeout 10 detik, drain shutdown lima detik. Proses mati mendadak bisa kehilangan data. Periksa /usage dan [SQL](trace.sql) untuk metrik. Durasi dalam ms, ttft dihitung hingga konten atau tool pertama. Rentang trace memperhitungkan tumpang tindih. USD adalah estimasi Decimal dengan sembilan desimal, pembulatan half-even. Cache dan reasoning tidak ditambahkan lagi. Null berarti token atau harga tidak diketahui. Tidak ada tagihan aktual. USD simulasi dihitung terpisah. Queue tidak merekam input, output atau argumen. ID metadata harus teknis.

GET /v1/metrics memerlukan Bearer dan hanya mengembalikan penghitung operasional tingkat proses untuk antrean, insert aktif, audit hilang, koneksi pool dan koneksi idle. Tidak memuat ID client atau metrik token milik principal lain.
