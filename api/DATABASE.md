# Koneksi PostgreSQL, autentikasi dan onboarding

Gunakan Python 3.13 dari direktori `api`. Instal dependensi dengan
`python -m pip install -r requirements-dev.txt`. Gunakan skema Fase 1A.4 dan
[migrasi akses supplier](../supabase/migrations/20270102020000_phase_1b_supplier_access.sql) untuk P1-13.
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

- `uvicorn app.main:app` membuka satu pool per proses FastAPI saat startup bila URL terisi. Konfigurasi salah atau pool yang gagal tersambung menggagalkan startup. `GET /health` memeriksa proses. `GET /ready` memeriksa koneksi, fungsi konteks dan RLS pesanan, dengan respons 503 jika belum siap.
- `python -m app.coordinator` memeriksa koneksi koordinator dan menampilkan jumlah run tertunda lalu keluar. Perintah ini menggunakan environment atau, bila variabel tidak ada, `~/.minim-perca/coordinator.env`. Tidak memuat `api/.env`. Gunakan mode pengiriman eksplisit bila worker sudah tersedia.
- Setiap pool memiliki 1–4 koneksi. Hitung batas per replika dan proses. Pool menunggu koneksi maksimal 5 detik dengan antrean maksimal 16 peminta. Batas tunggu lock 3 detik dan batas per pernyataan 15 detik. Gunakan pool sinkron pada handler sinkron atau thread kerja.

## Transaksi

Pada handler FastAPI, gunakan `request.app.state.db.transaction(owner_id)` sebagai context manager.
`owner_id` harus UUID dari klaim sub JWT yang sudah diverifikasi server. Jangan ambil dari payload klien.
Untuk rute privat gunakan dependensi `VerifiedSubject`. Pemeriksaan owner memakai profil aktif
di database. Lepaskan koneksi sebelum memanggil layanan eksternal.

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

## Parsing pesanan dan batas permintaan

`POST /orders/parse` memerlukan `Authorization: Bearer <access_token>` dari sesi Supabase.
Frontend mengirim FormData dengan `text` dan/atau `photo` seperti sebelumnya. Jangan mengatur
Content-Type multipart secara manual. Batasi teks sampai 5.000 karakter dan foto JPG/PNG
sampai 10 MiB. Server membatasi total kiriman hingga 10 MiB + 64 KiB, termasuk pembungkus.
Respons sukses tetap `OrderDraft`. Validasi formulir dan kegagalan parser tetap memakai `detail`.

Setelah token terverifikasi, API memeriksa kuota, lalu role melalui RLS sebelum membaca formulir.
Profil tidak aktif atau belum ada menghasilkan 403 PROFILE_REQUIRED, cutter mendapat 403 OWNER_REQUIRED.
Tanpa token valid, respons 401. Unggahan berlebih mendapat 413.
Untuk kesalahan akses dan kuota, frontend membaca `error.code` dan `error.message`.

Gunakan `REDIS_URL` yang sama untuk seluruh replika API dalam satu lingkungan. Pisahkan Redis
pengembangan dan produksi. Klien membutuhkan izin EVAL, INCR, PTTL dan PEXPIRE pada
`mp:rate:v1:*`. Gunakan jaringan privat atau koneksi TLS terverifikasi. Identitas dalam
nama kunci berbentuk digest SHA-256. Token tidak disimpan. Ketiga variabel berikut opsional.

| Variabel | Default per 60 detik | Cakupan |
| --- | ---: | --- |
| RATE_PARSE_PER_MINUTE | 5 | Parsing per UUID |
| RATE_ME_PER_MINUTE | 60 | Pembacaan profil per UUID |
| RATE_AUTH_FAILURES_PER_MINUTE | 20 | Token hilang atau tidak valid per IP pada semua rute privat |
| RATE_SUPPLIERS_PER_MINUTE | 60 | Daftar pemasok per UUID |
| RATE_PROFILE_WRITES_PER_MINUTE | 20 | Semua perubahan workshop dan pemasok bersama per UUID |

Setiap jendela dimulai pada permintaan pertama. Penolakan tidak memperpanjang TTL.
Permintaan dengan JWT valid tetap dihitung bila pemeriksaan profil atau isi pesanan gagal.
Kegagalan autentikasi tidak mengurangi kuota akun. Alamat IP berasal dari ASGI. Saat memakai
reverse proxy, percayai forwarded headers hanya dari alamat proxy yang dikenal.

- 429 RATE_LIMITED menyertakan `Retry-After` dalam detik. Tunggu sebelum mencoba lagi.
- 503 RATE_LIMIT_UNAVAILABLE berarti kuota gagal diperiksa. Rute privat menolak
  permintaan dan Gemini tidak dipanggil. Health dan readiness tetap mengikuti fungsi sebelumnya.

