# Verifikasi integrasi lokal

Checkout ba33f4d0b6f62d7a72cc5afd4f5924e2e0e40182, 31 Desember 2026, macOS Intel RAM 8 GB, Python 3.11.18, uv 0.14.0, Docker 27.4.0, PostgreSQL 17 dan dbmate 2.39.0. Tidak ada model diunduh atau panggilan cloud. Kedua aplikasi memakai lingkungan dan lockfile terpisah.

## Keputusan

**Simulasi frontend lulus.** Backend 127.0.0.1:8001 diuji dengan Gateway hasil perubahan pada 127.0.0.1:18000, fixture 18111 dan testdb 55433. Port demo 8000 dan 8111 sudah dipakai proses versi sebelumnya. Keduanya dipertahankan. Tidak ada pengujian UI atau perubahan frontend.

**Demo Gemma gagal.** Uji pertama yang dingin menerima HTTP 504 dalam 47,005 detik. Pada percobaan kedua Gemma sudah dimuat melalui operasi eksplisit dengan input kosong. Request pertama kembali menghasilkan 504 dalam 46,862 detik. Audit kedua percobaan menunjukkan masing-masing satu attempt pada gemma3:4b melalui small, tanpa fallback, simulated=false dan deadline habis. Batas request Gateway 45 detik. Pembatalan dan penutupan resource dapat menambah waktu yang terukur. Kedua percobaan di bawah 55 detik sebagai respons error. Tidak ada hasil lengkap tepat waktu. Kasus 2–5 dihentikan sesuai aturan gagal pada contoh pertama. Tidak ada hasil untuk dinilai maknanya. Dukungan inferensi json_schema Gemma untuk kasus ini belum terbukti. Tidak ada pengalihan ke json_object. Ulangi make smoke-ollama di AI-Backend saat mesin cukup longgar. Layanan saat ini tidak ditujukan untuk penggunaan pada pasien.

## Audit dan regresi

Baseline Gateway 87 lulus setelah Docker selesai startup. Sebelum perubahan, kelima pengujian pada tests/unit/test_regression.py versi awal gagal. Setelah perbaikan, kasus tersebut dan tes tambahan lulus.

| Temuan | Sebelum | Sesudah | Bukti |
|---|---|---|---|
| A | Properti array diisi string | Contoh bersarang valid, enum dan null terjaga | test_nested_fixture, test_sample_types, test_actual_schema |
| B | Byte dianggap token. Overrun dilaporkan incompatible | Input yang muat diterima, kelebihan konteks terpisah dan nol inferensi | test_bytes_not_tokens, test_too_long, test_boundary_and_fallback |
| C | Profil fast ditolak dan jalur dua model diwajibkan | Satu target aktif, timeout backend offline 25 detik atau Ollama 45 detik | test_fast_profile, test_fast_only, test_payload, test_health_auth |
| D | Semua target dianggap siap sebelum probe | Mulai kosong, gagal tertutup, refresh dan pulih | test_start_empty, test_failed_initial_probe_then_restore, test_unready_and_recovery, test_coalescing |

Pada percobaan pengembangan, tes pemulihan pernah mendapat 502 akibat penggantian adapter sebagian. Tes akhir menyuntikkan timeout probe lalu memulihkan probe asli pada instance yang sama. Bootstrap key juga diperbaiki dan diuji idempotensinya.

## Suite akhir

Kedua make verify menjalankan Ruff check, format check dan mypy pada modul runtime dengan --follow-imports=skip. Semua lulus. Jalankan dari tiap direktori. Gateway memeriksa migrasi dari nol dan penerapan kedua pada testdb. Jangan jalankan saat testdb dipakai layanan lain.

| Service | Unit | Contract | Integrasi | E2E | Lulus | Gagal / skip | Line | Branch | Gabungan | Kritis |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Gateway | 64 | 21 | 16 | 7 | 108 | 0 / 0 | 99,24% | 97,06% | 98,79% | 98,79% |
| AI-Backend | 42 | termasuk unit | 39 | 2 | 83 | 0 / 0 | 98,78% | 94,32% | 97,84% | 97,75% |

Gateway memiliki 17 peringatan dari TypedDict Pydantic dan pengujian pemblokiran koneksi. Backend memiliki satu peringatan koneksi sengaja diblokir. Laporan lokal masing-masing di reports/junit.xml, reports/coverage.json, reports/coverage.xml, reports/html/index.html. Log verifikasi Gateway di reports/integration-verify.log, backend di reports/verify.log. Gate 90% global dan 95% kritis. Suite live lama untuk chat-smart tidak dijalankan.

## Lima request terpisah

Hasil make verify-offline-stack dengan data sintetis. Jalur memakai dua proses aplikasi, HTTP loopback, LiteLLM, fixture terprogram dan PostgreSQL tes. Lima request backend, lima POST Gateway, lima panggilan provider, lima UUID berbeda, satu attempt per UUID dan nol kehilangan audit. Setiap respons melewati Pydantic dan Draft 2020-12. Latensi diukur dari pemanggil sampai backend mengembalikan respons.

| Urutan | HTTP | Schema | Simulasi | ms | Attempt | Review isi |
|---|---:|---|---|---:|---:|---|
| 1 | 200 | Valid | Ya | 280 | 1 | Tidak dinilai |
| 2 | 200 | Valid | Ya | 77 | 1 | Tidak dinilai |
| 3 | 200 | Valid | Ya | 67 | 1 | Tidak dinilai |
| 4 | 200 | Valid | Ya | 54 | 1 | Tidak dinilai |
| 5 | 200 | Valid | Ya | 83 | 1 | Tidak dinilai |

Pengujian tambahan memakai lima contoh yang disediakan hanya melalui stdin offline tanpa penyimpanan sumber. Lima schema valid. Profil 4096 memilih small untuk 5/5 pada reservasi 256 dan 5/5 pada 512 tanpa inferensi nyata. Ukuran byte mencakup payload lengkap JSON ringkas.

| Urutan | Byte | Estimasi input | Total dengan 256 | Total dengan 512 |
|---|---:|---:|---:|---:|
| 1 | 4075 | 1269 | 1684 | 1940 |
| 2 | 4100 | 1277 | 1693 | 1949 |
| 3 | 4073 | 1268 | 1683 | 1939 |
| 4 | 4057 | 1263 | 1678 | 1934 |
| 5 | 4042 | 1258 | 1672 | 1928 |

Stub domain membuktikan bahwa nilai ambigu dan negasi yang sudah dikodekan dapat dipertahankan oleh API. Hanya POST ketiga mendapat 503 di tes gangguan, dan pengulangan manual menghasilkan total enam POST serta lima hasil. Dua slot khusus tes menerima respons terbalik tanpa tertukar. Tes ini tidak mengukur kualitas ekstraksi klinis. Tidak ada klaim verifikasi oleh dokter.

Perintah aktual mencakup make doctor dan make verify di kedua proyek, make verify-offline-stack, make smoke-ollama dua kali, make serve-test-offline di Gateway, make bootstrap dua kali, make up dengan URL alternatif, skrip client dan make down lalu make up kembali. Untuk reproduksi lihat README.
