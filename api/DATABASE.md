# Koneksi PostgreSQL, autentikasi dan onboarding

Gunakan Python 3.13 dari direktori `api`. Instal dependensi dengan
`python -m pip install -r requirements-dev.txt`. Aplikasi memerlukan skema Fase 1A.4.
Startup aplikasi tidak menjalankan migrasi.

| Proses | Konfigurasi | Login dan grup |
| --- | --- | --- |
| FastAPI | `DATABASE_URL` dari environment atau `api/.env` | `mp_api_login` → `mp_api` |
| Koordinator | `DATABASE_JOBS_URL` dari environment proses | `mp_jobs_login` → `mp_jobs` |
| CLI operator | `DATABASE_OPERATOR_URL` dari berkas eksplisit | `mp_operator_login` → `mp_onboard` |

Jalankan keduanya dalam proses terpisah. Jangan memasukkan URL admin, onboarding atau koordinator ke environment API.
Worker geometri Sparrow hanya memerlukan broker. Di Supabase gunakan Session Pooler port 5432,
username `LOGIN.PROJECT_REF` dan password dengan percent-encoding. Sertakan
`?sslmode=verify-full&sslrootcert=/lokasi/ca.crt` pada URI. File CA harus dapat dibaca oleh proses
pada mesin yang menjalankannya. Sesuaikan jalur Windows saat deploy ke Linux.
Untuk PostgreSQL lokal gunakan username tanpa akhiran proyek. Hanya koneksi loopback yang menerima
`sslmode=disable`. Jangan menyimpan URL nyata dalam repo, log atau berkas contoh.

## Menjalankan layanan

- `uvicorn app.main:app` membuka satu pool per proses FastAPI saat startup bila URL terisi. Konfigurasi salah atau pool yang gagal tersambung menggagalkan startup. Tanpa URL, parser lama tetap tersedia. `GET /health` memeriksa proses. `GET /ready` memeriksa koneksi, fungsi konteks dan RLS pesanan, dengan respons 503 jika belum siap.
- `python -m app.coordinator` memeriksa koneksi koordinator dan menampilkan jumlah run tertunda lalu keluar. Perintah ini menggunakan environment atau, bila variabel tidak ada, `~/.minim-perca/coordinator.env`. Tidak memuat `api/.env`. Pengambilan dan pengiriman job outbox belum diaktifkan.
- Setiap pool memiliki 1–4 koneksi. Hitung batas per replika dan proses. Pool menunggu koneksi maksimal 5 detik dengan antrean maksimal 16 peminta. Batas tunggu lock 3 detik dan batas per pernyataan 15 detik. Gunakan pool sinkron pada handler sinkron atau thread kerja.

## Transaksi

Pada handler FastAPI, gunakan `request.app.state.db.transaction(owner_id)` sebagai context manager.
`owner_id` harus UUID dari klaim sub JWT yang sudah diverifikasi server. Jangan ambil dari payload klien.
Untuk rute privat gunakan dependensi `VerifiedSubject`. Rute lama `POST /orders/parse` tetap
terbuka untuk kompatibilitas. Koordinasikan proteksinya dengan frontend sebelum membuka akses publik.

Pada proses koordinator gunakan `with coordinator_database() as jobs` sekali setelah fork.
Ambil ID dari `jobs.pending_runs()` lalu gunakan `with jobs.transaction(run_id) as cur`
untuk satu run per transaksi. Panggil Redis, Celery, Gemini atau Sparrow setelah keluar dari transaksi.

Keduanya menghasilkan cursor. Gunakan parameter terikat untuk nilai. Jangan mengatur role, konteks,
commit atau rollback secara manual. Context manager menetapkan READ COMMITTED, SET LOCAL ROLE dan
bind_context, lalu commit saat keluar normal atau rollback ketika terjadi error. Tunggu sampai blok
selesai sebelum menyatakan sukses karena constraint dapat gagal pada saat commit.
Pool membuang state sesi sebelum koneksi dipakai ulang.

## Fase 1B.2 · GET /v1/me

Isi `SUPABASE_URL` dengan origin `https://<project-ref>.supabase.co` dan gunakan
`DATABASE_URL` untuk proyek yang sama. API mencocokkan project ref pada URI Session Pooler.
Verifikasi memakai kunci publik dari `/auth/v1/.well-known/jwks.json`. Tidak diperlukan
secret JWT atau kunci admin. `/ready` tetap memeriksa database saja.

