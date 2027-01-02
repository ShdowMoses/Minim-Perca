# Minim-Perca • Database Fase 1A.4 dan akses pemasok

[Migrasi awal](migrations/20270102010000_phase_1a_foundation.sql) digunakan untuk instalasi kosong.
Jangan menjalankannya lagi pada database yang sudah memuat Fase 1A.4.

[Migrasi P1-13](migrations/20270102020000_phase_1b_supplier_access.sql) terpisah dan membutuhkan
fondasi tersebut. Tinjau sebelum deployment. Perubahan memberikan mp_api akses baca version
serta INSERT dan UPDATE kolom bisnis tertentu pada suppliers. Kebijakan api_tenant dan FORCE RLS
tetap berlaku. Tujuan internal baru memakai default simulasi `mock`. Baris lama tidak diubah.
Periksa kontrak rute dan cara menguji di [panduan API](../api/DATABASE.md).

## Perubahan yang perlu ditinjau

| Audit | Keputusan |
| --- | --- |
| P0-01/02 | Pisahkan login operator, FastAPI dan koordinator. RLS mengikuti UID pemilik aktif atau satu run internal per transaksi. |
| P0-03 | INSERT run memeriksa status, versi, tenggat WIB, kuantitas, ukuran, konfirmasi dan harga sambil mengunci pesanan. |
| P0-04 | Operator membuat workshop, profil, tiga referensi pola dan harga awal secara atomik untuk satu UID yang sudah ada. |
| P1-01/03 | Bekukan penawaran pemasok dan parameter di awal. Verifikasi biaya dan efisiensi saat opsi siap. |
| P1-02 | Periksa rasio dan lapis, panjang estimasi dan aktual, lebar, identitas dan jumlah potongan. Validasi spasial tetap di Sparrow. |
| P1-04 | Koreksi atau perencanaan ulang membatalkan hasil yang tidak berlaku dan pekerjaan yang belum selesai. Riwayat tetap ada. |
| P1-05/06 | Job dan outbox dibuat bersamaan. task_id sama dengan UUID job dalam bentuk teks. Batasi satu job aktif atau sukses per lay. |
| P1-07 | Opsi hanya bisa menjadi `superseded` setelah run gagal, dibatalkan atau diganti. Saat COMMIT, pesanan `ready_for_review` harus punya run produksi sukses dan opsi siap pada versi pesanan yang sama. |
| P1-08 | Kunci pesanan sebelum run. API membatalkan lewat fungsi khusus. Uji dua urutan koreksi pesanan dan penyelesaian run. |
| P1-09 | Batasi pengambilan dan pelaporan outbox lewat fungsi. Periksa login pengambil, token, versi dan waktu kedaluwarsa setelah memperoleh kunci. |
| P1-10 | API mengunci pesanan induk sebelum meminta nomor event. Koordinator sudah mengunci pesanan lalu run aktif saat binding. Kedua jalur tetap memakai RLS pemanggil. |

## Identitas dan batas kepercayaan

