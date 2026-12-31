# Menghubungkan aplikasi saya

Jalankan `make demo` dari root proyek. Di shell backend lokal yang tepercaya, muat hanya variabel untuk aplikasi yang bersangkutan. Jangan aktifkan shell tracing. Jangan kirim key ke browser. Untuk aplikasi lain, salurkan key miliknya lewat pengelola secret.

```sh
export LLM_GATEWAY_BASE_URL=http://127.0.0.1:8000/v1
export LLM_GATEWAY_API_KEY="$(. ./.env && printf %s "$CLIENT_A_KEY")"
export LLM_MODEL=chat-auto
curl --noproxy '*' -sS "$LLM_GATEWAY_BASE_URL/chat/completions" \
 -H "Authorization: Bearer $LLM_GATEWAY_API_KEY" -H 'Content-Type: application/json' \
 -d '{"model":"chat-auto","messages":[{"role":"user","content":"Tulis kata contoh dengan huruf kapital."}]}'
```

HTTPX cukup memakai path relatif. Tidak perlu library internal.

```python
import os, httpx
env = os.environ
payload = {"model": env["LLM_MODEL"], "messages": [{"role": "user", "content": "Contoh"}]}
with httpx.Client(base_url=env["LLM_GATEWAY_BASE_URL"], trust_env=False,
                  headers={"Authorization": "Bearer " + env["LLM_GATEWAY_API_KEY"]},
                  timeout=630) as http:
    response = http.post("chat/completions", json=payload).raise_for_status()
    print(response.json()["choices"][0]["message"]["content"])
```

OpenAI Python SDK memakai URL yang sudah memuat /v1.

```python
import os
from openai import OpenAI
env = os.environ
client = OpenAI(base_url=env["LLM_GATEWAY_BASE_URL"], api_key=env["LLM_GATEWAY_API_KEY"], max_retries=0)
payload = {"model": env["LLM_MODEL"], "messages": [{"role": "user", "content": "Contoh"}]}
result = client.chat.completions.create(**payload)
print(result.gateway_metadata)
for chunk in client.chat.completions.create(**payload, stream=True, stream_options={"include_usage": True},
    extra_body={"gateway_options": {"client_trace_id": "batch-1", "retry": 0, "require_local_processing": True}}):
    for choice in chunk.choices:
        print(choice.delta.content or "", end="")
```

Tambahkan satu opsi berikut per pemanggilan. Tool hanya menghasilkan permintaan fungsi. Validasi argumen dan putuskan eksekusi di aplikasi sendiri. Hasil dapat dikirim kembali sebagai pesan assistant lengkap dengan tool_calls, lalu pesan tool berisi tool_call_id dan content. Tidak ada sesi otomatis.

```python
schema = {"type": "object", "properties": {"x": {"type": "string"}}, "required": ["x"], "additionalProperties": False}
client.chat.completions.create(**payload, response_format={"type": "json_schema", "json_schema": {"name": "example", "schema": schema, "strict": True}})
client.chat.completions.create(**payload, tools=[{"type": "function", "function": {"name": "example", "parameters": schema}}], tool_choice="auto")
client.chat.completions.create(**payload, extra_body={"gateway_options": {"fallback_strategy": "specified", "fallback_models": ["chat-smart"], "client_request_id": "call-1", "timeout_ms": 30000}})
```

| Field | Aturan |
|---|---|
| model, messages | Wajib, alias persis dan 1–128 pesan system/user/assistant/tool. JSON total maksimal 262144 byte. Content teks, boleh null pada assistant dengan tool_calls. |
| temperature, max_tokens | 0–2, 1–32768. Tanpa nilai memakai default provider. Perkiraan token input ditambah margin dan reservasi output dibandingkan dengan konteks masing-masing target. Lihat README. |
| tools, tool_choice | Maksimal 32 fungsi, schema objek draft 2020-12. auto, none, required atau objek function bernama. Capability wajib juga untuk riwayat tool. |
| response_format | json_object atau json_schema. Provider mengerjakan format. Periksa ulang hasil di client. Fixture hanya mensimulasikan objek sederhana dengan nilai string. |
| stream, stream_options.include_usage | Default false. Opsi hanya saat stream. Usage dapat kosong. Metadata akhir memakai choices kosong. |
| gateway_options | Opsional. client_trace_id, client_request_id, caller_app, caller_feature dan maksimal delapan labels. Nama dan nilai string ASCII 1–80 huruf, angka, titik, garis bawah, titik dua atau tanda minus. Jangan isi data sensitif. |
| fallback_strategy | auto untuk daftar alias, none untuk satu target, specified untuk 1–3 alias alternatif yang unik dan berizin. Retry terpisah 0 atau 1, default 1. require_local_processing default false, true menolak eksternal. |
| timeout_ms | 1 sampai deadline server. Offline 30000 ms, Ollama 600000 ms. |

Semua /v1 memerlukan Bearer. GET models mengembalikan alias sendiri. GET usage mendukung trace, alias, status, start inklusif dan end eksklusif (ISO UTC), limit 1–100 default 25 dan offset default 0. Baca GET requests/{request_id} dengan UUID X-Request-ID. Penyimpanan async bisa terlambat. Trace dan ID client tidak menjamin idempotensi.

| HTTP | Tindakan |
|---|---|
| 400, 422 | Perbaiki konteks, fitur, JSON atau opsi. |
| 401, 403 | Periksa key dan izin alias termasuk seluruh alternatif. |
| 404 | Alias tidak ada atau detail tidak terlihat. |
| 429 | Tunggu kuota tersedia. Jangan mengulang tanpa batas. |
| 502 | Periksa provider, termasuk kredensial provider. |
| 503, 504 | Periksa readiness dan deadline. Ulangi hanya jika aman. |

SSE sukses berakhir dengan [DONE] sekali. Saat error setelah HTTP 200, simpan status gagal, buang fragmen tool yang belum lengkap, jangan sambung jawaban baru ke hasil lama. Tutup stream untuk membatalkan. Periksa event error atau akhir tanpa [DONE] memakai HTTP mentah bila perlu. SDK bisa mengubah event error menjadi exception. Percobaan baru menghasilkan UUID baru dan mungkin mengulang pemakaian.