## P1-13 · Pengaturan konveksi dan pemasok

Semua rute ini membutuhkan Bearer token dan profil owner aktif. Gunakan data sintetis.
Workshop berasal dari profil pengguna. Kirim JSON maksimal 16 KiB. Jangan mengirim
workshop_id, role, version, tujuan pengiriman atau kolom internal lainnya.

| Metode dan path | Kontrak |
| --- | --- |
| PATCH /v1/workshops/current | Ambil `expected_version` dari `GET /v1/me` pada `workshop.version`. Kirim sedikitnya satu dari name, city, buffer_pct, end_allowance_cm, max_layers, max_marker_len_m, time_limit_s. Hanya city yang menerima null. Hasil 200 Workshop. |
| GET /v1/suppliers | 200 dengan `items` berisi id, name, fabric_type, width_cm, price_per_m, is_regular, active, version. Tambahkan `?include_inactive=true` untuk melihat data nonaktif. |
| GET /v1/suppliers?option_id=UUID | Hanya pemasok aktif yang cocok dengan bahan dan lebar pada snapshot opsi. Langganan didahulukan, lalu harga terendah. Opsi tidak tersedia menghasilkan 404. |
| POST /v1/suppliers | Wajib menyertakan header `Idempotency-Key` berupa satu UUID non-nol. Hasil 201 Supplier. |
| PATCH /v1/suppliers/{id} | Gunakan `expected_version` dari supplier, disertai satu atau beberapa kolom pada contoh POST atau `active`. Gunakan `active: false` untuk menonaktifkan tanpa menghapus riwayat. Hasil 200 Supplier. |

Contoh JSON pembuatan pemasok

```json
{
  "name": "Pemasok Demo",
  "fabric_type": "cotton",
  "width_cm": 180,
  "price_per_m": 45000,
  "is_regular": false
}
```

Harga adalah bilangan bulat positif dalam rupiah per meter, lebar 50–320 cm.
`is_regular` opsional dan default false. Hanya satu langganan aktif per kombinasi bahan
dan lebar dalam satu workshop. Lepas status langganan sebelumnya sebelum menetapkan pengganti.
Perubahan harga dan parameter berlaku untuk run berikutnya. Referensi tujuan baru adalah
`mock` untuk simulasi internal dan tidak dikirim ke klien.

Gunakan kembali kunci dan data yang sama saat mengulang POST. Kunci berlaku selama
24 jam untuk satu pengguna, workshop dan operasi. Jika diterima saat proses masih berjalan,
respons 202 menyertakan `Retry-After` dan UUID operasi. Ulangi POST yang sama setelah jeda.
Setelah selesai, pengulangan mengembalikan hasil 201 awal walaupun supplier sudah berubah.
Kunci yang sama dengan data berbeda menghasilkan 409 IDEMPOTENCY_CONFLICT.

Untuk 409 VERSION_CONFLICT atau REGULAR_CONFLICT, muat ulang profil atau daftar pemasok dan
minta pengguna meninjau perubahan. Jangan menimpa versi baru secara otomatis. Kesalahan input
menghasilkan 422, data di luar workshop menghasilkan 404. Lihat juga 401, 403, 429 dan 503 di atas.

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
gunakan Docker lokal dengan image `postgres:17-alpine` dan `redis:7-alpine`, lalu di PowerShell jalankan

```powershell
$env:MP_TEST_POSTGRES = "1"
$env:MP_TEST_REDIS = "1"
python -m pytest -q
```

Pytest menonaktifkan dotenv aplikasi dan mengabaikan URL database host. Uji integrasi memulai
container sementara yang hanya memublikasikan port acak di 127.0.0.1. Fixture dan migrasi dijalankan
melalui docker exec di container itu. Data sintetis disimpan pada tmpfs dan container dihentikan setelah uji.
Suite menguji tanda tangan ES256 dengan kunci sintetis, respons JWKS simulasi, isolasi workshop
dan run, akses cutter, rollback onboarding, kuota Redis paralel, kedaluwarsa serta parsing
dengan Gemini tiruan. TLS Supavisor, login dan token Supabase
yang sebenarnya memerlukan verifikasi terpisah.

## Pesanan dan perencanaan produksi

Semua rute berikut memakai Bearer JWT pemilik aktif. Simpan token di sesi, jauhkan
dari URL dan log. Untuk dua POST di bawah /v1, kirim Idempotency-Key berupa UUID
baru untuk setiap aksi. Saat koneksi terputus, ulangi body dan kunci yang sama
(dalam 24 jam). Respons status processing dengan Retry-After berarti permintaan
awal masih berjalan. Gunakan Location untuk membaca kondisi terbaru setelah replay.

