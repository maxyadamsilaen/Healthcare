# Matriks pengujian

Nama relatif terhadap tests/. Jalankan dengan pytest melalui Makefile. Akses HTTP memakai socket loopback asli. Hanya target cloud pada MockTransport dan tes unit yang mengganti batas adapter.

| File | Tes | Bukti |
|---|---|---|
| unit/test_rules.py | test_invalid, test_settings, test_cost_policy | Kontrak, YAML, duplikasi, siklus, principal ketiga, key dan izin cloud |
| unit/test_rules.py | test_exclusion, test_properties | Alias, capability, batas konteks, status, budget, token nonnegatif dan harga hilang |
| unit/test_rules.py | test_retry, test_limits, test_cancel | Urutan, batas 1+3+3, kuota, timeout, backoff, pembatalan |
| unit/test_rules.py | test_locked, test_workers | Tidak ada replay untuk 0–7 fragmen, antrean penuh, timeout, shutdown dan izin audit |
| contract/test_http.py | test_minimal, test_sse, test_tools | OpenAI SDK, payload dan header, trace privat, Unicode, tool-only, hasil tool dan schema |
| contract/test_http.py | test_interrupt, test_disconnect, test_auth | Iterator kosong, error awal, argumen terpotong, disconnect HTTP, validasi dan sentinel |
| integration/test_io.py | test_database | PostgreSQL 17, FK, indeks, izin, rollback unique |
| integration/test_io.py | test_retry_http, test_mapping | Jumlah panggilan HTTP, error aman, Retry-After |
| integration/test_io.py | test_transport, test_egress | Pemetaan cloud dan Ollama pada transport lokal, larangan koneksi eksternal |
| integration/test_io.py | test_compare | Hasil independen saat satu target gagal |
| e2e/test_experiments.py | test_clients, test_restart | Dua principal, 403/404, pemetaan berganti pada restart |
| e2e/test_experiments.py | test_concurrency, test_trace | Barrier provider, checkout pool, pagination, UUID dan USD 0,18 sintetis |
| e2e/test_experiments.py | test_failover | 429, timeout dan sukses, satu UUID, tiga ordinal |
| unit/test_rules.py | test_stream_boundaries, test_deadline_and_priority, test_duplicate_principal | Timeout antrean dan iterator, variasi bahasa, tie-break dengan seed, duplikasi identitas |
| integration/test_io.py | test_trace_sql, test_probe_failure | SQL dengan parameter, isolasi dan kegagalan readiness |
| live/test_local.py | test_local | Opt-in lewat make test-live pada Gateway mode Ollama |

## Regresi integrasi

| File | Tes | Bukti |
|---|---|---|
| unit/test_regression.py | test_nested_fixture, test_sample_types, test_sample_limits | Contoh bertingkat, enum, dua alternatif nullable, array kosong, batas dan referensi terlarang |
| unit/test_regression.py | test_bytes_not_tokens, test_boundary_and_fallback, test_too_long, test_default_reserve | Unicode, byte terpisah dari estimasi, counter deterministik, tepat muat dan satu token berlebih, tools dan alternatif |
| unit/test_regression.py | test_start_empty, test_fast_profile, test_server_profile | Status awal kosong, hanya small tersedia di profil fast, pemilihan di server |
| integration/test_readiness.py | test_actual_schema, test_chunked_limit | Payload HTTP aktual LiteLLM dan limit saat transfer bertahap |
| integration/test_readiness.py | test_unready_and_recovery, test_coalescing, test_fast_only, test_failed_initial_probe_then_restore | Hanya large, kegagalan DB, timeout, respons rusak, dua probe, pemulihan startup dan tanpa restart |
| integration/test_readiness.py | test_disconnect_before_reply | Putus sebelum respons membatalkan pekerjaan dan tercatat di audit |

Pemeriksaan test_default_reserve membandingkan reservasi default dengan max_tokens eksplisit. Laporan terbaru termasuk jumlah dan coverage ada di [verifikasi integrasi](../../AI-Backend/docs/verification.md).
