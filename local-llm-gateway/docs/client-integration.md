# Kontrak internal

Hubungi hanya Gateway tepercaya pada 127.0.0.1. Kirim Bearer key client server, jangan taruh key di browser. Periksa /health dan /health/readiness lalu GET /v1/models terautentikasi. Pastikan processing=cloud, provider, mode, model, simulated dan alias cocok. Readiness 503 berarti jangan mulai inferensi baru. Tidak ada request vendor untuk probe.

Contoh bentuk payload generik untuk POST /v1/chat/completions. Ganti identifier dengan UUID teknis baru. Gunakan hanya materi sintetis yang diizinkan dan jangan menjalankan contoh ini dalam sesi smoke.

```json
{
  "model": "chat-fast",
  "messages": [{"role":"user","content":"Return the boolean true in field ok."}],
  "response_format":{"type":"json_schema","json_schema":{"name":"control","strict":true,"schema":{"type":"object","properties":{"ok":{"type":"boolean"}},"required":["ok"],"additionalProperties":false}}},
  "max_tokens":48,
  "stream":false,
  "gateway_options":{"caller_app":"example","caller_feature":"control","client_trace_id":"trace-id","client_request_id":"parent-id","require_local_processing":false,"retry":0,"fallback_strategy":"none","timeout_ms":45000}
}
```

Contoh integrasi tersedia di [adapter ClinicOS](../../ClinicOS-Backend/gateway.py). Adapter memeriksa readiness, alias dan metadata respons Gemini. Gateway tidak mengenal ID uji, jawaban atau kebijakan domain. Opsi local-only ditolak. Model mentah, URL, key dan header tambahan dalam body ditolak. Hanya alias terdaftar.

Cocokkan X-Request-ID dengan gateway_metadata.request_id dan periksa trace, mode, provider, deployment, model, simulated, attempts=1 dan fallback=false. Untuk SSE, metadata di akhir sebelum DONE pada sukses. Hentikan batch pada 429 dan hormati Retry-After bila tersedia. Jangan menyimpulkan kuota harian habis. Jangan mencoba provider lain. Periksa /v1/usage?trace=UUID dan /v1/requests/UUID atau [SQL](trace.sql) dengan scope principal. Error dan audit hanya memakai kode teknis.