1. Panggil POST /orders/parse untuk membaca teks atau foto. Tampilkan warnings
   dan missing_fields dari hasil ekstraksi sebelum meminta konfirmasi pemilik.
   Parsing tidak menyimpan pesanan. Jangan meneruskan kedua field itu ke API tulis.
2. Setelah pemilik memeriksa rincian, POST /v1/orders mengembalikan 201 dan
   order_id. Contoh berikut memakai data sintetis, dengan total tertulis 120 dan
   rincian 125 potong. Ganti tanggal dengan tenggat valid menurut WIB.

```json
{
  "customer_label": "Contoh sekolah",
  "template_id": "kaos",
  "fabric_type": "cotton",
  "fabric_width_cm": 180,
  "needed_by": "2027-02-15",
  "size_qty": {"S": 30, "M": 45, "L": 40, "XL": 10},
  "stated_total": 120
}
```

3. GET /v1/orders/{order_id} mengembalikan versi, missing_fields, total_qty,
   total_mismatch dan total_confirmed. Tampilkan selisih dan minta keputusan.
   Setelah pemilik memilih memakai rincian 125, kirim PATCH /v1/orders/{order_id}
   dengan `{"expected_version":1,"confirm_total":true}`. Jika sudah dikonfirmasi
   pada formulir awal, confirm_total dapat dikirim saat POST. Gunakan flag hanya
   bila ada selisih. Saat mengoreksi, size_qty mengganti seluruh peta. Ukuran
   yang absen menjadi nol. Perubahan isi membatalkan konfirmasi lama dan run
   terkait. Baca versi hasil PATCH. Konflik versi mengharuskan muat ulang.
4. GET /v1/orders menerima status, limit (1–100, default 20) dan cursor dari
   next_cursor. Filter status mengikuti status pesanan, terpisah dari status run.
5. Saat status ready, tindakan **Siapkan produksi** mengirim POST
   /v1/orders/{order_id}/runs dengan `{"expected_version":2,"max_options":2}`.
   Pakai versi aktual. goal, supplier_id dan parent_run_id opsional. reason_code
   (retry, other_supplier, other_option) hanya berlaku dengan parent_run_id.
   Hanya satu produksi aktif per pesanan. Trigger memilih harga sesuai bahan
   dan lebar saat run dimulai. Jika PRICE_REQUIRED, lengkapi penawaran atau
   perbaiki bahan dan lebar. Jangan mengirim harga dari browser.
6. Respons 202 dengan run_id menunjuk GET /v1/runs/{run_id}. Poll setiap 2–3
   detik saat aktif. Hentikan polling pada failed, superseded, cancelled atau
   succeeded. Gunakan order_id dan run_id dari server ketika berpindah halaman.

Kuota Redis per pemilik untuk rute ini menggunakan RATE_ORDER_READS_PER_MINUTE
(default 120) dan RATE_ORDER_WRITES_PER_MINUTE (default 30). Batas JSON 16 KiB.
Server menolak metadata internal, status, harga, dan identitas workshop dari klien.

### Koordinator deterministik

Perintah `python -m app.coordinator` tetap hanya memeriksa koneksi. Opsi
`--plan-once` menulis ke database dan memerlukan DATABASE_JOBS_URL eksplisit
milik mp_jobs_login. Gunakan hanya pada target uji yang dimaksud. Uji integrasi
pytest menyiapkan database sementara sendiri tanpa perlu mengisi variabel ini.

Koordinator membaca snapshot dan preferensi jumlah opsi dari event pertama.
Ia menghitung pola SVG revisi 1 dan hamparan di luar transaksi, kemudian memeriksa
ulang status dengan kunci order dan run. Opsi, hamparan, job, outbox dan event
tersimpan bersama. Pemanggilan ulang melewati run yang sudah diproses. Kegagalan
geometri atau referensi pola menghasilkan failed dan pesanan kembali ready.
Jika transaksi terputus, hasil parsial dibatalkan dan queued dapat dicoba lagi.

### Pengiriman Celery dan hasil Sparrow

Jalankan API, koordinator dan worker sebagai tiga proses. Pasang worker dari revisi
yang sama sebelum mengaktifkan pengiriman. Worker mengenali `nesting.run` dengan
argumen `tracked=True`. Worker hanya perlu REDIS_URL dan biner Sparrow. Gunakan
Redis privat yang sama untuk broker dan hasil di kedua proses. Jangan memberikan
kredensial PostgreSQL ke worker.

