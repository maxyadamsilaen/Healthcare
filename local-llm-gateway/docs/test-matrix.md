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
