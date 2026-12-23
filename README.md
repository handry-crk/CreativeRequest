# CRK Creative Request

Satu pintu permintaan desain untuk semua divisi. React + Tailwind + Framer Motion (frontend), FastAPI (backend), MongoDB.

## Jalankan lokal
```bash
# backend (tanpa MongoDB: data sementara di memori)
cd backend && pip install -r requirements.txt
USE_MOCK_DB=true uvicorn server:app --reload --port 8000

# frontend (terminal lain) -> http://localhost:5173
cd frontend && npm install && npm run dev
```
Masuk pertama: ketik nama **Admin**, PIN `DEFAULT_ADMIN_PIN` (bawaan 123456). Daftar mandiri hanya untuk email `@citarasakuliner.com` (ubah lewat `ALLOWED_EMAIL_DOMAINS`) dan harus disetujui Admin di Pengaturan -> Pengguna.
Data contoh: Pengaturan -> Data -> Isi data contoh.

Uji aturan server: `python backend/test_rules.py http://localhost:8000` (pada database kosong).

## Deploy Railway
1. Unggah folder ini ke repo GitHub baru.
2. Railway -> New Project -> Deploy from GitHub repo (Dockerfile terdeteksi otomatis, satu service).
3. + New -> Database -> MongoDB. Di service app isi variabel dari `.env.example`
   (`MONGO_URL` = `${{MongoDB.MONGO_URL}}`, `USE_MOCK_DB=false`).
4. Tambah Volume di `/data` (gambar unggahan).
5. Settings -> Networking -> Generate Domain, lalu Custom Domain.

## Domain Hostinger
hPanel -> Domains -> DNS Zone -> tambah CNAME `request` ke alamat yang diberi Railway.

## Setelah deploy
1. Masuk sebagai Admin, ganti PIN (Pengaturan -> Pengguna -> Reset PIN).
2. Minta Creative Lead, desainer, dan Manager mendaftar, lalu atur role mereka di Pengaturan -> Pengguna.
3. Cek angka SLA (Pengaturan -> Jenis & SLA) dan isi tautan di Brand Kit.

## Notifikasi & info pembaruan
- Pengaju mendapat kabar di ikon lonceng saat hasil siap direview, revisi selesai dikerjakan, dan file final diserahkan.
- Email progres ke pengaju (brief diterima/dikembalikan/ditolak, hasil siap, revisi selesai, file final, pengingat) lewat akun Google Workspace:
  1. Akun pengirim mis. `creative@citarasakuliner.com` dengan Verifikasi 2 Langkah aktif.
  2. Buat App Password di myaccount.google.com/apppasswords.
  3. Isi `SMTP_USER`, `SMTP_PASS`, dan `PUBLIC_BASE_URL` di Railway, deploy ulang, lalu Pengaturan -> Email -> Kirim uji.
  Pengaju bisa mematikan email di Profil. Tim Creative tetap lewat lonceng.
- Creative Lead dan desainer juga mendapat kabar (brief baru, ditugaskan, revisi diminta, hasil disetujui, review internal).
- Pengingat otomatis sekali per hari kerja mulai 09.00 WIB: hasil belum direview 2 hari kerja, brief dikembalikan belum dilengkapi 1 hari kerja, brief belum dicek 1 hari kerja, file final belum diserahkan 1 hari kerja setelah disetujui (ke desainer, digabung), request urgent belum disetujui 1 hari kerja, dan deadline desainer (lewat, hari ini, hari kerja berikutnya, draft terlambat; digabung). Matikan dengan `DISABLE_REMINDERS=true`.
- Info pembaruan fitur tampil sekali saat pengguna masuk; Admin/Creative Lead menulisnya di Pengaturan -> Info pembaruan.

## Jam kerja & performa
- Jam kerja tim Creative bawaan: Senin-Jumat 08.00-17.00, istirahat 12.00-13.00 (ubah di Pengaturan -> Hari & jam kerja).
- SLA, deadline, dan pengingat mengikuti hari kerja itu. Lama pengerjaan di Dashboard dihitung dalam jam kerja.
- Mulai, kirim hasil, atau serah terima di luar jam kerja dicatat sebagai lembur.

## Belum termasuk di putaran ini
Lencana & Papan Apresiasi, Timeline Divisi, Mode TV, WhatsApp, job terjadwal (auto-approve, backup),
WebSocket (papan memakai polling 8 detik), unggah maskot.

## Report Direksi (menu standar crkgroup.app)

Menu **Report Direksi** (`/direksi`, hanya Creative Lead dan Admin) menyajikan bahan meeting direksi per bulan dalam 6 slide: Ringkasan Periode, Request Masuk vs Selesai per Minggu, Per Divisi Pengaju, Jenis Request & Beban Tim, Perlu Perhatian, Catatan & Keputusan Meeting. Bisa dicetak ke PDF (A4 landscape, satu slide per halaman).

- Tidak ada rumus baru: angka periode dari fungsi `dashboard()` (endpoint `/api/dashboard`), status lewat deadline dari `flags()`.
- Bulan berjalan tidak dibandingkan dalam persen dengan bulan sebelumnya untuk angka akumulatif.
- Catatan meeting tersimpan per bulan di koleksi `direksi_notes`.
- API: `GET /api/direksi/report?month=`, `PUT /api/direksi/notes?month=`, `GET /api/public-metrics/direksi?month=` (header `X-API-Key` = env `REPORT_HUB_API_KEY`; tanpa env ini endpoint tertutup). Bentuk standar untuk report.crkgroup.app.