Dari direktori `api`, mode tulis membutuhkan DATABASE_JOBS_URL eksplisit.
Untuk pengiriman, tentukan juga REDIS_URL di environment proses koordinator.
Pilih hanya target pengembangan terisolasi untuk latihan. Mode ini memproses
semua run produksi aktif yang ditemukan pada target tersebut.

| Perintah | Perilaku |
|---|---|
| `python -m app.coordinator --plan-once` | Menyimpan opsi dan job hingga outbox, tanpa panggilan ke broker. |
| `python -m app.coordinator --once` | Menjalankan satu putaran perencanaan, pengiriman dan pemeriksaan hasil yang sudah tersedia. |
| `python -m app.coordinator --watch` | Menjalankan putaran berulang dengan jeda dua detik. Hentikan dengan Ctrl+C. |

Koordinator mengklaim outbox selama 60 detik dengan token dan versi dari SQL.
Ia melepas transaksi, mengirim UUID dan parameter asli job, lalu melaporkan
pengiriman dengan klaim yang sama. Bila broker gagal, kesempatan pengiriman
berikutnya tersedia setelah 30 detik. Klaim kedaluwarsa dapat diambil alih.
Gangguan sesudah Redis menerima pesan dapat menghasilkan pengiriman ganda.
Worker memeriksa UUID dan nomor retry. Koordinator mengabaikan hasil ganda dan
hasil yang tiba setelah koreksi. Jangan memanggil adapter antrean lama pada alur ini.

Worker mengulang TIMEOUT atau SPARROW_FAILED paling banyak dua kali. Hasil Redis
tersedia hingga 24 jam. Koordinator yang berjalan menandai job terkirim tanpa
hasil sebagai RESULT_TIMEOUT setelah 24 jam. Angka kemajuan selama perhitungan
merupakan estimasi berbasis waktu dengan batas 95%. Hanya marker tervalidasi
yang mencapai 100%. Status done dan marker disimpan dalam satu transaksi.

### Kontrak rencana untuk UI

Gunakan token Bearer pemilik aktif. Jika GET /v1/runs/{run_id} menghasilkan
plan_available=true, panggil GET /v1/runs/{run_id}/plan. Jangan menunggu semua
opsi untuk menampilkan opsi pertama. Lanjutkan polling run hingga status akhir.

| Respons /plan | Tindakan UI |
|---|---|
| 202 Run | Belum ada opsi siap. Ikuti Retry-After dan tampilkan progres jobs. |
| 200 ProductionPlan | Tampilkan options yang selesai serta option_errors bila sebagian gagal. |
| 409 RUN_FAILED | Run gagal, dibatalkan atau sudah digantikan. Baca ulang pesanan. |
| 404 RUN_NOT_FOUND | Run tidak ada atau tidak terlihat oleh pemilik ini. |

Setiap opsi memuat id A–C, option_id, version, title, status, efficiency_pct,
cost, lays dan approval yang masih null. Setiap lay menyertakan marker.marker_id.
Gunakan GET /v1/markers/{marker_id} untuk mengambil pratinjau placements dengan
koordinat milimeter. Rotasi mengikuti serat pada 0° atau 180°. Jangan menyediakan
aksi cetak, ekspor atau pengiriman PO berdasarkan status ready_for_review saja.
Gerbang persetujuan G1 dan checkpoint LangGraph belum termasuk dalam alur ini.

Biaya dihitung dari panjang aktual, jumlah lapis, kelonggaran, cadangan dan
harga snapshot. SQL memeriksa hasil dan menghitung efisiensi berbobot panjang
dan jumlah lapis. Tampilkan fabric_m dalam meter dan cost_rp dalam rupiah.
Tanpa konsumsi manual, baseline_m dan seluruh saved_* bernilai null. Nilai
negatif berarti lebih boros. Jangan menghitung ulang biaya di browser.

### Uji integrasi penuh di Docker lokal

Siapkan image lokal postgres:17-alpine, redis:7-alpine dan minim-perca-worker-test
dari target test pada Dockerfile worker. Fixture memasang source worker saat ini
secara read-only di container. Dari direktori api jalankan di PowerShell

```powershell
$env:MP_TEST_POSTGRES = "1"
$env:MP_TEST_REDIS = "1"
$env:MP_TEST_SPARROW = "1"
python -B -m pytest -q -p no:cacheprovider
```

Fixture memakai PostgreSQL sementara, JWT sintetis, Redis terpisah, worker Celery
dan biner Sparrow asli. Pengujian ini tidak membutuhkan akses Supabase.