- Migrasi memerlukan operator tepercaya dengan CREATEROLE, BYPASSRLS, hak pembuatan schema/tabel dan REFERENCES ke auth.users.id. Fungsi SECURITY DEFINER internal dimiliki operator ini, memakai search_path tetap, referensi tabel berkualifikasi dan grant terbatas. Jangan mengekspos mp_private lewat Data API.
- Ketiga role grup NOLOGIN tidak menerima password. Siapkan login layanan berbeda dengan NOINHERIT dan hak SET ke tepat satu grup. Jangan memberikan grup ini ke authenticator, anon, authenticated atau service_role. Login aplikasi tidak boleh memiliki hak administrasi atau keanggotaan role istimewa. Jangan pakai DATABASE_URL postgres untuk menjalankan API atau koordinator. [PostgreSQL menjelaskan pengecualian BYPASSRLS](https://www.postgresql.org/docs/17/ddl-rowsecurity.html).
- Awali setiap transaksi aplikasi dengan SET LOCAL ROLE mp_api atau mp_jobs, kemudian panggil mp_private.bind_context($1::uuid) sekali memakai parameter terikat. Untuk API, gunakan sub setelah FastAPI memvalidasi tanda tangan JWT, issuer, audience dan kedaluwarsa. Untuk koordinator gunakan ID run dari penjadwal internal. Gunakan transaksi singkat READ COMMITTED dan lepaskan koneksi sebelum memanggil Redis atau Sparrow.
- Identitas ini adalah pernyataan dari layanan tepercaya. PostgreSQL tidak memverifikasi JWT atau kepemilikan token. Jangan memberikan kredensial layanan atau akses SQL bebas kepada pengguna. Pemeriksaan saat binding tidak bisa menghilangkan BYPASSRLS dari koneksi admin yang dipakai langsung.
- mp_api mendapat profil sendiri. Hanya owner aktif bisa membuka data konveksinya. Cutter tidak dapat menelusuri pesanan. mp_jobs hanya dapat membaca kolom produksi yang diperlukan pada pesanan dan rincian ukuran untuk run yang terikat. Fungsi mp_private.pending_runs() khusus koordinator mengembalikan ID run aktif lintas workshop agar pekerjaan dapat ditemukan saat restart.
- mp_onboard hanya untuk operator. Panggil mp_private.onboard_owner dengan UID akun sintetis yang sudah ada, nama workshop, nama tampilan, kelonggaran cm, cadangan persen, batas lapis, panjang meja meter, revisi SVG, nama vendor, bahan, lebar cm, harga rupiah per meter dan referensi tujuan internal. UID duplikat membatalkan transaksi. Tidak ada pengguna Auth atau data demo yang dibuat otomatis.

## Kontrak integrasi berikutnya

1. **Pesanan.** Kunci baris dan cocokkan expected_version. Saat mengoreksi pesanan yang sedang diproses, set status ke draft atau ready sebelum mengganti item, lalu konfirmasikan selisih total pada versi terakhir. Satu transaksi koreksi menghasilkan satu versi. Tangani kegagalan validasi sampai COMMIT selesai.
2. **Perencanaan.** Buat agent_runs dengan order_version dari pemilik, kind production dan orchestrator deterministic. Pengguna boleh memilih supplier_id aktif yang cocok. Jika kosong, pilih langganan, lalu harga terendah, lalu UUID. Tanpa penawaran cocok, kembalikan PRICE_REQUIRED. Snapshot dan status planning dibuat otomatis. Buat semua opsi ketika run running, tambahkan lay saat opsi pending, lalu ubah opsi menjadi nesting.
3. **Antrean.** Kirim params.pieces dari adapter pola. INSERT nesting_jobs menghasilkan params sesuai NestingRequest dan pesan delivery_outbox. Gunakan prosedur pengiriman di bawah. UPDATE langsung pada outbox dicabut.
4. **Hasil.** Retry Celery memakai job sama, status queued dan retry_count naik satu sampai dua. Pengajuan manual berikutnya hanya setelah gagal atau batal, dengan attempt_no berurutan. Simpan status done, progress 100 dan marker valid dalam satu transaksi. Koordinator tetap harus memeriksa status akhir dan menangani duplikat tanpa menulis ulang hasil.
5. **Biaya.** Saat opsi ready, SQL menghitung ringkasan dari marker dan snapshot. Hasil calc_fabric_cost.py yang disertakan harus cocok. Efisiensi dibobot menurut panjang dan lapis pada lebar yang sama. Toleransi pembulatan masukan 0,01 poin persentase. Baseline kosong menghasilkan selisih null. Untuk menyelesaikan run, kembali ke running dari waiting_nesting lalu set succeeded setelah semua opsi selesai dan sedikitnya satu siap. Pesanan menjadi ready_for_review otomatis.
6. **Batas fase.** Belum ada penerapan login, verifikasi JWT, adapter outbox, Storage, approval G1 atau ekspor. Adapter lama di api/app/tools/nesting_queue.py masih membuat ID sendiri dan mengirim langsung. Integrasi berikutnya harus memakai ID dan payload dari database. Jangan mengirim ulang melalui dua jalur.

### Transaksi dan pembatalan

- Saat `mp_jobs` memanggil `bind_context` untuk run produksi aktif, transaksi mengunci pesanan lalu run. Ini juga berlaku untuk pembacaan yang memakai binding itu. Batasi satu pesanan per transaksi. Pesanan berbeda bisa diproses paralel. Jangan menunggu respons eksternal sambil menahan kunci.
- Setelah binding pemilik, gunakan `mp_private.cancel_run(rid uuid)` di `mp_api`. Nilai false mencakup ID tidak ada, workshop berbeda, atau run yang sudah selesai. API tidak boleh mengubah status run langsung.
- Jika PostgreSQL mengembalikan SQLSTATE `40001` atau `40P01`, batalkan transaksi. Ulangi transaksi pendek secara terbatas dengan konteks dan versi yang diperiksa ulang. Jangan mengulang efek eksternal secara otomatis.

### Penulisan event oleh API dan worker

- Gunakan transaksi singkat READ COMMITTED dengan satu pesanan. Panggil `bind_context` sebelum menulis dan biarkan trigger menentukan `seq`. Jangan mengunci run atau mengambil advisory lock sendiri dari aplikasi.
- Untuk run yang terhubung ke pesanan, `mp_api` harus bisa melihat run dan mengunci pesanan sesuai policy UPDATE. Jika pesanan sudah di luar fase yang boleh diubah, penulisan API ditolak. Saat menambah fase pesanan baru, periksa kembali aturan ini.
- Pada versi sebelumnya, API dapat memegang advisory lock saat pemeriksaan FK menunggu baris run yang dikunci worker. Worker lalu menunggu advisory lock yang sama. Sekarang API menunggu pada pesanan terlebih dahulu. Event pada pesanan yang sama dapat saling menunggu hingga transaksi selesai. Pesanan berbeda tidak memerlukan satu kunci global.
- Event untuk run terminal tetap memakai penomoran per run. Urutan untuk pembaca mengikuti `seq`. Event yang dibatalkan tidak menghabiskan nomor. Jangan menampilkan event sebelum COMMIT.

### Pengiriman pekerjaan nesting

1. Dalam transaksi koordinator, panggil `mp_private.claim_delivery(jid, ttl_seconds)` dengan UUID job. Masa berlaku standar 60 detik, rentang 1–300. Simpan `claim_token`, `claim_version`, `expires_at` di memori dan tunggu COMMIT. Jangan log token.
2. Kirim ke Celery di luar transaksi, memakai task_id dan params tersimpan. Dalam transaksi baru gunakan login database dan run yang sama, lalu panggil `mp_private.finish_delivery(jid, claim_token, claim_version, sent, error_code, retry_seconds)`. Gunakan kode kesalahan tanpa data sensitif. Waktu tunggu standar 30 detik, rentang 0–86400.
3. Jika `DELIVERY_NOT_DUE`, tunggu jadwal atau berakhirnya klaim lain. Jika `STALE_DELIVERY_CLAIM` atau `DELIVERY_UNAVAILABLE`, hentikan pelaporan dan baca ulang status. Pelapor lama tidak boleh menimpa sukses maupun kegagalan pengambil berikutnya.
4. Broker tetap bisa menerima duplikat jika koneksi putus sesudah pengiriman. Konsumen harus mengenali UUID job yang sama. Jumlah percobaan pengiriman terpisah dari batas dua retry tool dan aturan eksekusi persetujuan satu kali.

## Pengujian tanpa Supabase

Dari root repo, dengan Python 3.10+ dan image lokal postgres:17-alpine yang sudah tersedia, jalankan `python supabase/local-tests/run_local.py`. Runner membaca fixture, dua migrasi, pemeriksaan SQL dan uji konkurensi. Docker memakai --network=none, --pull=never, --rm dan tmpfs. Tidak ada mount workspace, port yang dipublikasikan atau pembacaan .env.

[Fixture](local-tests/fixture.sql) memakai pengganti auth.users dan role layanan. [Uji fungsional](local-tests/checks.sql) memeriksa akses, pembatalan, harga dan data contoh 125 kaos. [Uji konkurensi](local-tests/race.sh) memastikan dua sesi benar-benar bersaing pada sepuluh skenario. Pengamat memeriksa `pg_blocking_pids` sebelum melepas transaksi pertama. File uji hanya untuk runner lokal. Runner PostgreSQL tidak menyimulasikan Supavisor, JWT asli, Storage, Redis, webhook atau Sparrow.

Enam skenario awal mencakup pembuatan run, penomoran event antarkoordinator, job ganda, pengambilalihan klaim dan dua urutan koreksi terhadap penyelesaian run. Empat skenario P1-10 menggunakan dua identitas layanan yang berbeda.

| Uji lintas role | Hasil yang diwajibkan |
| --- | --- |
| `events_worker_first` | Worker sudah mengunci run. API menunggu dan kedua event tersimpan berurutan tanpa deadlock. |
| `events_api_first` | Dua event API tersimpan, lalu worker melihat nomor terakhir dan melanjutkan urutan. |
| `events_completion_rollback` | Penyelesaian run dan event worker dibatalkan ke savepoint. Event API memakai nomor yang dilepas dan status produksi tetap berjalan. |
| `events_terminal` | Setelah koreksi, kedua role melengkapi riwayat tanpa mengaktifkan ulang run. Urutan akhir harus 1–11. |

Uji negatif juga menolak API dari workshop lain dan worker yang terikat ke run berbeda.

## Cakupan SRS PotongPas, halaman 9–13

Matriks ini membedakan kontrol yang bisa diuji di fondasi 14 tabel dengan kriteria penerimaan yang perlu diuji lintas komponen. Asumsi MVP adalah satu jenis dan lebar kain polos per pesanan, pola standar, serta data sintetis.

| Kebutuhan | Dukungan dan batas verifikasi Fase 1A.4 |
| --- | --- |
| FR-01–04 | Profil, pemasok, pesanan, rincian ukuran dan pemeriksaan sebelum perencanaan tersedia. Uji login demo, parsing teks/foto dan tanya jawab masih memerlukan aplikasi. |
| FR-05–07, BR-03 | Referensi pola, rasio, lapis, panjang meja, korelasi job, progres dan rotasi 0°/180°. Belum ada pengecualian sudut oleh pemilik. Pratinjau arah serat, penegakan timeout dan pemeriksaan tumpang tindih membutuhkan integrasi UI dan worker. |
| FR-08, FR-11, BR-04–07 | SQL memeriksa konsumsi dengan kelonggaran per lapis dan cadangan, efisiensi, baseline per model dan harga pemasok. Baseline hanya pembanding. Perlu kartu ringkasan, draf PO dan referensi harga perca. |
| FR-09–10, FR-12–14, FR-16, BR-01–02 | Status siap ditinjau belum memberi izin cetak. Masih diperlukan persetujuan atau penolakan pemilik, permintaan alternatif, audit hash versi dan pembatalan saat isi berubah, penguncian marker, tautan tukang potong, PDF ubin 1:1, SVG, DXF, pengiriman PO, pencatatan dan klasifikasi perca, serta publikasi tawaran. Ketiga aksi kritis harus ditolak server tanpa persetujuan valid. |
| FR-15, FR-17–20 | Run, event, hasil per opsi dan parameter produksi menjadi dasar panel dan metrik. Perlu jejak tool lengkap, pembaruan langsung, agregasi penghematan dan kg perca, reset demo, notifikasi serta pengaturan pengguna. Periksa juga hak ubah jarak potongan saat menghubungkan UI. |
| NFR-01–02 | Batas nesting standar 60 detik per hamparan dapat diatur. Verifikasi halaman ≤3 detik, respons pertama ≤5 detik dan akses demo sampai 19 Januari 2027 pukul 23.59 WIB di lingkungan aplikasi. |
| NFR-03–06 | Uji lokal memakai data sintetis dan menguji isolasi RLS. Verifikasi JWT, rahasia server, pembatasan per akun, tanda tangan webhook, gerbang persetujuan dan log lengkap tetap diperlukan. Gunakan data sintetis juga untuk video. |
| NFR-07–10 | Retry job dibatasi dua kali dan kalkulasi diuji. Uji UI bahasa Indonesia pada 360 px, maksimum tiga ketukan menuju persetujuan, fallback model, eksekusi persetujuan sekali, anggaran bulanan, Flash-Lite dan README publik sembilan bagian secara terpisah. |

Sebelum penerapan pertama, periksa hak operator, pemisahan login, objek yang sudah ada dan perilaku pooler pada target. Uji lokal tidak membuktikan konfigurasi proyek Supabase.
