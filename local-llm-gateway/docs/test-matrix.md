# Matriks Gateway

Jalankan `make -C local-llm-gateway verify` dari root. Tes memakai pytest-socket dan PostgreSQL 17 terisolasi, key dummy serta transport lokal. Uji tidak menghubungi vendor. Akses akun, tagihan dan kemampuan model nyata belum dibuktikan.

| Kelompok | Bukti |
|---|---|
| tests/unit | Validasi alias, otorisasi, target nonaktif, opsi terlarang, registry, deadline, audit, streaming dan pembatalan |
| tests/contract | HTTP Bearer, model, JSON Schema, tools, SSE, status error dan trace |
| tests/integration/test_diagnostic.py | Kedua wire format, auth, header, host/path, schema array objek nullable dan enum, token 48/512, larangan tujuan lain, limit sesi 10, dotenv dan readiness |
| tests/integration/test_diagnostic.py | 400/401/403/404/429/5xx, redirect, non-JSON, terpotong, duplikasi, model berbeda, usage invalid, refusal, safety, timeout dan cancel |
| tests/integration/test_io.py | Satu kiriman, Retry-After, redaksi, scope audit, SQL, rollback dan egress diblokir |
| tests/e2e | Proses HTTP loopback, transport sintetis, paralelisme dan audit |
| AI-Backend verify-stack-test | Dua service, SDK asli, 14 pengiriman loopback, 5 transaksi dan replay |

Coverage gabungan minimal 90%, kelompok contracts, policy, settings, sdk, engine, api dan audit minimal 95%. Pengujian untuk provider yang dihapus diganti oleh penolakan mode lama dan tes kontrak vendor aktif. Hasil ada di [verifikasi](verification.md).
