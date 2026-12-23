"""CRK Creative Request — FastAPI backend.

Satu service: API di /api, React build (frontend/dist) di /.
Semua aturan bisnis ditegakkan di server.
"""
import asyncio
import csv
import hashlib
import hmac
import io
import json
import logging
import os
import re
import secrets
import time
import urllib.request
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from fastapi import Body, Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse

log = logging.getLogger("creative-request")
logging.basicConfig(level=logging.INFO)

# ---------------------------------------------------------------- config
MONGO_URL = os.environ.get("MONGO_URL", "")
DB_NAME = os.environ.get("DB_NAME", "creative_request")
USE_MOCK_DB = os.environ.get("USE_MOCK_DB", "false").lower() == "true"
SECRET_KEY = os.environ.get("SECRET_KEY", "ganti-secret-ini")
DEFAULT_ADMIN_PIN = os.environ.get("DEFAULT_ADMIN_PIN", "123456")
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "")
# Domain email yang boleh daftar mandiri (pisahkan dengan koma). Kosongkan untuk mengizinkan semua.
ALLOWED_EMAIL_DOMAINS = [d.strip().lower().lstrip("@") for d in os.environ.get("ALLOWED_EMAIL_DOMAINS", "citarasakuliner.com").split(",") if d.strip()]
# Email notifikasi (opsional). Tanpa RESEND_API_KEY, notifikasi hanya muncul di aplikasi.
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "")
EMAIL_FROM = os.environ.get("EMAIL_FROM", "Creative Request <onboarding@resend.dev>")
CORS_ORIGINS = [o.strip() for o in os.environ.get("CORS_ORIGINS", "*").split(",") if o.strip()]
DATA_DIR = Path(os.environ.get("DATA_DIR", "/data"))
WIB = ZoneInfo("Asia/Jakarta")
SESSION_DAYS = 30

ROOT = Path(__file__).resolve().parent
DIST = ROOT.parent / "frontend" / "dist"

try:
    UPLOAD_DIR = DATA_DIR / "uploads"
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
except OSError:  # tanpa Volume (mis. lokal): pakai folder di samping kode
    UPLOAD_DIR = ROOT / "data" / "uploads"
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

if USE_MOCK_DB or not MONGO_URL:
    from mongomock_motor import AsyncMongoMockClient

    client = AsyncMongoMockClient()
    log.warning("DATABASE SEMENTARA (in-memory). Data hilang saat restart. Isi MONGO_URL dan USE_MOCK_DB=false.")
else:
    from motor.motor_asyncio import AsyncIOMotorClient

    client = AsyncIOMotorClient(MONGO_URL)
db = client[DB_NAME]

if SECRET_KEY == "ganti-secret-ini":
    log.warning("SECRET_KEY masih nilai bawaan. Ganti di environment.")
if DEFAULT_ADMIN_PIN == "123456":
    log.warning("DEFAULT_ADMIN_PIN masih nilai bawaan. Ganti di environment.")

app = FastAPI(title="CRK Creative Request")
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------------------------------------------------------------- constants
ROLES = ["Requester", "Manager Divisi", "Creative Lead", "Designer", "Admin"]
LEAD_ROLES = {"Creative Lead", "Admin"}
CREATIVE_ROLES = {"Creative Lead", "Designer", "Admin"}

S_DRAFT = "Draft"
S_URGENT = "Menunggu Persetujuan Urgent"
S_SUBMITTED = "Diajukan"
S_INCOMPLETE = "Perlu Dilengkapi"
S_QUEUE = "Antre"
S_WORK = "Dikerjakan"
S_INTERNAL = "Review Internal"
S_REVIEW = "Review Requester"
S_REVISION = "Revisi"
S_APPROVED = "Disetujui"
S_DONE = "Selesai"
S_REJECTED = "Ditolak"
S_CANCELLED = "Batal"

PIPELINE = [S_SUBMITTED, S_INCOMPLETE, S_QUEUE, S_WORK, S_INTERNAL, S_REVIEW, S_REVISION, S_APPROVED, S_DONE]
ACTIVE_FOR_DESIGNER = {S_QUEUE, S_WORK, S_INTERNAL, S_REVIEW, S_REVISION}
CLOSED = {S_APPROVED, S_DONE, S_CANCELLED, S_REJECTED}
MAX_REVISIONS = 2

BRIEF_CHECK_ITEMS = [
    "Tujuan jelas",
    "Copywriting final",
    "Referensi ada",
    "Ukuran & format jelas",
    "Aset tersedia",
    "Tanggal realistis",
]
INTERNAL_REVIEW_ITEMS = [
    "Warna sesuai brand",
    "Logo sesuai aturan",
    "Typography sesuai guideline",
    "Ukuran & format sesuai",
    "Ejaan benar",
    "Food styling sesuai aturan (atau tidak relevan)",
]

BRIEF_FIELDS = [
    "title", "type", "media", "brand", "outlet", "neededDate", "purpose", "objective",
    "audience", "references", "copy", "copyFinal", "copyApprovedBy", "copywriter",
    "assetLink", "useBrandAssets", "outputs", "notes", "urgentReason",
]

DEFAULT_SETTINGS = {
    "id": "main",
    "types": [
        {"name": "Konten Feed / Story / Carousel", "media": "Digital", "minLeadDays": 3, "draftDays": 2, "icon": "image"},
        {"name": "Flyer / Poster / Voucher", "media": "Digital atau Cetak", "minLeadDays": 3, "draftDays": 2, "icon": "ticket"},
        {"name": "Banner / X-Banner / Spanduk / POSM", "media": "Cetak", "minLeadDays": 5, "draftDays": 3, "icon": "flag"},
        {"name": "Menu / Price List", "media": "Digital atau Cetak", "minLeadDays": 5, "draftDays": 3, "icon": "utensils"},
        {"name": "Kemasan / Label / Stiker", "media": "Cetak", "minLeadDays": 10, "draftDays": 5, "icon": "package"},
        {"name": "Video / Reels / Motion", "media": "Video", "minLeadDays": 5, "draftDays": 3, "icon": "clapperboard"},
        {"name": "Deck / Presentasi", "media": "Digital", "minLeadDays": 3, "draftDays": 2, "icon": "presentation"},
        {"name": "Dokumen internal / Template surat", "media": "Digital", "minLeadDays": 2, "draftDays": 1, "icon": "file-text"},
        {"name": "Resize / Adaptasi desain lama", "media": "Digital atau Cetak", "minLeadDays": 1, "draftDays": 1, "icon": "scaling"},
        {"name": "Lainnya", "media": "-", "minLeadDays": None, "draftDays": None, "icon": "sparkles"},
    ],
    "divisions": [
        {"name": "Marketing", "code": "MKT", "color": "#D7191F", "emoji": "📣"},
        {"name": "Operasional", "code": "OPS", "color": "#F2A541", "emoji": "🛒"},
        {"name": "CRM / CS", "code": "CRM", "color": "#2E7D4F", "emoji": "💬"},
        {"name": "HR & GA", "code": "HRGA", "color": "#7A5AF8", "emoji": "🧑‍🤝‍🧑"},
        {"name": "Finance", "code": "FIN", "color": "#0E7490", "emoji": "💰"},
        {"name": "Purchasing", "code": "PUR", "color": "#B45309", "emoji": "📦"},
        {"name": "Expansion", "code": "EXP", "color": "#BE185D", "emoji": "🗺️"},
        {"name": "Produksi / Factory", "code": "PRD", "color": "#4D7C0F", "emoji": "🏭"},
        {"name": "Frozen / Online", "code": "FRZ", "color": "#1D4ED8", "emoji": "🧊"},
        {"name": "Direksi", "code": "DIR", "color": "#1F1A1A", "emoji": "⭐"},
        {"name": "Creative", "code": "CRV", "color": "#F5B800", "emoji": "🎨"},
        {"name": "Lainnya", "code": "LN", "color": "#8A8178", "emoji": "✨"},
    ],
    "sizePresets": [
        {"name": "IG Feed", "size": "1080×1350", "unit": "px", "w": 4, "h": 5},
        {"name": "IG Story", "size": "1080×1920", "unit": "px", "w": 9, "h": 16},
        {"name": "A5 Print", "size": "148×210", "unit": "mm", "w": 148, "h": 210},
        {"name": "A4 Print", "size": "210×297", "unit": "mm", "w": 210, "h": 297},
        {"name": "A3 Poster", "size": "297×420", "unit": "mm", "w": 297, "h": 420},
        {"name": "X-Banner", "size": "60×160", "unit": "cm", "w": 60, "h": 160},
        {"name": "Spanduk", "size": "3×1", "unit": "m", "w": 3, "h": 1},
    ],
    "brands": ["Cimol Bojot AA", "CRK Group", "Lainnya"],
    "workDays": [1, 2, 3, 4, 5],
    "workHours": {"start": "08:00", "end": "17:00", "breakStart": "12:00", "breakEnd": "13:00"},
    "holidays": [],
    "namingPattern": "DDMMYY_Dept_NamaProject_Final",
    "defaultCapacity": 5,
    "briefCheckItems": BRIEF_CHECK_ITEMS,
    "internalReviewItems": INTERNAL_REVIEW_ITEMS,
    "maxRevisions": MAX_REVISIONS,
}

DEFAULT_BRAND_KIT = [
    {"category": "Warna", "title": "Merah Brand", "meta": {"hex": "#D7191F"}, "description": "Warna utama: tombol, judul, angka penting."},
    {"category": "Warna", "title": "Merah Tua", "meta": {"hex": "#B32E26"}, "description": "Header tabel, aksen gelap."},
    {"category": "Warna", "title": "Kuning", "meta": {"hex": "#F5B800"}, "description": "Highlight dan tanda selesai."},
    {"category": "Warna", "title": "Oranye", "meta": {"hex": "#F2A541"}, "description": "Blok hero."},
    {"category": "Warna", "title": "Krem", "meta": {"hex": "#FFF4E0"}, "description": "Latar halaman."},
    {"category": "Warna", "title": "Charcoal", "meta": {"hex": "#1F1A1A"}, "description": "Teks dan judul tebal."},
    {"category": "Font", "title": "Headline", "meta": {"family": "Poppins", "weight": 900}, "description": "Judul dan headline promo."},
    {"category": "Font", "title": "Sub headline", "meta": {"family": "Poppins", "weight": 700}, "description": "Sub judul."},
    {"category": "Font", "title": "Body text", "meta": {"family": "Plus Jakarta Sans", "weight": 500}, "description": "Teks isi dan S&K."},
    {"category": "Brand Guideline", "title": "Brand Guideline", "description": "Tautan belum diisi. Creative Lead mengisi dari halaman ini.", "link": ""},
    {"category": "Logo", "title": "Folder Logo Resmi", "description": "Tautan belum diisi.", "link": ""},
    {"category": "Font", "title": "Folder Font untuk Semua Divisi", "description": "Install agar surat dan dokumen perusahaan satu gaya. Tautan belum diisi.", "link": ""},
    {"category": "Aset Eksternal (B2B)", "title": "Folder Aset untuk Kebutuhan Eksternal", "description": "Tautan belum diisi.", "link": ""},
    {"category": "Aturan", "title": "Aturan pakai logo", "description": "Beri ruang kosong di sekeliling logo, jangan diregangkan, jangan diganti warna, jangan ditumpuk di foto yang ramai."},
]


# ---------------------------------------------------------------- helpers
def err(status: int, msg: str, **extra):
    raise HTTPException(status_code=status, detail={"message": msg, **extra})


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def today_wib() -> date:
    return datetime.now(WIB).date()