Frontend melakukan login Supabase dan mengirim `Authorization: Bearer <access_token>`.
Server memeriksa ES256 dan kid, issuer persis `SUPABASE_URL/auth/v1`, audience dan role
`authenticated`, waktu penerbitan dan kedaluwarsa, is_anonymous false dan sub UUID non-nol.
JWKS disimpan hingga 5 menit per proses. Kid baru dapat memicu refresh dengan jeda minimal
10 detik antarpercobaan. Saat cache kedaluwarsa dan sumber kunci gagal, akses ditolak.
Verifikasi lokal tidak memeriksa pencabutan sesi secara langsung di Supabase.

Server mengikat sub ke transaksi API sebelum membaca profil aktif dengan RLS.
Peran aplikasi berasal dari profiles. Respons 200 berisi user_id, display_name, role, active,
version profil, workshop_id dan workshop dengan version tersendiri. Detail workshop bernilai
null bagi cutter. Respons membawa `Cache-Control: no-store` dan `X-Request-ID`.

| HTTP | error.code | Tindakan |
| --- | --- | --- |
| 401 | UNAUTHORIZED / INVALID_TOKEN | Periksa sesi dan perbarui token. |
| 403 | PROFILE_REQUIRED | Operator memeriksa status profil dan onboarding. |
| 503 | AUTH_UNAVAILABLE / DATABASE_UNAVAILABLE | Periksa konfigurasi dan ketersediaan layanan. |

Respons gagal memuat `error.code`, `error.message`, `error.retryable` dan `request_id`.
Jangan mencatat header Authorization, token, atau URL berkredensial.

## CLI onboarding owner

Pastikan UID ada di Auth, email terkonfirmasi, akun aktif dan belum memiliki profil.
Operator memeriksa prasyarat ini secara terpisah. Role onboarding tidak membaca auth.users.
Simpan input JSON di luar repo. Gunakan UID sintetis berikut hanya untuk latihan validasi.

```json
{
  "uid": "12345678-1234-4123-8123-123456789abc",
  "workshop_name": "Workshop Lokal", "owner_name": "Owner Lokal",
  "allowance_cm": 2, "buffer": 3, "layers": 20, "table_m": 10,
  "pattern_revision": "1", "vendor": "Vendor", "material": "cotton",
  "width_cm": 180, "price": 45000, "destination": "mock"
}
```

Buffer dalam persen dan harga dalam rupiah per meter. Dari direktori api, validasi format
tanpa koneksi database dengan `python -m scripts.onboard_owner /lokasi/owner.json`.

Penulisan memerlukan kedua opsi `--apply` dan `--env-file /lokasi/operator.env` setelah
target disetujui. CLI hanya menggunakan DATABASE_OPERATOR_URL dari berkas tersebut.
Setelah memverifikasi login, CLI memakai SET LOCAL ROLE mp_onboard dan memanggil
mp_private.onboard_owner satu kali dalam satu transaksi. Hasilnya satu workshop, satu
profil owner, tiga template pola dan satu supplier. Catat workshop ID yang dikembalikan.
Jika koneksi putus saat commit, periksa profil dan workshop sebelum mengulang.
UID duplikat atau tidak dikenal menggagalkan transaksi. Jangan memberikan hak operator ke API.

## Regresi lokal

Dari `api`, jalankan `python -m pytest -q` untuk uji biasa. Untuk menyertakan uji integrasi,
gunakan Docker lokal dengan image `postgres:17-alpine` yang sudah tersedia, lalu di PowerShell jalankan

```powershell
$env:MP_TEST_POSTGRES = "1"
python -m pytest -q
```

Pytest menonaktifkan dotenv aplikasi dan mengabaikan URL database host. Uji integrasi memulai
container sementara yang hanya memublikasikan port acak di 127.0.0.1. Fixture dan migrasi dijalankan
melalui docker exec di container itu. Data sintetis disimpan pada tmpfs dan container dihentikan setelah uji.
Suite menguji tanda tangan ES256 dengan kunci sintetis, respons JWKS simulasi, isolasi workshop
dan run, akses cutter serta rollback onboarding. TLS Supavisor, login dan token Supabase
yang sebenarnya memerlukan verifikasi terpisah.