def parse_date(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except Exception:
        err(400, "Format tanggal tidak valid (YYYY-MM-DD).")


def clean(doc: Optional[dict]) -> Optional[dict]:
    if doc:
        doc.pop("_id", None)
    return doc


def is_workday(d: date, st: dict) -> bool:
    return d.isoweekday() in st.get("workDays", [1, 2, 3, 4, 5]) and d.isoformat() not in st.get("holidays", [])


def _hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def work_segments(st: dict) -> List[tuple]:
    """Potongan jam kerja dalam menit sejak 00.00, mis. [(480, 720), (780, 1020)]."""
    wh = st.get("workHours") or DEFAULT_SETTINGS["workHours"]
    start, end = _hm(wh["start"]), _hm(wh["end"])
    bs, be = wh.get("breakStart"), wh.get("breakEnd")
    if bs and be and start < _hm(bs) < _hm(be) < end:
        return [(start, _hm(bs)), (_hm(be), end)]
    return [(start, end)]


def hours_per_day(st: dict) -> float:
    return sum(b - a for a, b in work_segments(st)) / 60


def work_minutes(a: datetime, b: datetime, st: dict) -> int:
    """Menit di dalam jam kerja antara dua waktu (WIB). Malam, akhir pekan, dan hari libur tidak dihitung."""
    a, b = a.astimezone(WIB), b.astimezone(WIB)
    if b <= a:
        return 0
    segs = work_segments(st)
    total, d = 0.0, a.date()
    while d <= b.date():
        if is_workday(d, st):
            lo = (a.hour * 60 + a.minute + a.second / 60) if d == a.date() else 0
            hi = (b.hour * 60 + b.minute + b.second / 60) if d == b.date() else 1440
            for s0, s1 in segs:
                total += max(0, min(hi, s1) - max(lo, s0))
        d += timedelta(days=1)
    return int(round(total))


def is_overtime(at: datetime, st: dict) -> bool:
    at = at.astimezone(WIB)
    if not is_workday(at.date(), st):
        return True
    m = at.hour * 60 + at.minute
    return not any(s0 <= m < s1 for s0, s1 in [(work_segments(st)[0][0], work_segments(st)[-1][1])])


def add_workdays(start: date, n: int, st: dict) -> date:
    d = start
    left = n
    while left > 0:
        d += timedelta(days=1)
        if is_workday(d, st):
            left -= 1
    while not is_workday(d, st):
        d += timedelta(days=1)
    return d


def workdays_between(a: date, b: date, st: dict) -> int:
    """Jumlah hari kerja di (a, b]. Negatif bila b < a."""
    if b < a:
        return -workdays_between(b, a, st)
    n, d = 0, a
    while d < b:
        d += timedelta(days=1)
        if is_workday(d, st):
            n += 1
    return n


def hash_pin(pin: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(8)
    h = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 100_000).hex()
    return f"{salt}${h}"


def verify_pin(pin: str, stored: str) -> bool:
    salt = stored.split("$")[0]
    return hmac.compare_digest(hash_pin(pin, salt), stored)


def make_token(uid: str) -> str:
    exp = int(time.time()) + SESSION_DAYS * 86400
    body = f"{uid}.{exp}"
    sig = hmac.new(SECRET_KEY.encode(), body.encode(), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def read_token(token: str) -> Optional[str]:
    try:
        uid, exp, sig = token.rsplit(".", 2)
        good = hmac.new(SECRET_KEY.encode(), f"{uid}.{exp}".encode(), hashlib.sha256).hexdigest()
        if hmac.compare_digest(sig, good) and int(exp) > time.time():
            return uid
    except Exception:
        pass
    return None


async def get_settings() -> dict:
    st = clean(await db.settings.find_one({"id": "main"}))
    return st or DEFAULT_SETTINGS


async def optional_user(authorization: Optional[str] = Header(None)) -> Optional[dict]:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    uid = read_token(authorization[7:])
    if not uid:
        return None
    u = clean(await db.users.find_one({"id": uid, "active": True}))
    if u and u.get("approved") is False:
        return None
    return u


async def current_user(u: Optional[dict] = Depends(optional_user)) -> dict:
    if not u:
        err(401, "Silakan masuk dulu.")
    return u


# ---------------------------------------------------------------- Log aktivitas standar CRK (15 Des 2026)
# Yang baru di app ini tetap memakai changelog sendiri (/api/changelog); modul standar dipakai untuk Log aktivitas.
from crk_activity import CRKActivity  # noqa: E402

crk = CRKActivity(
    app_name="Creative Request", db=lambda: db, user_dep=current_user, mode="log",
    ident=lambda u: (u.get("id"), u.get("name"), u.get("role")),
    is_admin=lambda u: u.get("role") == "Admin", can_view_log=lambda u: u.get("role") in LEAD_ROLES,
    roles={r: r for r in ROLES},
    page_labels={"/": "Beranda", "/masuk": "Masuk", "/dashboard": "Dashboard", "/brand-kit": "Brand Kit",
                 "/direksi": "Report Direksi", "/pengaturan": "Pengaturan", "/lainnya": "Lainnya", "/antrean": "Antrean",
                 "/request/:id": "Detail request", "/baru": "Request baru", "/ide": "Ruang ide"})
app.include_router(crk.router)


def require_roles(u: dict, roles: set, msg: str = "Anda tidak punya akses untuk tindakan ini."):
    if u["role"] not in roles:
        err(403, msg)


def public_user(u: dict) -> dict:
    out = {k: u.get(k) for k in ["id", "name", "division", "jobTitle", "role", "specialty", "capacity", "avatar", "active", "prefs", "email"]}
    out["approved"] = u.get("approved") is not False
    return out


def division_code(st: dict, name: str) -> str:
    for d in st["divisions"]:
        if d["name"] == name:
            return d["code"]
    return "LN"


def type_cfg(st: dict, name: str) -> Optional[dict]:
    for t in st["types"]:
        if t["name"] == name:
            return t
    return None


def earliest_safe_date(st: dict, type_name: str) -> Optional[date]:
    t = type_cfg(st, type_name)
    if not t or t.get("minLeadDays") is None:
        return None
    return add_workdays(today_wib(), int(t["minLeadDays"]), st)


URL_OK = re.compile(r"^(https?://\S+|/api/files/[a-f0-9]{32}\.(jpg|png|webp|gif))$")


def safe_url(v: Any, label: str = "Tautan") -> str:
    """Hanya http(s) atau berkas unggahan sendiri. Mencegah tautan javascript: dan sejenisnya."""
    v = (v or "").strip() if isinstance(v, str) else ""
    if v and not URL_OK.match(v):
        err(400, f"{label} harus diawali https:// (atau gambar yang diunggah di sini).")
    return v


def camel(title: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", title or "")
    return "".join(w[:1].upper() + w[1:] for w in words) or "Project"


def suggested_name(st: dict, r: dict, out: dict, idx: int, total: int) -> str:
    d = today_wib().strftime("%d%m%y")
    ext = (out.get("fileFormat") or "png").lower().strip(". ")
    suffix = f"_{camel(out.get('name', ''))}" if total > 1 else ""
    return f"{d}_{division_code(st, r.get('division', ''))}_{camel(r.get('title', ''))}{suffix}_Final.{ext}"


NAME_RE = re.compile(r"^\d{6}_[A-Z]{2,5}_[A-Za-z0-9]+(_[A-Za-z0-9]+)?_Final\.[A-Za-z0-9]+$")


def add_log(r: dict, u: dict, action: str, frm: Optional[str] = None, to: Optional[str] = None, note: str = ""):
    r.setdefault("log", []).append(
        {"at": now_iso(), "by": u["id"], "byName": u["name"], "action": action, "from": frm, "to": to, "note": note}
    )


def set_status(r: dict, u: dict, to: str, action: str, note: str = ""):
    frm = r.get("status")
    # catat waktu yang dihabiskan di sisi requester
    if frm in (S_INCOMPLETE, S_REVIEW) and r.get("statusSince"):
        try:
            since = datetime.fromisoformat(r["statusSince"])
            r["minutesWithRequester"] = int(r.get("minutesWithRequester", 0) + (datetime.now(timezone.utc) - since).total_seconds() / 60)
        except Exception:
            pass
    r["status"] = to
    r["statusSince"] = now_iso()
    r.setdefault("stamps", {})[to] = r["statusSince"]
    add_log(r, u, action, frm, to, note)


def flags(r: dict, st: dict) -> dict:
    overdue = at_risk = False
    days_left = None
    target = r.get("deadlineFinal") or r.get("neededDate")  # sebelum brief diterima: pakai tanggal dibutuhkan
    if target and r.get("status") not in CLOSED and r.get("status") != S_DRAFT:
        try:
            dl = date.fromisoformat(target)
        except ValueError:
            return {"overdue": False, "atRisk": False, "daysLeft": None}
        t = today_wib()
        days_left = workdays_between(t, dl, st)
        overdue = t > dl
        at_risk = (not overdue) and days_left <= 1 and r["status"] in (S_URGENT, S_SUBMITTED, S_INCOMPLETE, S_QUEUE, S_WORK, S_REVISION)
    return {"overdue": overdue, "atRisk": at_risk, "daysLeft": days_left}


def can_see_detail(u: Optional[dict], r: dict) -> bool:
    if not u:
        return False
    return u["role"] in CREATIVE_ROLES or u["division"] == r.get("division") or u["id"] == r.get("requesterId")


def is_owner_side(u: dict, r: dict) -> bool:
    """Pengaju, Manager divisi pengaju, atau Admin."""
    return (
        u["id"] == r.get("requesterId")
        or u["role"] == "Admin"
        or (u["role"] == "Manager Divisi" and u["division"] == r.get("division"))
    )


def summary(r: dict, st: dict) -> dict:
    keys = ["id", "code", "title", "division", "type", "media", "status", "isUrgent", "priority", "designerId",
            "designerName", "requesterId", "requesterName", "neededDate", "deadlineFinal", "deadlineDraft",
            "revisionRound", "createdAt", "updatedAt", "finishedAt", "thumbnailUrl"]
    out = {k: r.get(k) for k in keys}
    out.update(flags(r, st))
    out["outputsTotal"] = len(r.get("outputs") or [])
    return out


def full(r: dict, st: dict) -> dict:
    out = dict(r)
    out.update(flags(r, st))
    outs = out.get("outputs") or []
    out["suggestedNames"] = [suggested_name(st, r, o, i, len(outs)) for i, o in enumerate(outs)]
    return out


def validate_brief(r: dict, st: dict) -> List[str]:
    miss = []
    if not (r.get("title") or "").strip():
        miss.append("Judul")
    if not type_cfg(st, r.get("type") or ""):
        miss.append("Jenis request")
    if r.get("media") not in ("Digital", "Cetak"):
        miss.append("Media (Digital atau Cetak)")
    if not r.get("neededDate"):
        miss.append("Tanggal dibutuhkan")
    for key, label in [("purpose", "Tujuan"), ("objective", "Objektif"), ("audience", "Target audiens")]:
        if not (r.get(key) or "").strip():
            miss.append(label)
    if not [x for x in (r.get("references") or []) if (x or "").strip()]:
        miss.append("Referensi (minimal 1 tautan atau gambar)")
    copy = r.get("copy") or {}
    if not (copy.get("headline") or "").strip():
        miss.append("Headline (teks final)")
    if not r.get("copyFinal"):
        miss.append("Centang \"Copywriting sudah final dan disetujui\"")
    if not (r.get("copyApprovedBy") or "").strip():
        miss.append("Nama Manager yang menyetujui copywriting")
    if not (r.get("assetLink") or "").strip() and not r.get("useBrandAssets"):
        miss.append("Tautan aset resolusi tinggi (atau pilih gunakan aset brand)")
    outs = r.get("outputs") or []
    if not outs:
        miss.append("Ukuran & format (minimal 1 output)")
    for i, o in enumerate(outs):
        if not (o.get("name") or "").strip() or not (o.get("size") or "").strip() or not (o.get("fileFormat") or "").strip():
            miss.append(f"Output {i + 1}: nama, ukuran, dan format file")
    return miss


async def load_request(rid: str) -> dict:
    r = clean(await db.requests.find_one({"id": rid}))
    if not r:
        err(404, "Request tidak ditemukan.")
    return r


async def save_request(r: dict):
    r["updatedAt"] = now_iso()
    await db.requests.replace_one({"id": r["id"]}, r)


async def next_code() -> str:
    prefix = "CR-" + datetime.now(WIB).strftime("%y%m") + "-"
    mx = 0
    async for d in db.requests.find({"code": {"$regex": f"^{prefix}"}}, {"code": 1}):
        try:
            mx = max(mx, int(d["code"].split("-")[-1]))
        except Exception:
            pass
    return f"{prefix}{mx + 1:03d}"


async def designer_load(uid: str) -> int:
    return await db.requests.count_documents({"designerId": uid, "status": {"$in": list(ACTIVE_FOR_DESIGNER)}})


# ---------------------------------------------------------------- notifikasi & info pembaruan
# Email lewat akun Google Workspace (SMTP Gmail). Diisi di Railway:
#   SMTP_USER=creative@citarasakuliner.com, SMTP_PASS=<App Password 16 huruf>
# Opsional: SMTP_HOST (bawaan smtp.gmail.com), SMTP_PORT (587), EMAIL_FROM, EMAIL_REPLY_TO.
SMTP_USER = os.environ.get("SMTP_USER", "").strip()
SMTP_PASS = os.environ.get("SMTP_PASS", "").replace(" ", "")
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com" if SMTP_USER else "").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587") or 587)
EMAIL_REPLY_TO = os.environ.get("EMAIL_REPLY_TO", "").strip()
if SMTP_USER and not os.environ.get("EMAIL_FROM"):
    EMAIL_FROM = f"Creative Request <{SMTP_USER}>"


def email_mode() -> str:
    if SMTP_HOST and SMTP_USER and SMTP_PASS:
        return "smtp"
    if RESEND_API_KEY:
        return "resend"
    return "off"


# Kabar yang dikirim juga lewat email: progres request untuk pengaju.
EMAIL_KINDS = {"brief-diterima", "brief-dikembalikan", "ditolak", "hasil-siap", "revisi-selesai", "selesai", "pengingat", "dibatalkan"}
KIND_LABEL = {
    "brief-diterima": "Brief diterima", "brief-dikembalikan": "Perlu dilengkapi", "ditolak": "Ditolak",
    "hasil-siap": "Siap direview", "revisi-selesai": "Revisi selesai", "selesai": "Selesai", "pengingat": "Pengingat",
    "dibatalkan": "Dibatalkan",
}


def _esc(v: Any) -> str:
    return (str(v or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;"))


BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September", "Oktober", "November", "Desember"]


def _tgl(v: Optional[str]) -> str:
    try:
        d = date.fromisoformat(v)
        return f"{d.day} {BULAN[d.month - 1]} {d.year}"
    except Exception:
        return v or ""


def build_email(title: str, body: str, r: dict, kind: str, name: str) -> tuple:
    link = f"{PUBLIC_BASE_URL.rstrip('/')}/r/{r.get('id')}" if PUBLIC_BASE_URL else ""
    steps = ["Diajukan", "Antre", "Dikerjakan", "Review", "Selesai"]
    at = {"brief-diterima": 1, "brief-dikembalikan": 0, "ditolak": 0, "hasil-siap": 3, "revisi-selesai": 3, "selesai": 4, "pengingat": None, "dibatalkan": 0}.get(kind)
    if at is None:
        at = {S_SUBMITTED: 0, S_INCOMPLETE: 0, S_QUEUE: 1, S_WORK: 2, S_REVISION: 2, S_INTERNAL: 2, S_REVIEW: 3, S_APPROVED: 3, S_DONE: 4}.get(r.get("status"), 0)
    track = "".join(
        f'<td style="padding:0 2px;text-align:center;font:700 11px Arial,sans-serif;color:{"#1F1A1A" if i <= at else "#a89a90"}">'
        f'<div style="height:8px;border-radius:4px;background:{"#D7191F" if i <= at else "#EBD9DA"};margin-bottom:4px"></div>{s}</td>'
        for i, s in enumerate(steps))
    btn = (f'<a href="{_esc(link)}" style="display:inline-block;background:#D7191F;color:#fff;padding:12px 20px;border-radius:10px;'
           f'text-decoration:none;font:700 15px Arial,sans-serif;border:2px solid #1F1A1A">Buka request</a>') if link else ""
    rows = "".join(f'<tr><td style="padding:3px 12px 3px 0;color:#70625a">{k}</td><td style="padding:3px 0;color:#1F1A1A;font-weight:700">{_esc(v)}</td></tr>'
                   for k, v in [("Kode", r.get("code")), ("Judul", r.get("title")), ("Jenis", r.get("type")),
                                ("Dibutuhkan", _tgl(r.get("neededDate"))), ("Desainer", r.get("designerName") or "-")] if v)
    html = f"""<!doctype html><html><body style="margin:0;background:#FFF4E0;padding:20px 12px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:560px;margin:0 auto;background:#fff;border:2px solid #1F1A1A;border-radius:16px;overflow:hidden">
<tr><td style="background:#D7191F;padding:16px 20px;color:#fff;font:900 20px Arial,sans-serif;letter-spacing:.5px">CREATIVE REQUEST
<span style="float:right;background:#F5B800;color:#1F1A1A;border:2px solid #1F1A1A;border-radius:8px;padding:2px 8px;font:800 11px Arial,sans-serif;text-transform:uppercase">{_esc(KIND_LABEL.get(kind, "Kabar"))}</span></td></tr>
<tr><td style="padding:20px;font:15px/1.5 Arial,sans-serif;color:#1F1A1A">
<p style="margin:0 0 6px">Halo {_esc(name)},</p>
<h1 style="margin:0 0 8px;font:800 22px/1.25 Arial,sans-serif">{_esc(title)}</h1>
<p style="margin:0 0 16px">{_esc(body)}</p>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="margin:0 0 16px"><tr>{track}</tr></table>
<table role="presentation" cellspacing="0" cellpadding="0" style="font:14px Arial,sans-serif;margin:0 0 18px">{rows}</table>
{btn}
</td></tr>
<tr><td style="padding:12px 20px;border-top:1px solid #EBD9DA;font:12px Arial,sans-serif;color:#70625a">
Email otomatis dari CRK Creative Request karena kamu mengajukan request ini. Matikan email di Profil &rarr; Email progres request.</td></tr>
</table></body></html>"""
    text = f"Halo {name},\n\n{title}\n{body}\n\nKode: {r.get('code')}\nJudul: {r.get('title')}\n" + (f"\nBuka request: {link}\n" if link else "") + \
           "\n-- CRK Creative Request. Matikan email di Profil > Email progres request."
    return html, text


def _send_smtp(to: str, subject: str, html: str, text: str):
    import smtplib
    import ssl
    from email.message import EmailMessage
    from email.utils import formataddr, make_msgid, parseaddr

    msg = EmailMessage()
    nm, addr = parseaddr(EMAIL_FROM)
    msg["From"] = formataddr((nm or "Creative Request", addr or SMTP_USER))
    msg["To"] = to
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=(SMTP_USER.split("@")[-1] or "localhost"))
    if EMAIL_REPLY_TO:
        msg["Reply-To"] = EMAIL_REPLY_TO
    msg.set_content(text)
    msg.add_alternative(html, subtype="html")
    ctx = ssl.create_default_context()
    if SMTP_PORT == 465:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=20, context=ctx) as s:
            s.login(SMTP_USER, SMTP_PASS)
            s.send_message(msg)
    else:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as s:
            s.ehlo()
            if s.has_extn("starttls"):
                s.starttls(context=ctx)
                s.ehlo()
            if SMTP_PASS and s.has_extn("auth"):
                s.login(SMTP_USER, SMTP_PASS)
            s.send_message(msg)


def _send_resend(to: str, subject: str, html: str, text: str):
    req = urllib.request.Request(
        "https://api.resend.com/emails", method="POST",
        data=json.dumps({"from": EMAIL_FROM, "to": [to], "subject": subject, "html": html, "text": text}).encode(),
        headers={"Authorization": f"Bearer {RESEND_API_KEY}", "Content-Type": "application/json"},
    )
    urllib.request.urlopen(req, timeout=15).read()


async def send_email(to: str, subject: str, html: str, text: str, meta: dict) -> dict:
    """Kirim email di thread terpisah; hasilnya dicatat di email_log. Email gagal tidak menggagalkan alur kerja."""
    mode = email_mode()
    entry = {"id": str(uuid.uuid4()), "at": now_iso(), "to": to, "subject": subject, "mode": mode, **meta}
    if mode == "off":
        entry.update({"status": "off", "error": "Email belum diatur."})
    else:
        fn = _send_smtp if mode == "smtp" else _send_resend
        try:
            await asyncio.get_running_loop().run_in_executor(None, fn, to, subject, html, text)
            entry["status"] = "terkirim"
        except Exception as e:
            entry.update({"status": "gagal", "error": f"{type(e).__name__}: {str(e)[:200]}"})
            log.warning("Email ke %s gagal: %s", to, e)
    await db.email_log.insert_one(dict(entry))
    return entry


async def notify(user_id: Optional[str], kind: str, title: str, body: str, r: dict, actor: dict):
    """Kabar untuk satu pengguna: selalu di lonceng aplikasi. Progres request untuk pengaju juga dikirim
    ke email kantornya bila email sudah diatur dan pengaju tidak mematikannya."""
    if not user_id or user_id == actor.get("id"):
        return
    await db.notifications.insert_one({
        "id": str(uuid.uuid4()), "userId": user_id, "kind": kind, "title": title, "body": body,
        "requestId": r.get("id"), "code": r.get("code"), "byName": actor.get("name"), "at": now_iso(), "read": False,
    })
    if email_mode() == "off" or kind not in EMAIL_KINDS or user_id != r.get("requesterId"):
        return
    target = await db.users.find_one({"id": user_id, "active": True})
    if not target or not target.get("email") or (target.get("prefs") or {}).get("emailNotify") is False:
        return
    html, text = build_email(title, body, r, kind, target["name"])
    asyncio.get_running_loop().create_task(send_email(
        target["email"], f"[{r.get('code')}] {title}", html, text,
        {"kind": kind, "userId": user_id, "requestId": r.get("id"), "code": r.get("code")}))


async def lead_ids() -> List[str]:
    ids = [x["id"] async for x in db.users.find({"role": "Creative Lead", "active": True}) if x.get("approved") is not False]
    if not ids:  # belum ada Creative Lead: kabari Admin
        ids = [x["id"] async for x in db.users.find({"role": "Admin", "active": True})]
    return ids


async def manager_ids(division: str) -> List[str]:
    """Penyetuju sisi Manager: Manager divisi itu, plus Admin (Admin berfungsi sebagai Manager untuk semua divisi)."""
    return [x["id"] async for x in db.users.find({"$or": [{"role": "Manager Divisi", "division": division}, {"role": "Admin"}], "active": True})
            if x.get("approved") is not False]


def can_approve_urgent(u: dict, r: dict) -> List[str]:
    """Sisi persetujuan urgent yang masih bisa diberikan pengguna ini: 'manager' dan/atau 'lead'."""
    ap = r.get("urgentApproval") or {}
    sides = []
    if not ap.get("managerAt") and (u["role"] == "Admin" or (u["role"] == "Manager Divisi" and u["division"] == r.get("division"))):
        sides.append("manager")
    if not ap.get("leadAt") and u["role"] in LEAD_ROLES:
        sides.append("lead")
    return sides


async def notify_many(user_ids: List[str], kind: str, title: str, body: str, r: dict, actor: dict):
    for uid in dict.fromkeys(user_ids):
        await notify(uid, kind, title, body, r, actor)


SYSTEM = {"id": "system", "name": "Pengingat otomatis"}
REMIND_REVIEW_DAYS = 2      # hasil menunggu review pengaju
REMIND_INCOMPLETE_DAYS = 1  # brief dikembalikan belum dilengkapi
REMIND_CHECK_DAYS = 1       # brief menunggu dicek Creative Lead
REMIND_HANDOVER_DAYS = 1    # hasil disetujui, file final belum diserahkan desainer
REMIND_URGENT_DAYS = 1      # request urgent menunggu persetujuan Manager / Creative Lead


async def run_reminders(as_of: Optional[date] = None) -> dict:
    """Pengingat untuk request yang menunggu seseorang. Paling banyak satu kali per hari kerja per request."""
    st = await get_settings()
    today = as_of or today_wib()
    sent = {"review": 0, "lengkapi": 0, "cek-brief": 0, "serah-terima": 0, "urgent": 0, "deadline": 0}
    if not is_workday(today, st):
        return {"sent": sent, "note": "Bukan hari kerja."}
    leads = None
    handover: Dict[str, List[tuple]] = {}  # per desainer, supaya satu orang dapat satu kabar walau request-nya banyak
    async for r in db.requests.find({"status": {"$in": [S_REVIEW, S_INCOMPLETE, S_SUBMITTED, S_APPROVED, S_URGENT]}}):
        clean(r)
        try:
            since = datetime.fromisoformat(r.get("statusSince") or r["updatedAt"]).astimezone(WIB).date()
        except Exception:
            continue
        waited = workdays_between(since, today, st)
        last = (r.get("remind") or {}).get(r["status"])
        if last == today.isoformat():
            continue
        title = f'"{r.get("title")}"'
        if r["status"] == S_REVIEW and waited >= REMIND_REVIEW_DAYS:
            await notify(r.get("requesterId"), "pengingat", "Hasil masih menunggu review kamu",
                         f"{title} sudah {waited} hari kerja menunggu. Setujui atau minta revisi supaya tidak tertahan.", r, SYSTEM)
            sent["review"] += 1
        elif r["status"] == S_INCOMPLETE and waited >= REMIND_INCOMPLETE_DAYS:
            await notify(r.get("requesterId"), "pengingat", "Brief belum dilengkapi",
                         f"{title} dikembalikan {waited} hari kerja lalu dan belum masuk antrean. Lengkapi supaya bisa dikerjakan.", r, SYSTEM)
            sent["lengkapi"] += 1
        elif r["status"] == S_SUBMITTED and waited >= REMIND_CHECK_DAYS:
            if leads is None:
                leads = await lead_ids()
            await notify_many(leads, "pengingat", "Brief menunggu dicek",
                              f"{title} dari {r.get('division')} sudah {waited} hari kerja menunggu cek brief.", r, SYSTEM)
            sent["cek-brief"] += 1
        elif r["status"] == S_URGENT and waited >= REMIND_URGENT_DAYS:
            ap = r.get("urgentApproval") or {}
            ids = ([] if ap.get("managerAt") else await manager_ids(r.get("division"))) + ([] if ap.get("leadAt") else await lead_ids())
            late = " Tanggal dibutuhkan sudah lewat." if (r.get("neededDate") or "9999") < today.isoformat() else ""
            await notify_many(ids, "pengingat", "Request urgent masih menunggu persetujuan kamu",
                              f"{title} dari {r.get('division')}, butuh {_tgl(r.get('neededDate'))}, sudah {waited} hari kerja menunggu.{late} Setujui atau tolak.", r, SYSTEM)
            sent["urgent"] += 1
        elif r["status"] == S_APPROVED and waited >= REMIND_HANDOVER_DAYS:
            handover.setdefault(r.get("designerId") or "", []).append((waited, r))
            continue  # dikirim dan ditandai di bawah
        else:
            continue
        await db.requests.update_one({"id": r["id"]}, {"$set": {f"remind.{r['status']}": today.isoformat()}})
    for did, rows in handover.items():
        rows.sort(key=lambda x: -x[0])
        waited, r = rows[0]  # yang paling lama menunggu; kabar membuka request ini
        if len(rows) == 1:
            title = "File final belum diserahkan"
            body = f'"{r.get("title")}" sudah disetujui {waited} hari kerja lalu. Serahkan file final supaya pengaju bisa memakainya.'
        else:
            title = f"{len(rows)} file final belum diserahkan"
            names = ", ".join(f'"{x.get("title")}"' for _, x in rows[:3]) + (f", dan {len(rows) - 3} lainnya" if len(rows) > 3 else "")
            body = f"Sudah disetujui pengaju: {names}. Paling lama menunggu {waited} hari kerja."
        active = did and await db.users.find_one({"id": did, "active": True})
        await notify_many([did] if active else await lead_ids(), "pengingat", title, body, r, SYSTEM)
        sent["serah-terima"] += len(rows)
        await db.requests.update_many({"id": {"$in": [x["id"] for _, x in rows]}}, {"$set": {f"remind.{S_APPROVED}": today.isoformat()}})
    # Deadline di tangan desainer: lewat deadline, deadline hari ini/hari kerja berikutnya, atau draft pertama terlambat.
    LABEL = {0: "lewat deadline", 1: "deadline hari ini", 2: "deadline hari kerja berikutnya", 3: "draft pertama terlambat"}
    due: Dict[str, List[tuple]] = {}
    async for r in db.requests.find({"status": {"$in": [S_QUEUE, S_WORK, S_REVISION]}}):
        clean(r)
        if (r.get("remind") or {}).get("deadline") == today.isoformat() or not r.get("deadlineFinal"):
            continue
        try:
            dl = date.fromisoformat(r["deadlineFinal"])
            draft = date.fromisoformat(r["deadlineDraft"]) if r.get("deadlineDraft") else None
        except ValueError:
            continue
        if today > dl:
            rank = 0
        elif dl == today:
            rank = 1
        elif workdays_between(today, dl, st) <= 1:
            rank = 2
        elif draft and today > draft and r["status"] in (S_QUEUE, S_WORK) and not r.get("previewUrls"):
            rank = 3
        else:
            continue
        due.setdefault(r.get("designerId") or "", []).append((rank, r["deadlineFinal"], r))
    for did, rows in due.items():
        rows.sort(key=lambda x: (x[0], x[1]))
        rank, _, r = rows[0]
        if len(rows) == 1:
            title = LABEL[rank][0].upper() + LABEL[rank][1:]
            body = f'"{r.get("title")}" masih berstatus {r["status"]}. Deadline final {_tgl(r["deadlineFinal"])}.' + \
                   (" Kabari pengaju dan Creative Lead bila perlu tambahan waktu." if rank == 0 else "")
        else:
            counts = ", ".join(f"{n} {LABEL[k]}" for k in sorted(LABEL) if (n := sum(1 for x in rows if x[0] == k)))
            title = f"{len(rows)} request perlu perhatian"
            names = ", ".join(f'"{x[2].get("title")}"' for x in rows[:3]) + (f", dan {len(rows) - 3} lainnya" if len(rows) > 3 else "")
            body = f"{counts}: {names}."
        active = did and await db.users.find_one({"id": did, "active": True})
        await notify_many([did] if active else await lead_ids(), "pengingat", title, body, r, SYSTEM)
        sent["deadline"] += len(rows)
        await db.requests.update_many({"id": {"$in": [x[2]["id"] for x in rows]}}, {"$set": {"remind.deadline": today.isoformat()}})
    return {"sent": sent, "asOf": today.isoformat()}


async def reminder_loop():
    """Jalan tiap 30 menit; mengirim pengingat sekali sehari mulai pukul 09.00 WIB."""
    while True:
        try:
            if datetime.now(WIB).hour >= 9:
                await run_reminders()
        except Exception as e:  # jangan sampai loop berhenti
            log.warning("Pengingat gagal: %s", e)
        await asyncio.sleep(1800)


CHANGELOG_SEED = [
    {"id": "2026-11-12-audit", "date": "2026-11-12", "title": "Cek brief lebih ketat, deadline lebih terlihat",
     "items": ["Brief hanya bisa diterima setelah 6 poin cek brief lengkap.",
               "Brief yang belum diterima ikut ditandai bila mendekati atau lewat deadline.",
               "Draft bisa dihapus dari Request Saya."]},
    {"id": "2026-11-20-daftar", "date": "2026-11-20", "title": "Daftar dengan email kantor",
     "items": ["Daftar mandiri memakai email kantor.", "Akun baru aktif setelah disetujui Admin."]},
    {"id": "2026-12-09-notifikasi", "date": "2026-12-09", "title": "Notifikasi untuk pengaju",
     "items": ["Ikon lonceng memberi kabar saat hasil desain siap direview.",
               "Kabar juga muncul saat revisi selesai dikerjakan dan saat file final diserahkan.",
               "Info pembaruan fitur seperti ini tampil setiap ada yang baru."]},
    {"id": "2026-12-09-pengingat", "date": "2026-12-09", "title": "Kabar untuk tim Creative dan pengingat otomatis",
     "items": ["Creative Lead dapat kabar saat ada brief baru dan saat hasil menunggu review internal.",
               "Desainer dapat kabar saat ditugaskan, saat pengaju minta revisi, dan saat hasil disetujui.",
               "Pengaju dapat kabar saat brief diterima atau dikembalikan.",
               "Pengingat otomatis untuk hasil yang belum direview 2 hari kerja dan brief yang belum dilengkapi."]},    {"id": "2026-12-09-zjamkerja", "date": "2026-12-09", "title": "Jam kerja tim Creative: Senin–Jumat 08.00–17.00",
     "items": ["Batas minimal pengajuan sekarang dihitung Senin–Jumat. Sabtu tidak lagi dihitung hari kerja.",
               "Lama pengerjaan di Dashboard dihitung dalam jam kerja.",
               "Pekerjaan yang dikirim di luar jam kerja dicatat sebagai lembur."]},
    {"id": "2026-12-23-zzzonline", "date": "2026-12-23", "title": "Kabar saat masuk, menu Update terbaru, dan siapa yang online",
     "items": ["Setiap masuk, kabar yang belum dibaca tampil di layar dan perlu dikonfirmasi.",
               "Menu baru \"Update terbaru\" memuat semua info pembaruan.",
               "Creative Lead dan Admin melihat siapa yang sedang online dan halaman yang sedang dibuka."]},
    {"id": "2026-12-23-zzwajib-login", "date": "2026-12-23", "title": "Wajib masuk untuk melihat aplikasi",
     "items": ["Mode \"Lihat saja\" dihapus. Antrean, Galeri, dan Brand Kit hanya untuk pengguna yang sudah masuk.",
               "Masuk sekarang dengan mengetik email kantor atau nama, lalu PIN. Daftar nama tidak lagi ditampilkan."]},
    {"id": "2026-12-23-zkabar-lengkap", "date": "2026-12-23", "title": "Ganti desainer, kabar pembatalan, dan pengingat deadline",
     "items": ["Creative Lead bisa mengganti desainer pada request yang sedang berjalan.",
               "Pengaju dan desainer dikabari bila request dibatalkan.",
               "Desainer diingatkan saat deadline sudah dekat, lewat, atau draft pertama terlambat.",
               "Request urgent yang belum disetujui diingatkan tiap hari kerja."]},
    {"id": "2026-12-23-serah-terima", "date": "2026-12-23", "title": "Pengingat serah terima file",
     "items": ["Desainer diingatkan lewat lonceng bila hasil sudah disetujui tetapi file final belum diserahkan setelah 1 hari kerja.",
               "Bila ada beberapa request, kabarnya digabung jadi satu."]},
    {"id": "2026-12-23-papan-ringkas", "date": "2026-12-23", "title": "Papan Antrean tidak lagi memanjang",
     "items": ["Kolom Disetujui dan Selesai menampilkan 5 kartu dulu. Ketuk \"Lihat semua\" untuk membuka sisanya.",
               "Di komputer, tiap kolom digulir sendiri sehingga nama status tetap terlihat.",
               "Di HP, tiap status menampilkan 5 kartu dulu, lalu \"Tampilkan lagi\"."]},
    {"id": "2026-12-14-email", "date": "2026-12-14", "title": "Kabar progres request lewat email kantor",
     "items": ["Pengaju mendapat email saat brief diterima, perlu dilengkapi, hasil siap direview, revisi selesai, dan file final diserahkan.",
               "Email dikirim ke alamat @citarasakuliner.com yang dipakai saat daftar.",
               "Bisa dimatikan di Profil → Email progres request."]},
    {"id": "2026-12-14-admin-manager", "date": "2026-12-14", "title": "Admin bisa menyetujui sebagai Manager",
     "items": ["Admin menyetujui sisi Manager untuk request urgent dari semua divisi, termasuk divisi yang belum punya Manager.",
               "Admin ikut mendapat kabar setiap ada request urgent.",
               "Request Saya menampilkan daftar \"Menunggu persetujuan kamu\" untuk Manager, Creative Lead, dan Admin."]},
    {"id": "2026-12-09-performa", "date": "2026-12-09", "title": "Performa tim Creative di Dashboard",
     "items": ["Rata-rata lama pengerjaan per jenis request, dibandingkan dengan batas minimal pengajuan.",
               "Creative Lead melihat performa tiap desainer; desainer melihat performanya sendiri."]},
]


# ---------------------------------------------------------------- startup
@app.on_event("startup")
async def startup():
    if not await db.settings.find_one({"id": "main"}):
        await db.settings.insert_one(dict(DEFAULT_SETTINGS))
    if not await db.users.find_one({"role": "Admin"}):
        await db.users.insert_one({
            "id": str(uuid.uuid4()), "name": "Admin", "division": "Creative", "jobTitle": "Administrator",
            "role": "Admin", "specialty": "Semua", "capacity": 5, "email": "", "pinHash": hash_pin(DEFAULT_ADMIN_PIN),
            "avatar": {"color": "#1F1A1A", "emoji": "🛠️"}, "prefs": {}, "active": True, "approved": True, "createdAt": now_iso(),
            "failed": 0, "lockedUntil": 0,
        })
    try:  # kode request unik (draft belum punya kode)
        await db.requests.create_index("code", unique=True, partialFilterExpression={"code": {"$type": "string"}})
    except Exception as e:  # pragma: no cover
        log.warning("Indeks unik kode tidak dibuat: %s", e)
    cur = await db.settings.find_one({"id": "main"})
    if cur and "workHours" not in cur:  # jam kerja tim Creative: Senin-Jumat 08.00-17.00
        await db.settings.update_one({"id": "main"}, {"$set": {"workHours": DEFAULT_SETTINGS["workHours"], "workDays": [1, 2, 3, 4, 5]}})
    for e in CHANGELOG_SEED:
        if e["id"] == "2026-12-14-email" and email_mode() == "off":
            continue  # info email baru tampil setelah email benar-benar diatur
        # upsert: teks info bawaan ikut diperbarui bila berubah di kode
        await db.changelog.update_one({"id": e["id"]}, {"$set": {"date": e["date"], "title": e["title"], "items": e["items"]},
                                                        "$setOnInsert": {"createdAt": e["date"] + "T00:00:00+00:00", "seed": True}}, upsert=True)
    if os.environ.get("DISABLE_REMINDERS", "").lower() != "true":
        asyncio.get_running_loop().create_task(reminder_loop())
    if await db.brandkit.count_documents({}) == 0:
        for i, it in enumerate(DEFAULT_BRAND_KIT):
            await db.brandkit.insert_one({"id": str(uuid.uuid4()), "order": i, "link": "", "meta": {}, **it})


@app.get("/api/health")
async def health():
    return {"ok": True, "mockDb": USE_MOCK_DB or not MONGO_URL}


# ---------------------------------------------------------------- auth
@app.get("/api/auth/names")
async def names(u: dict = Depends(current_user)):
    out = []
    async for u in db.users.find({"active": True}):
        if u.get("approved") is False:
            continue
        out.append({"id": u["id"], "name": u["name"], "division": u["division"], "avatar": u.get("avatar")})
    return sorted(out, key=lambda x: x["name"].lower())


@app.post("/api/auth/register")
async def register(body: Dict[str, Any] = Body(...)):
    st = await get_settings()
    name = (body.get("name") or "").strip()
    pin = str(body.get("pin") or "")
    division = body.get("division")
    if len(name) < 2:
        err(400, "Nama minimal 2 huruf.")
    if not re.fullmatch(r"\d{6}", pin):
        err(400, "PIN harus 6 angka.")
    if division not in [d["name"] for d in st["divisions"]]:
        err(400, "Pilih divisi dari daftar.")
    email = (body.get("email") or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", email):
        err(400, "Isi email kantor yang valid.")
    if ALLOWED_EMAIL_DOMAINS and email.rsplit("@", 1)[1] not in ALLOWED_EMAIL_DOMAINS:
        err(400, "Pendaftaran hanya untuk email @" + " atau @".join(ALLOWED_EMAIL_DOMAINS) + ".")
    async for u in db.users.find({}):
        if u["name"].lower() == name.lower():
            err(400, "Nama ini sudah terdaftar. Masuk dengan PIN, atau pakai nama lain.")
        if (u.get("email") or "").lower() == email:
            err(400, "Email ini sudah terdaftar. Bila akun belum aktif, tunggu persetujuan Admin.")
    u = {
        "id": str(uuid.uuid4()), "name": name, "division": division, "jobTitle": (body.get("jobTitle") or "").strip(),
        "role": "Requester", "specialty": "Semua", "capacity": st.get("defaultCapacity", 5),
        "email": email, "pinHash": hash_pin(pin),
        "avatar": body.get("avatar") or {"color": "#D7191F", "emoji": "🙂"},
        "prefs": {"reduceMotion": False, "sound": False, "darkMode": False},
        "active": True, "approved": False, "createdAt": now_iso(), "failed": 0, "lockedUntil": 0,
    }
    await db.users.insert_one(dict(u))
    return {"pending": True, "message": "Pendaftaran terkirim. Akun aktif setelah disetujui Admin."}


@app.post("/api/auth/login")
async def login(request: Request, body: Dict[str, Any] = Body(...)):
    u = None
    who = re.sub(r"\s+", " ", str(body.get("login") or "")).strip().lower()
    if body.get("userId"):
        u = clean(await db.users.find_one({"id": body.get("userId"), "active": True}))
    elif who:  # masuk dengan email kantor atau nama (daftar nama tidak lagi terbuka tanpa login)
        async for x in db.users.find({"active": True}):
            if x["name"].lower() == who or (x.get("email") or "").lower() == who:
                u = clean(x)
                break
    if not u:
        await crk.record("gagal masuk", None, request, name=str(body.get("login") or body.get("userId") or "")[:60], detail="Nama tidak dikenal")
        err(400, "Email/nama atau PIN salah.")
    if u.get("approved") is False:
        err(403, "Akun menunggu persetujuan Admin.")
    if u.get("lockedUntil", 0) > time.time():
        mins = int((u["lockedUntil"] - time.time()) / 60) + 1
        await crk.record("gagal masuk", u, request, detail="Akun terkunci")
        err(423, f"Terlalu banyak PIN salah. Coba lagi dalam {mins} menit.")
    if not verify_pin(str(body.get("pin") or ""), u["pinHash"]):
        failed = u.get("failed", 0) + 1
        upd = {"failed": failed}
        if failed >= 5:
            upd = {"failed": 0, "lockedUntil": time.time() + 15 * 60}
        await db.users.update_one({"id": u["id"]}, {"$set": upd})
        await crk.record("gagal masuk", u, request, detail="PIN salah")
        if failed >= 5:
            err(423, "PIN salah 5 kali. Akun dikunci 15 menit.")
        err(400, f"PIN salah. Sisa percobaan: {5 - failed}.")
    await db.users.update_one({"id": u["id"]}, {"$set": {"failed": 0, "lockedUntil": 0}})
    await crk.record("masuk", u, request)
    return {"token": make_token(u["id"]), "user": public_user(u)}


@app.get("/api/auth/me")
async def me(u: dict = Depends(current_user)):
    return public_user(u)


@app.put("/api/me/prefs")
async def set_prefs(body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    prefs = {**(u.get("prefs") or {}), **{k: bool(v) for k, v in body.items() if k in ("reduceMotion", "sound", "darkMode", "emailNotify")}}
    upd: Dict[str, Any] = {"prefs": prefs}
    if isinstance(body.get("avatar"), dict):
        upd["avatar"] = body["avatar"]
    await db.users.update_one({"id": u["id"]}, {"$set": upd})
    return public_user({**u, **upd})


# ---------------------------------------------------------------- users & settings
@app.get("/api/users")
async def list_users(u: dict = Depends(current_user)):
    out = []
    async for x in db.users.find({}):
        if x.get("approved") is False and u["role"] != "Admin":
            continue
        p = public_user(x)
        p["createdAt"] = x.get("createdAt")
        if u["role"] not in LEAD_ROLES:
            p.pop("email", None)
        if x["role"] in ("Designer", "Creative Lead"):
            p["activeCount"] = await designer_load(x["id"])
        out.append(p)
    return sorted(out, key=lambda x: x["name"].lower())


@app.put("/api/users/{uid}")
async def update_user(uid: str, body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    require_roles(u, LEAD_ROLES)
    st = await get_settings()
    target = clean(await db.users.find_one({"id": uid}))
    if not target:
        err(404, "Pengguna tidak ditemukan.")
    if target["role"] == "Admin" and u["role"] != "Admin":
        err(403, "Akun Admin hanya dapat diubah oleh Admin.")
    if target["role"] == "Admin" and (body.get("active") is False or body.get("role", "Admin") != "Admin"):
        others = await db.users.count_documents({"role": "Admin", "active": True, "id": {"$ne": uid}})
        if others == 0:
            err(400, "Ini Admin terakhir. Jadikan orang lain Admin dulu.")
    upd: Dict[str, Any] = {}
    if "approved" in body:
        if u["role"] != "Admin":
            err(403, "Pendaftaran disetujui oleh Admin.")
        upd["approved"] = bool(body["approved"])
    if "role" in body:
        if body["role"] not in ROLES:
            err(400, "Role tidak dikenal.")
        if body["role"] == "Admin" and u["role"] != "Admin":
            err(403, "Hanya Admin yang dapat menjadikan Admin.")
        upd["role"] = body["role"]
    if "specialty" in body:
        if body["specialty"] not in ("Digital", "Cetak", "Video", "Semua"):
            err(400, "Spesialis tidak dikenal.")
        upd["specialty"] = body["specialty"]
    if "capacity" in body:
        upd["capacity"] = max(1, int(body["capacity"]))
    if "division" in body:
        if body["division"] not in [d["name"] for d in st["divisions"]]:
            err(400, "Divisi tidak dikenal.")
        upd["division"] = body["division"]
    leaving = ("active" in body and not body["active"] and target.get("active")) or \
              ("role" in body and body["role"] not in ("Designer", "Creative Lead") and target["role"] in ("Designer", "Creative Lead"))
    if leaving:
        held = await db.requests.count_documents({"designerId": uid, "status": {"$in": list(ACTIVE_FOR_DESIGNER | {S_APPROVED})}})
        if held:
            err(400, f"{target['name']} masih memegang {held} request berjalan. Ganti desainernya dulu dari halaman tiap request.")
    if "active" in body:
        upd["active"] = bool(body["active"])
    new_name = None
    if "name" in body:
        if u["role"] != "Admin":
            err(403, "Nama pengguna hanya bisa diubah oleh Admin.")
        new_name = re.sub(r"\s+", " ", str(body["name"] or "")).strip()
        if len(new_name) < 2 or len(new_name) > 60:
            err(400, "Nama 2–60 huruf.")
        async for x in db.users.find({}):
            if x["id"] != uid and x["name"].lower() == new_name.lower():
                err(400, f"Nama \"{new_name}\" sudah dipakai pengguna lain.")
        if new_name != target["name"]:
            upd["name"] = new_name
        elif len(body) == 1:
            err(400, "Nama tidak berubah.")
    if body.get("newPin"):
        if not re.fullmatch(r"\d{6}", str(body["newPin"])):
            err(400, "PIN harus 6 angka.")
        upd.update({"pinHash": hash_pin(str(body["newPin"])), "failed": 0, "lockedUntil": 0})
    if not upd:
        err(400, "Tidak ada perubahan.")
    res = await db.users.update_one({"id": uid}, {"$set": upd})
    if not res.matched_count:
        err(404, "Pengguna tidak ditemukan.")
    if "name" in upd:
        # Nama yang tampil di kartu ikut berganti; riwayat lama tetap mencatat nama saat itu.
        await db.requests.update_many({"requesterId": uid}, {"$set": {"requesterName": upd["name"]}})
        await db.requests.update_many({"designerId": uid}, {"$set": {"designerName": upd["name"]}})
        await db.audit.insert_one({"id": str(uuid.uuid4()), "at": now_iso(), "by": u["id"], "byName": u["name"],
                                   "action": "Ubah nama pengguna", "userId": uid, "from": target["name"], "to": upd["name"]})
    return public_user(clean(await db.users.find_one({"id": uid})))


@app.delete("/api/users/{uid}")
async def reject_user(uid: str, u: dict = Depends(current_user)):
    """Tolak pendaftaran yang belum disetujui."""
    require_roles(u, {"Admin"}, "Pendaftaran ditolak oleh Admin.")
    target = await db.users.find_one({"id": uid})
    if not target or target.get("approved") is not False:
        err(400, "Hanya pendaftaran yang belum disetujui yang bisa ditolak.")
    await db.users.delete_one({"id": uid})
    return {"ok": True}


@app.get("/api/settings")
async def read_settings():
    st = await get_settings()
    st["statuses"] = PIPELINE
    st["publicBaseUrl"] = PUBLIC_BASE_URL
    st["mockDb"] = USE_MOCK_DB or not MONGO_URL
    st["emailDomains"] = ALLOWED_EMAIL_DOMAINS
    return st


@app.put("/api/settings")
async def write_settings(body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    require_roles(u, LEAD_ROLES)
    allowed = ["types", "divisions", "sizePresets", "brands", "workDays", "workHours", "holidays", "namingPattern", "defaultCapacity"]
    upd = {k: body[k] for k in allowed if k in body}
    if "workDays" in upd:
        upd["workDays"] = sorted({int(d) for d in upd["workDays"] if 1 <= int(d) <= 7})
        if not upd["workDays"]:
            err(400, "Pilih minimal satu hari kerja.")
    if "workHours" in upd:
        wh = upd["workHours"] or {}
        try:
            s0, s1 = _hm(wh["start"]), _hm(wh["end"])
            b0, b1 = (_hm(wh["breakStart"]), _hm(wh["breakEnd"])) if wh.get("breakStart") and wh.get("breakEnd") else (None, None)
        except Exception:
            err(400, "Format jam kerja tidak valid (JJ:MM).")
        if s1 <= s0:
            err(400, "Jam selesai harus setelah jam mulai.")
        if b0 is not None and not (s0 < b0 < b1 < s1):
            err(400, "Jam istirahat harus di dalam jam kerja.")
        upd["workHours"] = {"start": wh["start"], "end": wh["end"], "breakStart": wh.get("breakStart") or "", "breakEnd": wh.get("breakEnd") or ""}
    if "types" in upd:
        for t in upd["types"]:
            if not (t.get("name") or "").strip():
                err(400, "Nama jenis request tidak boleh kosong.")
            for k in ("minLeadDays", "draftDays"):
                if t.get(k) in ("", None):
                    t[k] = None
                else:
                    t[k] = max(0, int(t[k]))
    if upd:
        await db.settings.update_one({"id": "main"}, {"$set": upd})
    return await read_settings()


@app.get("/api/sla")
async def sla(type: str):
    st = await get_settings()
    e = earliest_safe_date(st, type)
    return {"earliestSafeDate": e.isoformat() if e else None, "today": today_wib().isoformat()}


# ---------------------------------------------------------------- requests
def apply_brief(r: dict, body: dict):
    for k in BRIEF_FIELDS:
        if k in body:
            r[k] = body[k]
    if "references" in body:
        r["references"] = [safe_url(x, "Referensi") for x in (body.get("references") or []) if (x or "").strip()]
    if "assetLink" in body:
        r["assetLink"] = safe_url(body.get("assetLink"), "Tautan aset")
    if isinstance(r.get("outputs"), list):
        norm = []
        for o in r["outputs"]:
            norm.append({
                "name": (o.get("name") or "").strip(), "size": (o.get("size") or "").strip(),
                "unit": o.get("unit") or "", "orientation": o.get("orientation") or "",
                "fileFormat": (o.get("fileFormat") or "").strip(),
                "fileLink": safe_url(o.get("fileLink"), "Tautan file"), "fileName": o.get("fileName") or "", "done": bool(o.get("done")),
            })
        r["outputs"] = norm


@app.post("/api/requests")
async def create_request(body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    r: Dict[str, Any] = {
        "id": str(uuid.uuid4()), "code": None, "status": S_DRAFT, "requesterId": u["id"], "requesterName": u["name"],
        "division": u["division"], "brand": "Cimol Bojot AA", "references": [], "copy": {}, "outputs": [],
        "isUrgent": False, "revisionRound": 0, "revisionNotes": [], "previewUrls": [], "reactions": {},
        "briefCheck": {"returnedCount": 0}, "minutesWithRequester": 0, "showInGallery": True, "isPick": False,
        "log": [], "stamps": {}, "createdAt": now_iso(), "updatedAt": now_iso(),
    }
    apply_brief(r, body)
    add_log(r, u, "Draft dibuat")
    await db.requests.insert_one(dict(r))
    return full(r, await get_settings())


@app.get("/api/requests")
async def list_requests(mine: bool = False, u: dict = Depends(current_user)):
    st = await get_settings()
    q: Dict[str, Any] = {}
    if mine:
        q = {"$or": [{"requesterId": u["id"]}, {"designerId": u["id"]}]}
    out = []
    async for r in db.requests.find(q):
        clean(r)
        if r["status"] == S_DRAFT and r["requesterId"] != u["id"]:
            continue
        out.append(summary(r, st))
    return sorted(out, key=lambda x: x["updatedAt"], reverse=True)


@app.get("/api/approvals")
async def approvals(u: dict = Depends(current_user)):
    """Request urgent yang menunggu persetujuan pengguna ini (Manager divisi, Creative Lead, Admin)."""
    st = await get_settings()
    out = []
    async for r in db.requests.find({"status": S_URGENT}):
        clean(r)
        sides = can_approve_urgent(u, r)
        if sides:
            out.append({**summary(r, st), "urgentReason": r.get("urgentReason"), "urgentApproval": r.get("urgentApproval") or {}, "sides": sides})
    return sorted(out, key=lambda x: x.get("neededDate") or "")


@app.get("/api/requests/{rid}")
async def get_request(rid: str, u: dict = Depends(current_user)):
    r = await load_request(rid)
    if not can_see_detail(u, r):
        err(403, "Brief lengkap hanya untuk divisi pengaju dan tim Creative.")
    return full(r, await get_settings())


@app.put("/api/requests/{rid}")
async def update_request(rid: str, body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    r = await load_request(rid)
    if not is_owner_side(u, r):
        err(403, "Hanya pengaju yang dapat mengubah brief.")
    if r["status"] not in (S_DRAFT, S_INCOMPLETE):
        err(400, "Brief sudah terkunci. Perubahan setelah brief diajukan dilakukan lewat \"Minta revisi\".")
    apply_brief(r, body)
    await save_request(r)
    return full(r, await get_settings())


@app.post("/api/requests/{rid}/submit")
async def submit(rid: str, u: dict = Depends(current_user)):
    r = await load_request(rid)
    st = await get_settings()
    if not is_owner_side(u, r):
        err(403, "Hanya pengaju yang dapat mengajukan brief.")
    if r["status"] not in (S_DRAFT, S_INCOMPLETE):
        err(400, "Brief ini sudah diajukan.")
    miss = validate_brief(r, st)
    if miss:
        err(400, f"Brief belum lengkap. Ada {len(miss)} hal yang perlu ditambah.", missing=miss)
    needed = parse_date(r["neededDate"])
    if needed < today_wib():
        err(400, "Tanggal dibutuhkan sudah lewat.")
    if not is_workday(needed, st):
        err(400, "Tanggal dibutuhkan jatuh di hari libur. Pilih hari kerja.")
    earliest = earliest_safe_date(st, r["type"])
    urgent = bool(earliest and needed < earliest)
    if urgent and not (r.get("urgentReason") or "").strip():
        err(400, "Wah, ini dadakan. Isi alasan urgent dulu ya.", missing=["Alasan urgent"],
            earliestSafeDate=earliest.isoformat())
    new_code = not r.get("code")
    if new_code:
        r["code"] = await next_code()
        r["submittedAt"] = now_iso()
    r["isUrgent"] = urgent
    if urgent and not (r.get("urgentApproval") or {}).get("leadAt"):
        r["urgentApproval"] = r.get("urgentApproval") or {"managerId": None, "managerAt": None, "leadId": None, "leadAt": None}
        set_status(r, u, S_URGENT, "Brief diajukan (urgent)", r.get("urgentReason", ""))
        await notify_many(await manager_ids(r["division"]) + await lead_ids(), "urgent", "Request urgent butuh persetujuan",
                          f"\"{r.get('title')}\" dari {r['division']} diajukan mendadak. Alasan: {r.get('urgentReason')}", r, u)
    else:
        set_status(r, u, S_SUBMITTED, "Brief diajukan")
        await notify_many(await lead_ids(), "brief-baru", "Brief baru menunggu dicek",
                          f"\"{r.get('title')}\" dari {r['division']}, butuh {r.get('neededDate')}.", r, u)
    for attempt in range(5):
        try:
            await save_request(r)
            break
        except Exception as e:
            if new_code and "duplicate" in str(e).lower() and attempt < 4:
                r["code"] = await next_code()
                continue
            raise
    return full(r, st)


@app.post("/api/requests/{rid}/approve-urgent")
async def approve_urgent(rid: str, body: Dict[str, Any] = Body(default={}), u: dict = Depends(current_user)):
    r = await load_request(rid)
    if r["status"] != S_URGENT:
        err(400, "Request ini tidak sedang menunggu persetujuan urgent.")
    ap = r.get("urgentApproval") or {}
    decision = body.get("decision", "setuju")
    is_manager = u["role"] == "Admin" or (u["role"] == "Manager Divisi" and u["division"] == r["division"])
    is_lead = u["role"] in LEAD_ROLES
    if not (is_manager or is_lead):
        err(403, "Persetujuan urgent hanya oleh Manager divisi pengaju dan Creative Lead.")
    if decision == "tolak":
        if not (body.get("note") or "").strip():
            err(400, "Isi alasan penolakan.")
        r["rejectReason"] = body["note"]
        set_status(r, u, S_REJECTED, "Urgent ditolak", body["note"])
        await notify(r.get("requesterId"), "ditolak", "Request urgent ditolak", f"\"{r.get('title')}\". Alasan: {body['note']}", r, u)
    else:
        sides = can_approve_urgent(u, r)
        if not sides:
            err(400, "Persetujuan dari sisi Anda sudah tercatat.")
        side = body.get("as") or sides[0]  # Admin tanpa pilihan: sisi Manager lebih dulu
        if side not in sides:
            err(400, "Persetujuan sisi itu sudah tercatat atau bukan wewenang Anda.")
        if side == "manager":
            ap.update({"managerId": u["id"], "managerName": u["name"], "managerRole": u["role"], "managerAt": now_iso()})
        else:
            ap.update({"leadId": u["id"], "leadName": u["name"], "leadRole": u["role"], "leadAt": now_iso()})
        r["urgentApproval"] = ap
        add_log(r, u, "Urgent disetujui sebagai " + ("Manager" if side == "manager" else "Creative Lead"))
        if ap.get("managerAt") and ap.get("leadAt"):
            set_status(r, u, S_SUBMITTED, "Urgent disetujui lengkap")
            await notify_many(await lead_ids(), "brief-baru", "Brief urgent menunggu dicek",
                              f"\"{r.get('title')}\" dari {r['division']} sudah disetujui sebagai urgent, butuh {r.get('neededDate')}.", r, u)
            await notify(r.get("requesterId"), "brief-diterima", "Request urgent disetujui",
                         f"\"{r.get('title')}\" lanjut ke cek brief.", r, u)
    await save_request(r)
    return full(r, await get_settings())


@app.post("/api/requests/{rid}/check-brief")
async def check_brief(rid: str, body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    require_roles(u, LEAD_ROLES, "Cek brief dilakukan oleh Creative Lead.")
    r = await load_request(rid)
    st = await get_settings()
    if r["status"] != S_SUBMITTED:
        if r["status"] == S_URGENT:
            err(400, "Request urgent belum disetujui Manager divisi dan Creative Lead.")
        err(400, "Request ini tidak sedang menunggu cek brief.")
    decision = body.get("decision")
    note = (body.get("note") or "").strip()
    bc = r.get("briefCheck") or {"returnedCount": 0}
    if decision == "kembalikan":
        missing = [m for m in (body.get("missing") or []) if m]
        if not missing:
            err(400, "Centang hal yang belum lengkap sebelum mengembalikan brief.")
        if not note:
            err(400, "Tulis catatan untuk pengaju.")
        bc.update({"missing": missing, "note": note, "by": u["name"], "at": now_iso(),
                   "returnedCount": bc.get("returnedCount", 0) + 1})
        r["briefCheck"] = bc
        set_status(r, u, S_INCOMPLETE, "Brief dikembalikan", note)
        await notify(r.get("requesterId"), "brief-dikembalikan", "Brief perlu dilengkapi",
                     f"\"{r.get('title')}\": {len(missing)} hal perlu ditambah. Catatan: {note}", r, u)
    elif decision == "tolak":
        if not note:
            err(400, "Isi alasan penolakan.")
        r["rejectReason"] = note
        set_status(r, u, S_REJECTED, "Request ditolak", note)
        await notify(r.get("requesterId"), "ditolak", "Request ditolak", f"\"{r.get('title')}\". Alasan: {note}", r, u)
    elif decision == "terima":
        unticked = [i for i in BRIEF_CHECK_ITEMS if i not in (body.get("checked") or [])]
        if unticked:
            err(400, "Tandai semua poin cek brief sebelum menerima.", missing=unticked)
        if body.get("priority") not in ("Normal", "Tinggi", "Urgent"):
            err(400, "Tetapkan prioritas (Normal, Tinggi, atau Urgent).")
        d = clean(await db.users.find_one({"id": body.get("designerId"), "active": True}))
        if not d or d["role"] not in ("Designer", "Creative Lead"):
            err(400, "Tunjuk desainer dulu sebelum menerima brief.")
        load = await designer_load(d["id"])
        if load >= d.get("capacity", 5) and not body.get("confirm"):
            err(409, f"{d['name']} sudah memegang {load} dari {d.get('capacity', 5)} request. Tetap tugaskan?",
                needsConfirm=True)
        t = type_cfg(st, r["type"]) or {}
        draft_days = t.get("draftDays") if t.get("draftDays") is not None else 2
        r.update({
            "priority": body["priority"], "designerId": d["id"], "designerName": d["name"],
            "acceptedAt": now_iso(), "deadlineFinal": r["neededDate"],
            "deadlineDraft": min(add_workdays(today_wib(), int(draft_days), st), max(parse_date(r["neededDate"]), today_wib())).isoformat(),
        })
        bc.update({"missing": [], "note": note, "by": u["name"], "at": now_iso()})
        r["briefCheck"] = bc
        set_status(r, u, S_QUEUE, "Brief diterima", f"Desainer: {d['name']}")
        await notify(d["id"], "ditugaskan", "Request baru untuk kamu",
                     f"\"{r.get('title')}\" dari {r['division']}. Draft pertama paling lambat {r['deadlineDraft']}, final {r['deadlineFinal']}.", r, u)
        await notify(r.get("requesterId"), "brief-diterima", "Brief diterima, masuk antrean",
                     f"\"{r.get('title')}\" dikerjakan {d['name']}.", r, u)
    else:
        err(400, "Pilih keputusan: terima, kembalikan, atau tolak.")
    await save_request(r)
    return full(r, st)


def require_maker(u: dict, r: dict):
    if not (u["role"] in LEAD_ROLES or u["id"] == r.get("designerId")):
        err(403, "Hanya desainer yang ditugaskan atau Creative Lead.")


@app.post("/api/requests/{rid}/start")
async def start(rid: str, u: dict = Depends(current_user)):
    r = await load_request(rid)
    require_maker(u, r)
    if r["status"] != S_QUEUE:
        err(400, "Hanya request berstatus Antre yang bisa mulai dikerjakan.")
    set_status(r, u, S_WORK, "Mulai dikerjakan")
    await save_request(r)
    return full(r, await get_settings())


@app.post("/api/requests/{rid}/move")
async def move(rid: str, body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    """Dipakai drag-and-drop di papan. Hanya perpindahan tanpa isian yang diizinkan."""
    r = await load_request(rid)
    to = body.get("to")
    if r["status"] == to:
        return full(r, await get_settings())
    if r["status"] == S_QUEUE and to == S_WORK:
        return await start(rid, u)
    err(400, f"Perpindahan {r['status']} → {to} perlu diisi lewat detail request.", openDetail=True)


@app.post("/api/requests/{rid}/to-internal-review")
async def to_internal_review(rid: str, body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    r = await load_request(rid)
    require_maker(u, r)
    if r["status"] not in (S_WORK, S_REVISION):
        err(400, "Hasil hanya bisa dikirim dari status Dikerjakan atau Revisi.")
    url = safe_url(body.get("previewUrl"), "Pratinjau")
    if not url:
        err(400, "Lampirkan pratinjau hasil (gambar atau tautan).")
    r.setdefault("previewUrls", []).append({"url": url, "round": r.get("revisionRound", 0), "at": now_iso(), "note": body.get("note", "")})
    r["makerId"] = u["id"] if u["id"] == r.get("designerId") else r.get("designerId")
    for n in r.get("revisionNotes", []):
        n["resolved"] = True
    set_status(r, u, S_INTERNAL, "Hasil dikirim ke review internal")
    reviewers = [i for i in await lead_ids() if i not in (r.get("designerId"), u["id"])]
    if not reviewers and u["id"] == r.get("designerId"):
        # Pembuatnya Creative Lead sendiri: minta desainer lain (atau Admin) yang mereview.
        reviewers = [x["id"] async for x in db.users.find({"role": "Designer", "active": True}) if x["id"] != u["id"] and x.get("approved") is not False]
        if not reviewers:
            reviewers = [x["id"] async for x in db.users.find({"role": "Admin", "active": True}) if x["id"] != u["id"]]
    await notify_many(reviewers, "review-internal", "Hasil menunggu review internal",
                      f"\"{r.get('title')}\" dari {r.get('designerName')} siap dicek sebelum dikirim ke pengaju.", r, u)
    await save_request(r)
    return full(r, await get_settings())


@app.post("/api/requests/{rid}/internal-review")
async def internal_review(rid: str, body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    require_roles(u, CREATIVE_ROLES, "Review internal dilakukan tim Creative.")
    r = await load_request(rid)
    if r["status"] != S_INTERNAL:
        err(400, "Request ini tidak sedang di review internal.")
    if u["id"] == r.get("designerId"):
        err(400, "Review internal harus oleh orang lain, bukan pembuat desain.")
    if body.get("decision") == "kembali":
        if not (body.get("note") or "").strip():
            err(400, "Tulis catatan untuk desainer.")
        set_status(r, u, S_WORK, "Dikembalikan dari review internal", body["note"])
        await notify(r.get("designerId"), "revisi-diminta", "Dikembalikan dari review internal",
                     f"\"{r.get('title')}\". Catatan: {body['note']}", r, u)
    else:
        items = body.get("items") or {}
        unticked = [i for i in INTERNAL_REVIEW_ITEMS if not items.get(i)]
        if unticked:
            err(400, "Checklist review internal belum lengkap.", missing=unticked)
        r["internalReview"] = {"items": items, "by": u["name"], "byId": u["id"], "at": now_iso()}
        r["reviewerId"] = u["id"]
        set_status(r, u, S_REVIEW, "Lolos review internal, dikirim ke pengaju")
        rnd = r.get("revisionRound", 0)
        if rnd:
            await notify(r.get("requesterId"), "revisi-selesai", f"Revisi ke-{rnd} selesai dikerjakan",
                         f"Tim Creative sudah mengerjakan revisi \"{r.get('title')}\". Cek hasilnya, lalu setujui.", r, u)
        else:
            await notify(r.get("requesterId"), "hasil-siap", "Hasil desain siap direview",
                         f"Tim Creative sudah menyelesaikan \"{r.get('title')}\". Cek hasilnya, lalu setujui atau minta revisi.", r, u)
    await save_request(r)
    return full(r, await get_settings())


@app.post("/api/requests/{rid}/request-revision")
async def request_revision(rid: str, body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    r = await load_request(rid)
    if not is_owner_side(u, r):
        err(403, "Hanya pengaju yang dapat meminta revisi.")
    if r["status"] != S_REVIEW:
        err(400, "Revisi hanya bisa diminta saat status Review Requester.")
    text = (body.get("text") or "").strip()
    if not text:
        err(400, "Tulis catatan revisi supaya desainer tahu apa yang diubah.")
    if r.get("revisionRound", 0) >= MAX_REVISIONS:
        err(400, "Nyawa revisi habis — ajukan request baru ya.", livesLeft=0)
    r["revisionRound"] = r.get("revisionRound", 0) + 1
    r.setdefault("revisionNotes", []).append({
        "id": str(uuid.uuid4()), "round": r["revisionRound"], "authorId": u["id"], "authorName": u["name"],
        "text": text, "link": safe_url(body.get("link"), "Lampiran revisi"), "resolved": False, "at": now_iso(),
    })
    set_status(r, u, S_REVISION, f"Minta revisi (ronde {r['revisionRound']})", text)
    await notify(r.get("designerId"), "revisi-diminta", f"Pengaju minta revisi (ronde {r['revisionRound']})",
                 f"\"{r.get('title')}\": {text[:160]}", r, u)
    await save_request(r)
    return full(r, await get_settings())


@app.post("/api/requests/{rid}/approve")
async def approve(rid: str, u: dict = Depends(current_user)):
    r = await load_request(rid)
    if not is_owner_side(u, r):
        err(403, "Hanya pengaju yang dapat menyetujui hasil.")
    if r["status"] != S_REVIEW:
        err(400, "Hasil hanya bisa disetujui saat status Review Requester.")
    r["approvedAt"] = now_iso()
    set_status(r, u, S_APPROVED, "Hasil disetujui pengaju")
    await notify(r.get("designerId"), "disetujui", "Hasil disetujui pengaju",
                 f"\"{r.get('title')}\" disetujui{' tanpa revisi' if not r.get('revisionRound') else ''}. Siapkan file final dan serahkan.", r, u)
    await save_request(r)
    out = full(r, await get_settings())
    out["celebrate"] = "sekali-jadi" if r.get("revisionRound", 0) == 0 else "disetujui"
    return out


@app.post("/api/requests/{rid}/finish")
async def finish(rid: str, body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    r = await load_request(rid)
    st = await get_settings()
    require_maker(u, r)
    if r["status"] != S_APPROVED:
        err(400, "Serah terima hanya setelah hasil disetujui pengaju.")
    outs = body.get("outputs") or []
    cur = r.get("outputs") or []
    safe_url(body.get("driveFolderLink"), "Tautan folder Drive")
    safe_url(body.get("thumbnailUrl"), "Thumbnail")
    for o in outs:
        safe_url(o.get("fileLink"), "Tautan file")
    if len(outs) != len(cur):
        err(400, "Jumlah output tidak sama dengan brief.")
    miss = []
    if not (body.get("driveFolderLink") or "").strip():
        miss.append("Tautan folder Drive")
    if not (body.get("thumbnailUrl") or "").strip():
        miss.append("Thumbnail untuk galeri")
    warnings = []
    for i, o in enumerate(outs):
        if not (o.get("fileLink") or "").strip() or not (o.get("fileName") or "").strip():
            miss.append(f"Output {i + 1} ({cur[i].get('name')}): tautan file dan nama file")
        elif not NAME_RE.match(o["fileName"].strip()):
            warnings.append(f"Nama file \"{o['fileName']}\" tidak mengikuti pola {st.get('namingPattern')}.")
    if miss:
        err(400, "Serah terima belum lengkap.", missing=miss)
    for i, o in enumerate(outs):
        cur[i].update({"fileLink": o["fileLink"].strip(), "fileName": o["fileName"].strip(), "done": True})
    r.update({
        "outputs": cur, "driveFolderLink": body["driveFolderLink"].strip(), "thumbnailUrl": body["thumbnailUrl"].strip(),
        "showInGallery": bool(body.get("showInGallery", True)), "finishedAt": now_iso(),
    })
    set_status(r, u, S_DONE, "Diserahkan ke pengaju")
    await notify(r.get("requesterId"), "selesai", "File final sudah diserahkan",
                 f"\"{r.get('title')}\" selesai. File final dan folder Drive sudah bisa dibuka.", r, u)
    await save_request(r)
    out = full(r, st)
    out["warnings"] = warnings
    return out


@app.post("/api/requests/{rid}/cancel")
async def cancel(rid: str, body: Dict[str, Any] = Body(default={}), u: dict = Depends(current_user)):
    r = await load_request(rid)
    if r["status"] in CLOSED:
        err(400, "Request ini sudah ditutup.")
    lead = u["role"] in LEAD_ROLES
    if not lead:
        if not is_owner_side(u, r):
            err(403, "Hanya pengaju atau Creative Lead yang dapat membatalkan.")
        if r["status"] not in (S_DRAFT, S_URGENT, S_SUBMITTED, S_INCOMPLETE, S_QUEUE):
            err(400, "Request sudah dikerjakan. Hubungi Creative Lead untuk membatalkan.")
    prev = r["status"]
    note = str(body.get("note") or "").strip()[:300]
    set_status(r, u, S_CANCELLED, "Dibatalkan", note)
    await save_request(r)
    if prev != S_DRAFT:
        text = f"\"{r.get('title')}\" dibatalkan oleh {u['name']}." + (f" Alasan: {note}" if note else "")
        await notify(r.get("requesterId"), "dibatalkan", "Request dibatalkan", text, r, u)
        if r.get("designerId") != r.get("requesterId"):
            await notify(r.get("designerId"), "dibatalkan", "Request dibatalkan, tidak perlu dilanjutkan", text, r, u)
    return full(r, await get_settings())


@app.post("/api/requests/{rid}/reassign")
async def reassign(rid: str, body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    """Ganti desainer pada request yang sedang berjalan (Creative Lead/Admin)."""
    require_roles(u, LEAD_ROLES, "Desainer diganti oleh Creative Lead.")
    r = await load_request(rid)
    if r["status"] not in ACTIVE_FOR_DESIGNER | {S_APPROVED}:
        err(400, "Desainer hanya bisa diganti pada request yang sedang berjalan.")
    d = clean(await db.users.find_one({"id": body.get("designerId"), "active": True}))
    if not d or d["role"] not in ("Designer", "Creative Lead") or d.get("approved") is False:
        err(400, "Pilih desainer yang aktif.")
    if d["id"] == r.get("designerId"):
        err(400, f"Request ini sudah dipegang {d['name']}.")
    load = await designer_load(d["id"])
    if load >= d.get("capacity", 5) and not body.get("confirm"):
        err(409, f"{d['name']} sudah memegang {load} dari {d.get('capacity', 5)} request. Tetap alihkan?", needsConfirm=True)
    old_id, old_name = r.get("designerId"), r.get("designerName") or "-"
    reason = str(body.get("note") or "").strip()[:200]
    r.update({"designerId": d["id"], "designerName": d["name"]})
    if r.get("makerId"):
        r["makerId"] = d["id"]
    add_log(r, u, "Desainer diganti", note=f"{old_name} → {d['name']}" + (f". {reason}" if reason else ""))
    await save_request(r)
    title = f"\"{r.get('title')}\""
    await notify(d["id"], "ditugaskan", "Request dialihkan ke kamu",
                 f"{title} (status {r['status']}) sebelumnya dipegang {old_name}. Deadline final {_tgl(r.get('deadlineFinal'))}.", r, u)
    await notify(old_id, "dialihkan", "Request dialihkan ke desainer lain", f"{title} sekarang dipegang {d['name']}.", r, u)
    await notify(r.get("requesterId"), "dialihkan", "Desainer diganti", f"{title} sekarang dikerjakan {d['name']}.", r, u)
    return full(r, await get_settings())


@app.delete("/api/requests/{rid}")
async def delete_draft(rid: str, u: dict = Depends(current_user)):
    r = await load_request(rid)
    if r["status"] != S_DRAFT or r["requesterId"] != u["id"]:
        err(400, "Hanya draft milik sendiri yang bisa dihapus.")
    await db.requests.delete_one({"id": rid})
    return {"ok": True}


@app.post("/api/requests/{rid}/react")
async def react(rid: str, body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    emoji = body.get("emoji")
    if emoji not in ("👏", "🔥", "😍", "💡"):
        err(400, "Reaksi tidak dikenal.")
    r = await load_request(rid)
    if r["status"] != S_DONE or not r.get("showInGallery"):
        err(400, "Reaksi hanya untuk karya di galeri.")
    lst = r.setdefault("reactions", {}).setdefault(emoji, [])
    if u["id"] in lst:
        lst.remove(u["id"])
    else:
        lst.append(u["id"])
    await db.requests.update_one({"id": rid}, {"$set": {"reactions": r["reactions"]}})
    return {"reactions": r["reactions"]}


# ---------------------------------------------------------------- queue, gallery, dashboard
@app.get("/api/queue")
async def queue(u: dict = Depends(current_user)):
    """Ringkasan antrean untuk semua pengguna yang sudah masuk."""
    st = await get_settings()
    cards = []
    async for r in db.requests.find({"status": {"$nin": [S_DRAFT, S_CANCELLED, S_REJECTED]}}):
        clean(r)
        if r["status"] == S_DONE and r.get("finishedAt"):
            fin = datetime.fromisoformat(r["finishedAt"])
            if datetime.now(timezone.utc) - fin > timedelta(days=14):
                continue
        cards.append(summary(r, st))
    counts = {s: 0 for s in [S_URGENT] + PIPELINE}
    for c in cards:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    active = [c for c in cards if c["status"] not in (S_DONE, S_APPROVED)]
    return {
        "cards": sorted(cards, key=lambda c: (c.get("deadlineFinal") or c.get("neededDate") or "9999", c["createdAt"])),
        "counts": counts,
        "overdue": sum(1 for c in active if c["overdue"]),
        "atRisk": sum(1 for c in active if c["atRisk"]),
        "active": len(active),
        "statuses": [S_URGENT] + PIPELINE,
        "today": today_wib().isoformat(),
    }


@app.get("/api/gallery")
async def gallery(u: dict = Depends(current_user)):
    out = []
    async for r in db.requests.find({"status": S_DONE, "showInGallery": True}):
        out.append({
            "id": r["id"], "code": r["code"], "title": r["title"], "division": r["division"], "type": r["type"],
            "designerName": r.get("designerName"), "requesterName": r.get("requesterName"),
            "thumbnailUrl": r.get("thumbnailUrl"), "finishedAt": r.get("finishedAt"),
            "reactions": r.get("reactions") or {}, "isPick": bool(r.get("isPick")),
            "revisionRound": r.get("revisionRound", 0),
        })
    return sorted(out, key=lambda x: (x["isPick"], x["finishedAt"] or ""), reverse=True)


@app.post("/api/gallery/{rid}/pick")
async def pick(rid: str, u: dict = Depends(current_user)):
    require_roles(u, LEAD_ROLES, "Karya Pilihan ditentukan Creative Lead.")
    r = await load_request(rid)
    new = not r.get("isPick")
    if new:
        await db.requests.update_many({"isPick": True}, {"$set": {"isPick": False}})
    await db.requests.update_one({"id": rid}, {"$set": {"isPick": new}})
    return {"isPick": new}


def pct(a: int, b: int) -> Optional[float]:
    return round(a * 100 / b, 1) if b else None


@app.get("/api/dashboard")
async def dashboard(frm: Optional[str] = None, to: Optional[str] = None, division: Optional[str] = None,
                    u: dict = Depends(current_user)):
    st = await get_settings()
    t = today_wib()
    d_from = parse_date(frm) if frm else t.replace(day=1)
    d_to = parse_date(to) if to else t
    rows = []
    async for r in db.requests.find({"status": {"$ne": S_DRAFT}}):
        clean(r)
        sub = r.get("submittedAt") or r["createdAt"]
        d = datetime.fromisoformat(sub).astimezone(WIB).date()
        if d_from <= d <= d_to and (not division or r["division"] == division):
            r["_d"] = d
            rows.append(r)

    def stats(items: List[dict]) -> dict:
        total = len(items)
        done = [r for r in items if r["status"] == S_DONE]
        on_time = [r for r in done if r.get("finishedAt") and r.get("deadlineFinal")
                   and datetime.fromisoformat(r["finishedAt"]).astimezone(WIB).date() <= date.fromisoformat(r["deadlineFinal"])]
        days, hrs = [], []
        for r in done:
            if r.get("acceptedAt") and r.get("finishedAt"):
                a = datetime.fromisoformat(r["acceptedAt"]).astimezone(WIB).date()
                f = datetime.fromisoformat(r["finishedAt"]).astimezone(WIB).date()
                days.append(workdays_between(a, f, st))
                hrs.append(work_minutes(datetime.fromisoformat(r["acceptedAt"]), datetime.fromisoformat(r["finishedAt"]), st) / 60)
        reviewed = [r for r in items if r["status"] in (S_APPROVED, S_DONE)]
        return {
            "total": total, "selesai": len(done), "onTimePct": pct(len(on_time), len(done)),
            "avgDays": round(sum(days) / len(days), 1) if days else None,
            "avgHours": round(sum(hrs) / len(hrs), 1) if hrs else None,
            "avgRevisi": round(sum(r.get("revisionRound", 0) for r in reviewed) / len(reviewed), 2) if reviewed else None,
            "urgentPct": pct(sum(1 for r in items if r.get("isUrgent")), total),
            "returnedPct": pct(sum(1 for r in items if (r.get("briefCheck") or {}).get("returnedCount", 0) > 0), total),
            "avgHoursWithRequester": round(sum(r.get("minutesWithRequester", 0) for r in items) / 60 / total, 1) if total else None,
        }

    per_div = []
    for d in st["divisions"]:
        items = [r for r in rows if r["division"] == d["name"]]
        if items:
            per_div.append({"division": d["name"], "color": d["color"], "emoji": d["emoji"], **stats(items)})
    per_type = []
    for ty in st["types"]:
        n = sum(1 for r in rows if r["type"] == ty["name"])
        if n:
            per_type.append({"type": ty["name"], "total": n})
    per_designer = []
    async for x in db.users.find({"role": {"$in": ["Designer", "Creative Lead"]}, "active": True}):
        per_designer.append({
            "name": x["name"], "specialty": x.get("specialty"), "capacity": x.get("capacity", 5),
            "active": await designer_load(x["id"]),
            "selesai": sum(1 for r in rows if r.get("designerId") == x["id"] and r["status"] == S_DONE),
        })
    weeks: Dict[str, dict] = {}
    for r in rows:
        monday = r["_d"] - timedelta(days=r["_d"].weekday())
        w = weeks.setdefault(monday.isoformat(), {"week": monday.isoformat(), "masuk": 0, "selesai": 0, "urgent": 0})
        w["masuk"] += 1
        w["urgent"] += 1 if r.get("isUrgent") else 0
        w["selesai"] += 1 if r["status"] == S_DONE else 0
    overdue = [summary(r, st) for r in rows if flags(r, st)["overdue"]]
    return {
        "from": d_from.isoformat(), "to": d_to.isoformat(), "totals": stats(rows),
        "perDivision": sorted(per_div, key=lambda x: -x["total"]),
        "perType": sorted(per_type, key=lambda x: -x["total"]),
        "perDesigner": per_designer, "weekly": [weeks[k] for k in sorted(weeks)], "overdue": overdue,
    }


OVERTIME_ACTIONS = {"Mulai dikerjakan", "Hasil dikirim ke review internal", "Diserahkan ke pengaju"}


@app.get("/api/workhours")
async def workhours(frm: str, to: str, u: dict = Depends(current_user)):
    """Hitung menit jam kerja antara dua waktu (ISO, WIB bila tanpa zona). Dipakai untuk pengecekan."""
    st = await get_settings()
    try:
        a, b = datetime.fromisoformat(frm), datetime.fromisoformat(to)
    except Exception:
        err(400, "Format waktu tidak valid.")
    a = a if a.tzinfo else a.replace(tzinfo=WIB)
    b = b if b.tzinfo else b.replace(tzinfo=WIB)
    return {"minutes": work_minutes(a, b, st), "hoursPerDay": hours_per_day(st), "overtimeAtEnd": is_overtime(b, st)}


def _wib_date(iso: Optional[str]) -> Optional[date]:
    try:
        return datetime.fromisoformat(iso).astimezone(WIB).date() if iso else None
    except Exception:
        return None


def _avg(vals: List[float], nd: int = 1) -> Optional[float]:
    return round(sum(vals) / len(vals), nd) if vals else None


@app.get("/api/performance")
async def performance(frm: Optional[str] = None, to: Optional[str] = None, u: dict = Depends(current_user)):
    """Lama pengerjaan per jenis request (semua pengguna) dan performa per desainer
    (Creative Lead/Admin melihat semua; desainer melihat dirinya sendiri)."""
    st = await get_settings()
    t = today_wib()
    d_from = parse_date(frm) if frm else t.replace(day=1)
    d_to = parse_date(to) if to else t
    rows = []
    async for r in db.requests.find({"status": {"$nin": [S_DRAFT, S_CANCELLED, S_REJECTED]}}):
        clean(r)
        d = _wib_date(r.get("submittedAt") or r["createdAt"])
        if d and d_from <= d <= d_to:
            rows.append(r)

    def measure(items: List[dict]) -> dict:
        done = [r for r in items if r["status"] == S_DONE and r.get("acceptedAt") and r.get("finishedAt")]
        total_days, draft_days, wait_hours = [], [], []
        on_time = draft_on_time = draft_n = 0
        overtime_acts, overtime_reqs = 0, 0
        for r in items:  # lembur = aksi tim Creative di luar jam kerja
            n = 0
            for l in (r.get("log") or []):
                if l.get("action") in OVERTIME_ACTIONS and l.get("by") == r.get("designerId"):
                    try:
                        n += 1 if is_overtime(datetime.fromisoformat(l["at"]), st) else 0
                    except Exception:
                        pass
            overtime_acts += n
            overtime_reqs += 1 if n else 0
        for r in done:
            a, f = _wib_date(r["acceptedAt"]), _wib_date(r["finishedAt"])
            total_days.append(work_minutes(datetime.fromisoformat(r["acceptedAt"]), datetime.fromisoformat(r["finishedAt"]), st) / 60)
            wait_hours.append(r.get("minutesWithRequester", 0) / 60)
            if r.get("deadlineFinal") and f <= date.fromisoformat(r["deadlineFinal"]):
                on_time += 1
        for r in items:  # draft pertama = hasil pertama yang dikirim desainer
            first = (r.get("previewUrls") or [{}])[0].get("at")
            if r.get("acceptedAt") and first:
                a, p = _wib_date(r["acceptedAt"]), _wib_date(first)
                draft_days.append(work_minutes(datetime.fromisoformat(r["acceptedAt"]), datetime.fromisoformat(first), st) / 60)
                draft_n += 1
                if r.get("deadlineDraft") and p <= date.fromisoformat(r["deadlineDraft"]):
                    draft_on_time += 1
        decided = [r for r in items if r["status"] in (S_APPROVED, S_DONE)]
        bounced = sum(1 for r in items for l in (r.get("log") or []) if l.get("action") == "Dikembalikan dari review internal")
        return {
            "total": len(items), "selesai": len(done),
            "avgHours": _avg(total_days), "minHours": round(min(total_days), 1) if total_days else None,
            "maxHours": round(max(total_days), 1) if total_days else None,
            "avgDraftHours": _avg(draft_days), "draftOnTimePct": pct(draft_on_time, draft_n),
            "overtimeActions": overtime_acts, "overtimeRequests": overtime_reqs,
            "onTimePct": pct(on_time, len(done)),
            "avgRevisi": _avg([r.get("revisionRound", 0) for r in decided], 2),
            "sekaliJadiPct": pct(sum(1 for r in decided if not r.get("revisionRound")), len(decided)),
            "avgWaitHours": _avg(wait_hours), "internalBounce": bounced,
        }

    hpd = hours_per_day(st)
    per_type = []
    for ty in st["types"]:
        items = [r for r in rows if r.get("type") == ty["name"]]
        if items:
            m = measure(items)
            per_type.append({"type": ty["name"], "media": ty.get("media"), "minLeadDays": ty.get("minLeadDays"),
                             "overSla": bool(m["avgHours"] is not None and ty.get("minLeadDays") is not None and m["avgHours"] > ty["minLeadDays"] * hpd), **m})
    known = {ty["name"] for ty in st["types"]}
    other = [r for r in rows if r.get("type") not in known]
    if other:
        per_type.append({"type": "Jenis lama / lainnya", "media": "-", "minLeadDays": None, "overSla": False, **measure(other)})

    per_designer = []
    scope = "none"
    if u["role"] in LEAD_ROLES:
        scope = "all"
    elif u["role"] == "Designer":
        scope = "self"
    if scope != "none":
        async for x in db.users.find({"role": {"$in": ["Designer", "Creative Lead"]}, "active": True}):
            if scope == "self" and x["id"] != u["id"]:
                continue
            items = [r for r in rows if r.get("designerId") == x["id"]]
            if not items and x["role"] != "Designer":
                continue
            per_designer.append({"id": x["id"], "name": x["name"], "avatar": x.get("avatar"), "specialty": x.get("specialty"),
                                 "capacity": x.get("capacity", 5), "active": await designer_load(x["id"]), **measure(items)})
        per_designer.sort(key=lambda p: -p["selesai"])
    assigned = [r for r in rows if r.get("designerId")]
    return {"from": d_from.isoformat(), "to": d_to.isoformat(), "team": measure(assigned), "hoursPerDay": hpd,
            "workHours": st.get("workHours") or DEFAULT_SETTINGS["workHours"], "workDays": st.get("workDays"),
            "perType": sorted(per_type, key=lambda p: -p["total"]), "perDesigner": per_designer, "scope": scope}


@app.get("/api/export/requests.csv")
async def export_csv(u: dict = Depends(current_user)):
    require_roles(u, LEAD_ROLES)
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(["Kode", "Judul", "Divisi", "Pengaju", "Jenis", "Media", "Status", "Urgent", "Prioritas", "Desainer",
                "Tanggal dibutuhkan", "Deadline draft", "Ronde revisi", "Brief dikembalikan", "Diajukan", "Selesai"])
    async for r in db.requests.find({"status": {"$ne": S_DRAFT}}):
        w.writerow([r.get("code"), r.get("title"), r.get("division"), r.get("requesterName"), r.get("type"), r.get("media"),
                    r.get("status"), "Ya" if r.get("isUrgent") else "Tidak", r.get("priority") or "", r.get("designerName") or "",
                    r.get("neededDate"), r.get("deadlineDraft") or "", r.get("revisionRound", 0),
                    (r.get("briefCheck") or {}).get("returnedCount", 0), r.get("submittedAt") or "", r.get("finishedAt") or ""])
    data = "﻿" + buf.getvalue()
    return StreamingResponse(iter([data]), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=creative-requests.csv"})


# ---------------------------------------------------------------- notifikasi & info pembaruan (API)
@app.get("/api/notifications")
async def list_notifications(u: dict = Depends(current_user)):
    items = [clean(n) async for n in db.notifications.find({"userId": u["id"]})]
    items.sort(key=lambda n: n["at"], reverse=True)
    return {"items": items[:40], "unread": sum(1 for n in items if not n.get("read"))}


@app.post("/api/notifications/read")
async def read_notifications(body: Dict[str, Any] = Body(default={}), u: dict = Depends(current_user)):
    q: Dict[str, Any] = {"userId": u["id"]}
    if body.get("ids"):
        q["id"] = {"$in": [str(i) for i in body["ids"]]}
    elif body.get("requestId"):
        q["requestId"] = str(body["requestId"])
    await db.notifications.update_many(q, {"$set": {"read": True}})
    return await list_notifications(u)


@app.post("/api/jobs/reminders/run")
async def reminders_run(body: Dict[str, Any] = Body(default={}), u: dict = Depends(current_user)):
    """Jalankan pengingat sekarang (Admin). asOf dipakai untuk uji: anggap hari ini tanggal tersebut."""
    require_roles(u, {"Admin"})
    return await run_reminders(parse_date(body["asOf"]) if body.get("asOf") else None)


@app.get("/api/email/status")
async def email_status(u: dict = Depends(current_user)):
    require_roles(u, {"Admin"})
    logs = [clean(x) async for x in db.email_log.find({})]
    logs.sort(key=lambda x: x["at"], reverse=True)
    no_email = [x["name"] async for x in db.users.find({"active": True, "role": {"$in": ["Requester", "Manager Divisi"]}}) if not x.get("email")]
    return {"mode": email_mode(), "from": EMAIL_FROM if email_mode() != "off" else "", "smtpHost": SMTP_HOST, "smtpUser": SMTP_USER,
            "hasBaseUrl": bool(PUBLIC_BASE_URL), "kinds": sorted(EMAIL_KINDS), "log": logs[:30],
            "sent": sum(1 for x in logs if x.get("status") == "terkirim"), "failed": sum(1 for x in logs if x.get("status") == "gagal"),
            "usersWithoutEmail": no_email[:20]}


@app.post("/api/email/test")
async def email_test(body: Dict[str, Any] = Body(default={}), u: dict = Depends(current_user)):
    """Kirim email contoh (Admin) untuk memastikan akun Google Workspace sudah benar."""
    require_roles(u, {"Admin"})
    to = (body.get("to") or u.get("email") or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}", to):
        err(400, "Isi alamat email tujuan uji.")
    if email_mode() == "off":
        err(400, "Email belum diatur. Isi SMTP_USER dan SMTP_PASS di Railway, lalu deploy ulang.")
    sample = {"id": "contoh", "code": "CR-CONTOH", "title": "Flyer Promo B1G1", "type": "Flyer / Poster / Voucher",
              "neededDate": today_wib().isoformat(), "designerName": "Desainer", "status": S_REVIEW}
    html, text = build_email("Hasil desain siap direview", "Ini email uji dari Creative Request. Bila email ini sampai, pengaturan email sudah benar.",
                             sample, "hasil-siap", u["name"])
    e = await send_email(to, "[Uji] Email Creative Request", html, text, {"kind": "uji", "userId": u["id"]})
    if e["status"] != "terkirim":
        err(502, "Email uji gagal dikirim: " + (e.get("error") or ""), hint=SMTP_HINT)
    return e


SMTP_HINT = ("Untuk Google Workspace: pakai akun pengirim (mis. creative@citarasakuliner.com) dengan Verifikasi 2 Langkah aktif, "
             "buat App Password di myaccount.google.com/apppasswords, lalu isi SMTP_USER dan SMTP_PASS. "
             "Bila App Password tidak tersedia, Admin Workspace perlu mengizinkannya.")


# ---------------------------------------------------------------- siapa yang sedang online
ONLINE_WINDOW = 75  # detik tanpa detak -> dianggap offline
PAGE_LABEL = {"/": "Antrean", "/saya": "Request Saya", "/galeri": "Galeri", "/dashboard": "Dashboard", "/brand-kit": "Brand Kit",
              "/pengaturan": "Pengaturan", "/profil": "Profil", "/direksi": "Report Direksi", "/update": "Update terbaru"}


async def page_label(path: str) -> str:
    path = "/" + str(path or "/").strip("/")[:80]
    if path in PAGE_LABEL:
        return PAGE_LABEL[path]
    if path == "/ajukan" or path.startswith("/ajukan/"):
        return "Racik Brief (mengisi brief)"
    if path.startswith("/r/"):
        r = await db.requests.find_one({"id": path[3:]})
        return f"Request {r['code']}" if r and r.get("code") else "Detail request"
    return "Halaman lain"


async def online_list(u: dict) -> List[dict]:
    cut = time.time() - ONLINE_WINDOW
    rows = [clean(p) async for p in db.presence.find({"ts": {"$gte": cut}})]
    rows.sort(key=lambda p: (p["userId"] != u["id"], p["name"].lower()))
    return [{"id": p["userId"], "name": p["name"], "avatar": p.get("avatar"), "role": p.get("role"), "division": p.get("division"),
             "label": p.get("label"), "me": p["userId"] == u["id"]} for p in rows]


@app.post("/api/presence")
async def presence_beat(body: Dict[str, Any] = Body(default={}), u: dict = Depends(current_user)):
    """Detak dari aplikasi yang sedang terbuka: catat halaman, kembalikan daftar yang online."""
    doc = {"userId": u["id"], "name": u["name"], "avatar": u.get("avatar"), "role": u["role"], "division": u["division"],
           "label": await page_label(body.get("path")), "ts": time.time()}
    await db.presence.update_one({"userId": u["id"]}, {"$set": doc}, upsert=True)
    # Daftar online hanya untuk Creative Lead dan Admin; pengguna lain tetap tercatat tetapi tidak melihat daftarnya.
    return {"online": await online_list(u) if u["role"] in LEAD_ROLES else []}


@app.delete("/api/presence")
async def presence_leave(u: dict = Depends(current_user)):
    await db.presence.delete_one({"userId": u["id"]})
    return {"ok": True}


@app.get("/api/changelog")
async def changelog(u: dict = Depends(current_user)):
    entries = [clean(e) async for e in db.changelog.find({})]
    entries.sort(key=lambda e: (e["date"], e.get("createdAt", ""), e["id"]), reverse=True)
    seen = set(u.get("changelogSeen") or [])
    if "changelogSeen" not in u:  # pengguna yang belum pernah melihat: cukup tampilkan yang terbaru
        unseen = [e["id"] for e in entries[:1]]
    else:
        unseen = [e["id"] for e in entries if e["id"] not in seen]
    return {"entries": entries, "unseen": unseen}


@app.post("/api/changelog/seen")
async def changelog_seen(u: dict = Depends(current_user)):
    ids = [e["id"] async for e in db.changelog.find({})]
    await db.users.update_one({"id": u["id"]}, {"$set": {"changelogSeen": ids}})
    return {"ok": True}


@app.post("/api/changelog")
async def changelog_add(body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    require_roles(u, LEAD_ROLES, "Info pembaruan ditulis oleh Admin atau Creative Lead.")
    title = (body.get("title") or "").strip()
    items = [str(i).strip() for i in (body.get("items") or []) if str(i).strip()]
    if not title or not items:
        err(400, "Isi judul dan minimal satu poin pembaruan.")
    e = {"id": str(uuid.uuid4()), "date": today_wib().isoformat(), "title": title[:80], "items": [i[:200] for i in items[:8]],
         "createdAt": now_iso(), "byName": u["name"]}
    await db.changelog.insert_one(dict(e))
    return e


@app.delete("/api/changelog/{eid}")
async def changelog_delete(eid: str, u: dict = Depends(current_user)):
    require_roles(u, LEAD_ROLES, "Info pembaruan dihapus oleh Admin atau Creative Lead.")
    await db.changelog.delete_one({"id": eid})
    return {"ok": True}


# ---------------------------------------------------------------- brand kit
@app.get("/api/brand-kit")
async def brand_kit(u: dict = Depends(current_user)):
    out = [clean(x) async for x in db.brandkit.find({})]
    return sorted(out, key=lambda x: x.get("order", 0))


@app.post("/api/brand-kit")
async def brand_kit_add(body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    require_roles(u, LEAD_ROLES, "Brand Kit diubah oleh Creative Lead.")
    if not (body.get("title") or "").strip() or not body.get("category"):
        err(400, "Judul dan kategori wajib diisi.")
    it = {"id": str(uuid.uuid4()), "category": body["category"], "title": body["title"].strip(),
          "description": body.get("description", ""), "link": safe_url(body.get("link")), "meta": body.get("meta") or {},
          "order": await db.brandkit.count_documents({})}
    await db.brandkit.insert_one(dict(it))
    return it


@app.put("/api/brand-kit/{iid}")
async def brand_kit_edit(iid: str, body: Dict[str, Any] = Body(...), u: dict = Depends(current_user)):
    require_roles(u, LEAD_ROLES, "Brand Kit diubah oleh Creative Lead.")
    upd = {k: body[k] for k in ("category", "title", "description", "link", "meta", "order") if k in body}
    if "link" in upd:
        upd["link"] = safe_url(upd["link"])
    res = await db.brandkit.update_one({"id": iid}, {"$set": upd})
    if not res.matched_count:
        err(404, "Item tidak ditemukan.")
    return clean(await db.brandkit.find_one({"id": iid}))


@app.delete("/api/brand-kit/{iid}")
async def brand_kit_delete(iid: str, u: dict = Depends(current_user)):
    require_roles(u, LEAD_ROLES, "Brand Kit diubah oleh Creative Lead.")
    await db.brandkit.delete_one({"id": iid})
    return {"ok": True}


# ---------------------------------------------------------------- files
ALLOWED_IMG = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}


@app.post("/api/files")
async def upload(file: UploadFile = File(...), u: dict = Depends(current_user)):
    ext = ALLOWED_IMG.get(file.content_type or "")
    if not ext:
        err(400, "Hanya gambar JPG, PNG, WEBP, atau GIF.")
    data = await file.read()
    if len(data) > 1_500_000:
        err(400, "Gambar terlalu besar (maks. 1,5 MB setelah kompres).")
    name = f"{uuid.uuid4().hex}.{ext}"
    (UPLOAD_DIR / name).write_bytes(data)
    return {"url": f"/api/files/{name}"}


@app.get("/api/files/{name}")
async def get_file(name: str):
    if not re.fullmatch(r"[a-f0-9]{32}\.(jpg|png|webp|gif)", name):
        err(404, "Berkas tidak ditemukan.")
    p = UPLOAD_DIR / name
    if not p.exists():
        err(404, "Berkas tidak ditemukan.")
    return FileResponse(p, headers={"Cache-Control": "public, max-age=31536000, immutable"})


# ---------------------------------------------------------------- demo data
@app.post("/api/seed-demo")
async def seed_demo(u: dict = Depends(current_user)):
    require_roles(u, {"Admin"})
    if await db.requests.count_documents({}) > 0:
        err(400, "Data contoh hanya bisa diisi saat belum ada request.")
    st = await get_settings()
    people = [
        ("Agoy", "Creative", "Creative Lead", "Semua", "🎯"), ("Dina", "Creative", "Designer", "Digital", "🖌️"),
        ("Raka", "Creative", "Designer", "Cetak", "🖨️"), ("Sinta", "Marketing", "Requester", "Semua", "📣"),
        ("Budi", "Operasional", "Manager Divisi", "Semua", "🛒"), ("Tari", "Operasional", "Requester", "Semua", "🧾"),
        ("Yoga", "HR & GA", "Requester", "Semua", "🧑‍🤝‍🧑"), ("Lia", "Finance", "Requester", "Semua", "💰"),
    ]
    ids = {}
    for name, div, role, spec, emoji in people:
        ex = None
        async for x in db.users.find({}):
            if x["name"].lower() == name.lower():
                ex = x
        if ex:
            ids[name] = ex["id"]
            continue
        uid = str(uuid.uuid4())
        ids[name] = uid
        color = next((d["color"] for d in st["divisions"] if d["name"] == div), "#D7191F")
        await db.users.insert_one({
            "id": uid, "name": name, "division": div, "jobTitle": role, "role": role, "specialty": spec, "capacity": 5,
            "email": "", "pinHash": hash_pin("123456"), "avatar": {"color": color, "emoji": emoji},
            "prefs": {}, "active": True, "createdAt": now_iso(), "failed": 0, "lockedUntil": 0, "demo": True,
        })
    t = today_wib()
    samples = [
        ("Flyer Promo B1G1 Gajian", "Tari", "Flyer / Poster / Voucher", "Cetak", S_SUBMITTED, None, 6, False, 0),
        ("Poster Lowongan Crew Outlet", "Yoga", "Flyer / Poster / Voucher", "Digital", S_INCOMPLETE, None, 5, False, 0),
        ("X-Banner Opening Kios Baru", "Tari", "Banner / X-Banner / Spanduk / POSM", "Cetak", S_QUEUE, "Raka", 7, False, 0),
        ("Carousel Menu Mozza Duo", "Sinta", "Konten Feed / Story / Carousel", "Digital", S_WORK, "Dina", 3, False, 0),
        ("Voucher Diskon 10K", "Sinta", "Flyer / Poster / Voucher", "Digital", S_WORK, "Dina", 1, True, 0),
        ("Price List Gerobak Desember", "Tari", "Menu / Price List", "Cetak", S_INTERNAL, "Raka", 4, False, 0),
        ("Template Surat Resmi", "Lia", "Dokumen internal / Template surat", "Digital", S_REVIEW, "Dina", 2, False, 1),
        ("Story Hari Guru", "Sinta", "Konten Feed / Story / Carousel", "Digital", S_REVISION, "Dina", 2, False, 2),
        ("Stiker Kemasan Frozen", "Tari", "Kemasan / Label / Stiker", "Cetak", S_APPROVED, "Raka", 9, False, 1),
        ("Banner Event Car Free Day", "Sinta", "Banner / X-Banner / Spanduk / POSM", "Cetak", S_DONE, "Raka", 1, False, 0),
    ]
    n = 0
    for title, who, typ, media, status, designer, days, urgent, rounds in samples:
        n += 1
        requester = clean(await db.users.find_one({"id": ids[who]}))
        needed = add_workdays(t, days, st)
        r = {
            "id": str(uuid.uuid4()), "code": f"CR-{datetime.now(WIB).strftime('%y%m')}-{n:03d}", "status": status,
            "title": title, "requesterId": requester["id"], "requesterName": requester["name"],
            "division": requester["division"], "type": typ, "media": media, "brand": "Cimol Bojot AA", "outlet": "",
            "neededDate": needed.isoformat(), "purpose": "Promo dan informasi ke pelanggan",
            "objective": "Memberitahukan audiens tentang " + title, "audience": "Pelanggan outlet dan pengikut media sosial",
            "references": ["https://drive.google.com/"], "copy": {"headline": title.upper(), "subHeadline": "Khusus minggu ini", "body": "", "terms": "S&K berlaku"},
            "copyFinal": True, "copyApprovedBy": "Budi", "copywriter": "", "assetLink": "", "useBrandAssets": True,
            "outputs": [{"name": "Utama", "size": "1080×1350", "unit": "px", "orientation": "Portrait", "fileFormat": "png", "fileLink": "", "fileName": "", "done": False}],
            "notes": "", "isUrgent": urgent, "urgentReason": "Promo mendadak dari mitra" if urgent else "",
            "revisionRound": rounds, "revisionNotes": [], "previewUrls": [], "reactions": {},
            "briefCheck": {"returnedCount": 1 if status == S_INCOMPLETE else 0, "missing": ["Copywriting final"] if status == S_INCOMPLETE else [], "note": "Teks S&K belum ada." if status == S_INCOMPLETE else ""},
            "minutesWithRequester": 0, "showInGallery": True, "isPick": False, "log": [], "stamps": {},
            "createdAt": now_iso(), "updatedAt": now_iso(), "submittedAt": now_iso(), "statusSince": now_iso(), "demo": True,
        }
        if designer:
            r.update({"designerId": ids[designer], "designerName": designer, "priority": "Urgent" if urgent else "Normal",
                      "acceptedAt": now_iso(), "deadlineFinal": needed.isoformat(), "deadlineDraft": t.isoformat()})
        if status == S_DONE:
            r.update({"finishedAt": now_iso(), "driveFolderLink": "https://drive.google.com/", "thumbnailUrl": "",
                      "acceptedAt": (datetime.now(timezone.utc) - timedelta(days=4)).isoformat()})
        r["log"].append({"at": now_iso(), "by": u["id"], "byName": u["name"], "action": "Data contoh dibuat", "from": None, "to": status, "note": ""})
        await db.requests.insert_one(r)
    return {"ok": True, "users": len(people), "requests": len(samples), "pin": "123456"}


# ---------------------------------------------------------------- Report Direksi
# Bahan meeting direksi per bulan + API bentuk standar untuk report.crkgroup.app. Tidak ada rumus baru: semua angka dari
# dashboard() (endpoint /api/dashboard) dan flags() yang dipakai halaman Dashboard dan Antrean.
REPORT_HUB_API_KEY = os.environ.get("REPORT_HUB_API_KEY", "")
DIREKSI_NOTE_FIELDS = ("highlights", "issues", "decisions")


def _dk_month(m: Optional[str]) -> str:
    m = m or today_wib().strftime("%Y-%m")
    try:
        y, mo = m.split("-")
        if len(m) != 7 or not (2020 <= int(y) <= 2100 and 1 <= int(mo) <= 12):
            raise ValueError
    except ValueError:
        err(422, "Format bulan harus YYYY-MM.")
    return m


def _dk_range(m: str):
    y, mo = int(m[:4]), int(m[5:])
    first = date(y, mo, 1)
    return first, date(y + (mo == 12), mo % 12 + 1, 1) - timedelta(days=1)


async def direksi_build(month: str, u: dict) -> dict:
    st = await get_settings()
    t = today_wib()
    is_current = month == t.strftime("%Y-%m")
    first, last = _dk_range(month)
    to = min(last, t) if is_current else last
    pfirst, plast = _dk_range((first - timedelta(days=1)).strftime("%Y-%m"))
    cur = await dashboard(first.isoformat(), to.isoformat(), None, u)
    prev = await dashboard(pfirst.isoformat(), plast.isoformat(), None, u)
    k, pk = cur["totals"], prev["totals"]
    # posisi saat ini (semua request, tidak hanya yang masuk bulan ini): aktif dan lewat deadline
    open_now = overdue_now = waiting_requester = None
    overdue_rows = []
    if is_current:
        open_now = overdue_now = waiting_requester = 0
        async for r in db.requests.find({"status": {"$nin": [S_DRAFT, *CLOSED]}}):
            clean(r)
            open_now += 1
            waiting_requester += 1 if r["status"] in (S_REVIEW, S_INCOMPLETE) else 0
            if flags(r, st)["overdue"]:
                overdue_now += 1
                overdue_rows.append({"code": r.get("code"), "title": r.get("title"), "division": r.get("division"), "status": r["status"],
                                     "deadline": r.get("deadlineFinal") or r.get("neededDate")})

    def M(key, label, unit, better, value, prv, agg="avg", partial=False, note=None):
        return {"key": key, "label": label, "unit": unit, "agg": agg, "better": better, "value": value, "prev": prv,
                "target": None, "partial": bool(partial and is_current), "note": note}

    metrics = [
        M("total", "Request masuk", "request", "none", k["total"], pk["total"], "sum", True),
        M("selesai", "Request selesai", "request", "up", k["selesai"], pk["selesai"], "sum", True, "Dari request yang masuk di periode ini"),
        M("onTimePct", "Selesai tepat waktu", "%", "up", k["onTimePct"], pk["onTimePct"]),
        M("avgDays", "Rata-rata lama pengerjaan", "hari kerja", "down", k["avgDays"], pk["avgDays"], note="Dari brief diterima sampai selesai"),
        M("avgRevisi", "Rata-rata putaran revisi", "putaran", "down", k["avgRevisi"], pk["avgRevisi"]),
        M("urgentPct", "Request urgent", "%", "down", k["urgentPct"], pk["urgentPct"]),
        M("returnedPct", "Brief dikembalikan", "%", "down", k["returnedPct"], pk["returnedPct"]),
        M("openNow", "Request masih berjalan", "request", "none", open_now, None, "last"),
        M("overdueNow", "Lewat deadline", "request", "down", overdue_now, None, "last"),
        M("waitingRequester", "Menunggu pengaju", "request", "down", waiting_requester, None, "last", note="Review pengaju atau brief perlu dilengkapi"),
    ]
    att = []
    for r in sorted(overdue_rows, key=lambda x: x["deadline"] or "")[:15]:
        att.append({"level": "bad", "title": f"{r['code'] or ''} {r['title'] or ''}".strip(),
                    "detail": f"{r['division']}: lewat deadline {r['deadline']}, status {r['status']}."})
    if k["onTimePct"] is not None and k["onTimePct"] < 80:
        att.append({"level": "warn", "title": f"Tepat waktu {k['onTimePct']}%", "detail": f"Di bawah 80% dari {k['selesai']} request yang selesai."})
    if k["urgentPct"] is not None and k["urgentPct"] > 20:
        att.append({"level": "warn", "title": f"Request urgent {k['urgentPct']}%", "detail": "Lebih dari 20% request masuk berstatus urgent; cek divisi pengaju di slide Per Divisi."})
    if k["returnedPct"] is not None and k["returnedPct"] > 30:
        att.append({"level": "warn", "title": f"Brief dikembalikan {k['returnedPct']}%", "detail": "Lebih dari 30% brief belum lengkap saat diajukan."})
    for x in cur["perDesigner"]:
        if x["capacity"] and x["active"] > x["capacity"]:
            att.append({"level": "warn", "title": f"{x['name']} di atas kapasitas", "detail": f"{x['active']} request aktif, kapasitas {x['capacity']}."})
    n = await db.direksi_notes.find_one({"month": month}) or {}
    return {"app": "creative", "month": month, "prevMonth": pfirst.strftime("%Y-%m"), "isCurrent": is_current, "today": t.isoformat(),
            "period": {"from": first.isoformat(), "to": to.isoformat(), "running": is_current},
            "prev": {"from": pfirst.isoformat(), "to": plast.isoformat()},
            "metrics": metrics, "attention": att, "overdueCount": len(overdue_rows),
            "perDivision": [{x: d.get(x) for x in ("division", "total", "selesai", "onTimePct", "avgDays", "avgRevisi", "urgentPct", "returnedPct")} for d in cur["perDivision"]],
            "perType": cur["perType"], "perDesigner": cur["perDesigner"], "weekly": cur["weekly"],
            "notes": {**{f: n.get(f, "") for f in DIREKSI_NOTE_FIELDS}, "updatedAt": n.get("updatedAt"), "updatedBy": n.get("updatedBy")}}


@app.get("/api/direksi/report")
async def direksi_report(month: Optional[str] = None, u: dict = Depends(current_user)):
    require_roles(u, LEAD_ROLES, "Report Direksi hanya untuk Creative Lead dan Admin.")
    return {**await direksi_build(_dk_month(month), u), "canEdit": True}


@app.put("/api/direksi/notes")
async def direksi_notes(body: Dict[str, Any] = Body(...), month: Optional[str] = None, u: dict = Depends(current_user)):
    require_roles(u, LEAD_ROLES, "Report Direksi hanya untuk Creative Lead dan Admin.")
    month = _dk_month(month)
    old = await db.direksi_notes.find_one({"month": month}) or {}
    data = {}
    for f in DIREKSI_NOTE_FIELDS:
        v = body.get(f, old.get(f, ""))
        if not isinstance(v, str) or len(v) > 4000:
            err(422, "Catatan maksimal 4.000 karakter per kolom.")
        data[f] = v.strip()
    meta = {"updatedAt": now_iso(), "updatedBy": u["name"]}
    await db.direksi_notes.update_one({"month": month}, {"$set": {"month": month, **data, **meta}}, upsert=True)
    return {**data, **meta}


@app.get("/api/public-metrics/direksi")
async def public_direksi(month: Optional[str] = None, to: Optional[str] = None, x_api_key: Optional[str] = Header(None)):
    """Bentuk standar semua app crkgroup.app. Kunci: env REPORT_HUB_API_KEY (tanpa kunci, endpoint tertutup)."""
    if not REPORT_HUB_API_KEY or not x_api_key or not hmac.compare_digest(x_api_key, REPORT_HUB_API_KEY):
        err(401, "API key tidak valid.")
    r = await direksi_build(_dk_month(month or (to or "")[:7] or None), {"id": "report-hub", "name": "Report Hub", "role": "Admin"})
    return {"app": "creative", "granularity": "month", "period": r["period"], "prev": r["prev"], "metrics": r["metrics"],
            "attention": r["attention"], "notes": r["notes"], "asOf": now_iso()}


# ---------------------------------------------------------------- frontend (React build)
if DIST.exists():
    @app.get("/{path:path}")
    async def spa(path: str):
        if path.startswith("api/"):
            err(404, "Endpoint tidak ditemukan.")
        f = (DIST / path).resolve()
        if path and f.is_file() and str(f).startswith(str(DIST.resolve())):
            cache = "public, max-age=31536000, immutable" if "/assets/" in str(f) else "no-cache"
            return FileResponse(f, headers={"Cache-Control": cache})
        return FileResponse(DIST / "index.html", headers={"Cache-Control": "no-cache"})
