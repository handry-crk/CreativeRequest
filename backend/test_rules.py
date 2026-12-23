"""Uji aturan server. Jalankan server dulu (USE_MOCK_DB=true), lalu:
    python test_rules.py http://localhost:8000
"""
import json
import sys
import urllib.error
import urllib.request
from datetime import date, timedelta

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"
ADMIN_PIN = sys.argv[2] if len(sys.argv) > 2 else "123456"
ok = fail = 0


def call(method, path, body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or "null")
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or "null")


def check(name, cond, info=""):
    global ok, fail
    if cond:
        ok += 1
        print("  OK  ", name)
    else:
        fail += 1
        print("  GAGAL", name, info)


def msg(res):
    return (res[1] or {}).get("detail", {}).get("message", "") if isinstance(res[1], dict) else ""


PENDING = {}


def reg(name, division):
    """Daftar -> harus menunggu -> disetujui Admin -> masuk."""
    s, d = call("POST", "/api/auth/register", {"name": name, "division": division, "pin": "111111", "email": name.lower().replace(" ", ".") + "@citarasakuliner.com"})
    assert s == 200 and d.get("pending") and "token" not in d, d
    uid = [x for x in call("GET", "/api/users", None, admin)[1] if x["name"] == name][0]["id"]
    PENDING[name] = call("POST", "/api/auth/login", {"userId": uid, "pin": "111111"})[0]
    assert call("PUT", f"/api/users/{uid}", {"approved": True}, admin)[0] == 200
    s, d = call("POST", "/api/auth/login", {"userId": uid, "pin": "111111"})
    assert s == 200, d
    return d["token"], uid


def workday_plus(n):
    d = date.today()
    while n > 0:
        d += timedelta(days=1)
        if d.isoweekday() < 6:
            n -= 1
    return d.isoformat()


BRIEF = {
    "title": "Promo B1G1", "type": "Flyer / Poster / Voucher", "media": "Digital", "neededDate": workday_plus(5),
    "purpose": "Promo flyer", "objective": "Memberitahukan audiens promo B1G1", "audience": "Pelanggan outlet",
    "references": ["https://contoh.id/ref"], "copy": {"headline": "BELI 1 GRATIS 1"}, "copyFinal": True,
    "copyApprovedBy": "Budi", "useBrandAssets": True,
    "outputs": [{"name": "Feed", "size": "1080x1350", "unit": "px", "fileFormat": "png"}],
}

s0, adm = call("POST", "/api/auth/login", {"login": "admin", "pin": ADMIN_PIN})
assert s0 == 200, adm
names = call("GET", "/api/auth/names", None, adm["token"])[1]
admin_id = [n for n in names if n["name"] == "Admin"][0]["id"]
admin = call("POST", "/api/auth/login", {"userId": admin_id, "pin": ADMIN_PIN})[1]["token"]

tari, tari_id = reg("Tari T", "Operasional")
budi, budi_id = reg("Budi T", "Operasional")
lia, lia_id = reg("Lia T", "Finance")
agoy, agoy_id = reg("Agoy T", "Creative")
dina, dina_id = reg("Dina T", "Creative")
raka, raka_id = reg("Raka T", "Creative")
call("PUT", f"/api/users/{budi_id}", {"role": "Manager Divisi"}, admin)
call("PUT", f"/api/users/{agoy_id}", {"role": "Creative Lead"}, admin)
call("PUT", f"/api/users/{dina_id}", {"role": "Designer", "specialty": "Digital", "capacity": 1}, admin)
call("PUT", f"/api/users/{raka_id}", {"role": "Designer", "specialty": "Cetak"}, admin)

CHECKED = call("GET", "/api/settings")[1]["briefCheckItems"]

print("Pendaftaran & hak akses")
check("Akun baru tidak bisa masuk sebelum disetujui Admin", PENDING["Tari T"] == 403, PENDING)
R = {"division": "Finance", "pin": "111111"}
check("Daftar tanpa email ditolak", call("POST", "/api/auth/register", {**R, "name": "Tanpa Email"})[0] == 400)
check("Daftar dengan email Gmail ditolak", call("POST", "/api/auth/register", {**R, "name": "Orang Luar", "email": "orang@gmail.com"})[0] == 400)
check("Domain mirip (citarasakuliner.com.evil.id) ditolak", call("POST", "/api/auth/register", {**R, "name": "Mirip", "email": "a@citarasakuliner.com.evil.id"})[0] == 400)
check("Email yang sudah terdaftar ditolak", call("POST", "/api/auth/register", {**R, "name": "Kembar", "email": "Tari.T@CitarasaKuliner.com"})[0] == 400)
s, d = call("POST", "/api/auth/register", {**R, "name": "Belum Disetujui", "email": "belum@citarasakuliner.com"})
check("Email @citarasakuliner.com diterima dan menunggu persetujuan", s == 200 and d.get("pending"), d)
check("Nama yang belum disetujui tidak muncul di daftar masuk", not any(n["name"] == "Belum Disetujui" for n in call("GET", "/api/auth/names", None, admin)[1]))
pend_id = [x for x in call("GET", "/api/users", None, admin)[1] if x["name"] == "Belum Disetujui"][0]["id"]
check("Creative Lead tidak bisa menyetujui pendaftaran", call("PUT", f"/api/users/{pend_id}", {"approved": True}, agoy)[0] == 403)
check("Creative Lead tidak melihat pendaftaran tertunda", not any(x["name"] == "Belum Disetujui" for x in call("GET", "/api/users", None, agoy)[1]))
check("Admin menolak pendaftaran", call("DELETE", f"/api/users/{pend_id}", None, admin)[0] == 200)
check("Creative Lead tidak bisa reset PIN Admin", call("PUT", f"/api/users/{admin_id}", {"newPin": "999999"}, agoy)[0] == 403)
check("Creative Lead tidak bisa menurunkan Admin", call("PUT", f"/api/users/{admin_id}", {"role": "Requester"}, agoy)[0] == 403)
check("Admin terakhir tidak bisa diturunkan", call("PUT", f"/api/users/{admin_id}", {"role": "Requester"}, admin)[0] == 400)
check("Admin terakhir tidak bisa dinonaktifkan", call("PUT", f"/api/users/{admin_id}", {"active": False}, admin)[0] == 400)

print("Tautan & tanggal")
res = call("POST", "/api/requests", {**BRIEF, "references": ["javascript:alert(1)"]}, tari)
check("Referensi javascript: ditolak", res[0] == 400, res)
res = call("POST", "/api/requests", {**BRIEF, "assetLink": "data:text/html,x"}, tari)
check("Tautan aset data: ditolak", res[0] == 400, res)
sunday = date.today() + timedelta(days=(7 - date.today().isoweekday()) % 7 + 14)
s, x = call("POST", "/api/requests", {**BRIEF, "title": "Minggu", "neededDate": sunday.isoformat()}, tari)
res = call("POST", f"/api/requests/{x['id']}/submit", None, tari)
check("Tanggal dibutuhkan hari Minggu ditolak", res[0] == 400, res)
call("DELETE", f"/api/requests/{x['id']}", None, tari)
s, x = call("POST", "/api/requests", {**BRIEF, "title": "Hari ini", "type": "Lainnya", "neededDate": (date.today() if date.today().isoweekday() < 6 else date.today() + timedelta(days=3)).isoformat()}, tari)
if date.today().isoweekday() < 6:
    s, x = call("POST", f"/api/requests/{x['id']}/submit", None, tari)
    check("Brief belum diterima yang butuh hari ini ditandai mendekati deadline", x.get("atRisk") is True and x.get("daysLeft") == 0, x)
    call("POST", f"/api/requests/{x['id']}/cancel", {}, tari)

print("Pengajuan")
s, r = call("POST", "/api/requests", BRIEF, tari)
rid = r["id"]
s, r = call("POST", f"/api/requests/{rid}/submit", None, tari)
check("Flyer 5 hari kerja -> Diajukan", s == 200 and r["status"] == "Diajukan", r)
check("Kode CR-YYMM-NNN", r.get("code", "")[:3] == "CR-" and len(r["code"]) == 11, r.get("code"))
CODE1 = r["code"]

s, r2 = call("POST", "/api/requests", {**BRIEF, "copyFinal": False, "references": [], "outputs": []}, tari)
res = call("POST", f"/api/requests/{r2['id']}/submit", None, tari)
check("Brief tidak lengkap ditolak dengan daftar", res[0] == 400 and len(res[1]["detail"]["missing"]) == 3, res)

print("Urgent")
s, u = call("POST", "/api/requests", {**BRIEF, "title": "Dadakan", "neededDate": workday_plus(1)}, tari)
uid = u["id"]
res = call("POST", f"/api/requests/{uid}/submit", None, tari)
check("Urgent tanpa alasan ditolak", res[0] == 400 and "dadakan" in msg(res).lower(), res)
call("PUT", f"/api/requests/{uid}", {"urgentReason": "Promo mitra mendadak"}, tari)
s, u = call("POST", f"/api/requests/{uid}/submit", None, tari)
check("Urgent -> Menunggu Persetujuan Urgent", u.get("status") == "Menunggu Persetujuan Urgent", u)
res = call("POST", f"/api/requests/{uid}/check-brief", {"decision": "terima", "checked": CHECKED, "priority": "Urgent", "designerId": raka_id}, agoy)
check("Cek brief sebelum persetujuan urgent ditolak", res[0] == 400, res)
res = call("POST", f"/api/requests/{uid}/approve-urgent", {}, lia)
check("Divisi lain tidak bisa menyetujui urgent", res[0] == 403, res)
s, u = call("POST", f"/api/requests/{uid}/approve-urgent", {}, budi)
check("Manager setuju, masih menunggu Lead", u.get("status") == "Menunggu Persetujuan Urgent", u)
s, u = call("POST", f"/api/requests/{uid}/approve-urgent", {}, agoy)
check("Lead setuju -> Diajukan", u.get("status") == "Diajukan" and u["isUrgent"], u)

print("Admin sebagai Manager")
pur, pur_id = reg("Rudi T", "Purchasing")
s, x = call("POST", "/api/requests", {**BRIEF, "title": "Urgent Admin", "neededDate": workday_plus(1), "urgentReason": "Mitra mendadak"}, pur)
s, x = call("POST", f"/api/requests/{x['id']}/submit", None, pur)
check("Request urgent Purchasing (tanpa Manager Purchasing) menunggu persetujuan", x.get("status") == "Menunggu Persetujuan Urgent", x.get("status"))
an = call("GET", "/api/notifications", None, admin)[1]
check("Admin dapat kabar persetujuan urgent", any(n["kind"] == "urgent" and n["requestId"] == x["id"] for n in an["items"]), [n["kind"] for n in an["items"]])
ap_list = call("GET", "/api/approvals", None, admin)[1]
check("Daftar persetujuan Admin memuat request itu (sisi Manager dan Lead)", any(a["id"] == x["id"] and a["sides"] == ["manager", "lead"] for a in ap_list), ap_list)
check("Requester tidak punya daftar persetujuan", call("GET", "/api/approvals", None, tari)[1] == [])
check("Manager divisi lain tidak bisa menyetujui", call("POST", f"/api/requests/{x['id']}/approve-urgent", {}, budi)[0] == 403)
s, y = call("POST", f"/api/requests/{x['id']}/approve-urgent", {}, admin)
check("Admin satu klik = persetujuan sisi Manager", y["urgentApproval"].get("managerRole") == "Admin" and not y["urgentApproval"].get("leadAt") and y["status"] == "Menunggu Persetujuan Urgent", y.get("urgentApproval"))
check("Admin tidak bisa menyetujui sisi Manager dua kali", call("POST", f"/api/requests/{x['id']}/approve-urgent", {"as": "manager"}, admin)[0] == 400)
s, y = call("POST", f"/api/requests/{x['id']}/approve-urgent", {}, agoy)
check("Lalu Creative Lead setuju -> Diajukan", y.get("status") == "Diajukan", y.get("status"))
check("Daftar persetujuan kosong setelah lengkap", not any(a["id"] == x["id"] for a in call("GET", "/api/approvals", None, admin)[1]))
call("POST", f"/api/requests/{x['id']}/cancel", {}, agoy)

print("Cek brief")
res = call("POST", f"/api/requests/{rid}/check-brief", {"decision": "kembalikan", "note": "kurang"}, agoy)
check("Kembalikan tanpa centang ditolak", res[0] == 400, res)
res = call("POST", f"/api/requests/{rid}/check-brief", {"decision": "terima", "checked": CHECKED, "priority": "Normal"}, tari)
check("Requester tidak bisa cek brief", res[0] == 403, res)
s, r = call("POST", f"/api/requests/{rid}/check-brief", {"decision": "kembalikan", "missing": ["Copywriting final"], "note": "S&K belum ada"}, agoy)
check("Kembalikan -> Perlu Dilengkapi", r.get("status") == "Perlu Dilengkapi" and not r.get("deadlineFinal"), r)
call("PUT", f"/api/requests/{rid}", {"copy": {"headline": "BELI 1 GRATIS 1", "terms": "S&K berlaku"}}, tari)
s, r = call("POST", f"/api/requests/{rid}/submit", None, tari)
check("Ajukan ulang -> Diajukan, kode tetap", r.get("status") == "Diajukan" and r["code"] == CODE1, r)
res = call("POST", f"/api/requests/{rid}/check-brief", {"decision": "terima", "checked": CHECKED, "priority": "Normal"}, agoy)
check("Terima tanpa desainer ditolak", res[0] == 400, res)
res = call("POST", f"/api/requests/{rid}/check-brief", {"decision": "terima", "checked": CHECKED[:-1], "priority": "Normal", "designerId": dina_id}, agoy)
check("Terima dengan checklist kurang 1 ditolak", res[0] == 400 and len(res[1]["detail"]["missing"]) == 1, res)
s, r = call("POST", f"/api/requests/{rid}/check-brief", {"decision": "terima", "checked": CHECKED, "priority": "Normal", "designerId": dina_id}, agoy)
check("Terima -> Antre dengan deadline", r.get("status") == "Antre" and r.get("deadlineDraft") and r.get("deadlineFinal") == BRIEF["neededDate"], r)
res = call("POST", f"/api/requests/{uid}/check-brief", {"decision": "terima", "checked": CHECKED, "priority": "Urgent", "designerId": dina_id}, agoy)
check("Desainer penuh -> peringatan 409", res[0] == 409 and res[1]["detail"].get("needsConfirm"), res)
s, u = call("POST", f"/api/requests/{uid}/check-brief", {"decision": "terima", "checked": CHECKED, "priority": "Urgent", "designerId": dina_id, "confirm": True}, agoy)
check("Dengan confirm tetap bisa", u.get("status") == "Antre", u)

print("Akses")
res = call("GET", f"/api/requests/{rid}", None, lia)
check("Finance tidak bisa buka brief Operasional", res[0] == 403, res)
q = call("GET", "/api/queue", None, admin)[1]
check("Antrean publik menampilkan ringkasan", any(c["id"] == rid for c in q["cards"]) and "purpose" not in q["cards"][0], q["cards"][:1])
res = call("PUT", f"/api/requests/{rid}", {"purpose": "ubah"}, tari)
check("Brief terkunci setelah diterima", res[0] == 400, res)

print("Produksi")
res = call("POST", f"/api/requests/{rid}/move", {"to": "Selesai"}, dina)
check("Drag ke status tidak sah ditolak", res[0] == 400, res)
res = call("POST", f"/api/requests/{rid}/move", {"to": "Dikerjakan"}, raka)
check("Desainer lain tidak bisa memulai", res[0] == 403, res)
s, r = call("POST", f"/api/requests/{rid}/move", {"to": "Dikerjakan"}, dina)
check("Antre -> Dikerjakan lewat drag", r.get("status") == "Dikerjakan", r)
res = call("POST", f"/api/requests/{rid}/to-internal-review", {}, dina)
check("Kirim hasil tanpa pratinjau ditolak", res[0] == 400, res)
s, r = call("POST", f"/api/requests/{rid}/to-internal-review", {"previewUrl": "https://contoh.id/v1.png"}, dina)
check("-> Review Internal", r.get("status") == "Review Internal", r)
ITEMS = {i: True for i in call("GET", "/api/settings")[1]["internalReviewItems"]}
res = call("POST", f"/api/requests/{rid}/internal-review", {"items": ITEMS}, dina)
check("Reviewer = pembuat ditolak", res[0] == 400, res)
part = dict(ITEMS)
part[list(part)[0]] = False
res = call("POST", f"/api/requests/{rid}/internal-review", {"items": part}, agoy)
check("Checklist kurang 1 ditolak", res[0] == 400, res)
s, r = call("POST", f"/api/requests/{rid}/internal-review", {"items": ITEMS}, agoy)
check("-> Review Requester", r.get("status") == "Review Requester", r)

print("Notifikasi")
s, n = call("GET", "/api/notifications", None, tari)
check("Pengaju dapat kabar: hasil siap direview", n["items"][0]["kind"] == "hasil-siap" and n["items"][0]["requestId"] == rid, n["items"][:1])
tk = [x["kind"] for x in n["items"]]
check("Pengaju dapat kabar brief dikembalikan dan brief diterima", "brief-dikembalikan" in tk and "brief-diterima" in tk, tk)
dk = [x["kind"] for x in call("GET", "/api/notifications", None, dina)[1]["items"]]
check("Desainer dapat kabar ditugaskan (2 request), bukan kabar milik pengaju", dk.count("ditugaskan") == 2 and "hasil-siap" not in dk, dk)
ak = [x["kind"] for x in call("GET", "/api/notifications", None, agoy)[1]["items"]]
check("Creative Lead dapat kabar brief baru, urgent, dan review internal", "brief-baru" in ak and "urgent" in ak and "review-internal" in ak, ak)
bk = [x["kind"] for x in call("GET", "/api/notifications", None, budi)[1]["items"]]
check("Manager divisi dapat kabar persetujuan urgent", bk == ["urgent"], bk)
check("Divisi lain tidak dapat kabar apa pun", call("GET", "/api/notifications", None, lia)[1]["items"] == [])
check("Pelaku tidak mengabari dirinya sendiri", "hasil-siap" not in ak and all(x["byName"] != "Agoy T" for x in call("GET", "/api/notifications", None, agoy)[1]["items"]))
call("POST", "/api/notifications/read", {}, tari)
s, n = call("GET", "/api/notifications", None, tari)
call("POST", "/api/notifications/read", {}, dina)
check("Notifikasi tanpa login ditolak", call("GET", "/api/notifications")[0] == 401)
check("Tandai sudah dibaca", n["unread"] == 0, n)
check("Tidak bisa menandai milik orang lain", call("POST", "/api/notifications/read", {"ids": [n["items"][0]["id"]]}, lia)[1]["unread"] == 0 and call("GET", "/api/notifications", None, tari)[1]["items"][0]["read"] is True)

print("Revisi")
res = call("POST", f"/api/requests/{rid}/request-revision", {"text": ""}, tari)
check("Revisi tanpa catatan ditolak", res[0] == 400, res)
res = call("POST", f"/api/requests/{rid}/request-revision", {"text": "x"}, lia)
check("Divisi lain tidak bisa minta revisi", res[0] == 403, res)
for rnd in (1, 2):
    s, r = call("POST", f"/api/requests/{rid}/request-revision", {"text": f"Revisi {rnd}"}, tari)
    check(f"Revisi ronde {rnd}", r.get("status") == "Revisi" and r["revisionRound"] == rnd, r)
    call("POST", f"/api/requests/{rid}/to-internal-review", {"previewUrl": f"https://contoh.id/v{rnd + 1}.png"}, dina)
    call("POST", f"/api/requests/{rid}/internal-review", {"items": ITEMS}, agoy)
s, n = call("GET", "/api/notifications", None, tari)
kinds = [x["kind"] for x in n["items"]]
check("Pengaju dapat kabar tiap revisi selesai dikerjakan (2 kali)", kinds.count("revisi-selesai") == 2 and n["unread"] == 2 and "Revisi ke-2" in n["items"][0]["title"], kinds)
dn = call("GET", "/api/notifications", None, dina)[1]
check("Desainer dapat kabar tiap pengaju minta revisi (2 kali)", [x["kind"] for x in dn["items"]].count("revisi-diminta") == 2 and dn["unread"] == 2, dn["unread"])

print("Pengingat otomatis")
future = date.today()
for _ in range(3):
    future += timedelta(days=1)
    while future.isoweekday() >= 6:
        future += timedelta(days=1)
check("Pengingat hanya bisa dijalankan Admin", call("POST", "/api/jobs/reminders/run", {}, agoy)[0] == 403)
s, x = call("POST", "/api/jobs/reminders/run", {}, admin)
check("Hari ini: hanya pengingat deadline untuk request urgent yang jatuh tempo hari kerja berikutnya", s == 200 and x["sent"]["deadline"] == 1 and sum(x["sent"].values()) == 1, x)
s, x = call("POST", "/api/jobs/reminders/run", {"asOf": future.isoformat()}, admin)
check("3 hari kerja kemudian: pengaju diingatkan review hasil", x["sent"]["review"] == 1, x)
n = call("GET", "/api/notifications", None, tari)[1]
check("Pengingat muncul di lonceng pengaju", n["items"][0]["kind"] == "pengingat" and "menunggu review" in n["items"][0]["title"], n["items"][:1])
s, x = call("POST", "/api/jobs/reminders/run", {"asOf": future.isoformat()}, admin)
check("Di hari yang sama tidak diingatkan dua kali", sum(x["sent"].values()) == 0, x)
sun = future
while sun.isoweekday() != 7:
    sun += timedelta(days=1)
s, x = call("POST", "/api/jobs/reminders/run", {"asOf": sun.isoformat()}, admin)
check("Hari Minggu tidak ada pengingat", sum(x["sent"].values()) == 0, x)

res = call("POST", f"/api/requests/{rid}/request-revision", {"text": "Revisi 3"}, tari)
check("Revisi ke-3 ditolak", res[0] == 400 and "Nyawa revisi habis" in msg(res), res)

print("Batal, ganti desainer, pengingat deadline")
def fresh(title, **kw):
    s, x = call("POST", "/api/requests", {**BRIEF, "title": title, **kw}, tari)
    s, x = call("POST", f"/api/requests/{x['id']}/submit", None, tari)
    return x["id"]
def titles(tok):
    return [n["title"] for n in call("GET", "/api/notifications", None, tok)[1]["items"] if not n["read"]]
for tk in (tari, dina, raka, agoy, budi, admin):
    call("POST", "/api/notifications/read", {}, tk)
c1 = fresh("Batal Uji")
call("POST", f"/api/requests/{c1}/check-brief", {"decision": "terima", "checked": CHECKED, "priority": "Normal", "designerId": raka_id}, agoy)
call("POST", f"/api/requests/{c1}/start", None, raka)
call("POST", "/api/notifications/read", {}, tari); call("POST", "/api/notifications/read", {}, raka)
check("Requester tidak bisa mengganti desainer", call("POST", f"/api/requests/{c1}/reassign", {"designerId": dina_id}, tari)[0] == 403)
check("Ganti ke desainer yang sama ditolak", call("POST", f"/api/requests/{c1}/reassign", {"designerId": raka_id}, agoy)[0] == 400)
check("Ganti ke bukan desainer ditolak", call("POST", f"/api/requests/{c1}/reassign", {"designerId": tari_id}, agoy)[0] == 400)
res = call("POST", f"/api/requests/{c1}/reassign", {"designerId": dina_id}, agoy)
check("Ganti ke desainer penuh -> peringatan 409", res[0] == 409 and res[1]["detail"].get("needsConfirm"), res)
s, x = call("POST", f"/api/requests/{c1}/reassign", {"designerId": dina_id, "confirm": True, "note": "Raka cuti"}, agoy)
check("Desainer diganti, status tetap", s == 200 and x["designerName"] == "Dina T" and x["status"] == "Dikerjakan" and x["log"][-1]["action"] == "Desainer diganti", x.get("designerName"))
check("Desainer baru, lama, dan pengaju dikabari", titles(dina) == ["Request dialihkan ke kamu"] and titles(raka) == ["Request dialihkan ke desainer lain"] and titles(tari) == ["Desainer diganti"], (titles(dina), titles(raka), titles(tari)))
check("Desainer lama tidak bisa lagi mengirim hasil", call("POST", f"/api/requests/{c1}/to-internal-review", {"previewUrl": "https://x.id/a.png"}, raka)[0] == 403)
check("Desainer yang memegang request tidak bisa dinonaktifkan", call("PUT", f"/api/users/{dina_id}", {"active": False}, admin)[0] == 400)
check("Desainer yang memegang request tidak bisa dijadikan Requester", call("PUT", f"/api/users/{dina_id}", {"role": "Requester"}, admin)[0] == 400)
for tk in (tari, dina, raka):
    call("POST", "/api/notifications/read", {}, tk)
s, x = call("POST", "/api/jobs/reminders/run", {"asOf": BRIEF["neededDate"]}, admin)
check("Hari deadline: desainer diingatkan (2 request digabung)", x["sent"]["deadline"] == 2 and titles(dina) == ["2 request perlu perhatian"], (x, titles(dina)))
s, x = call("POST", "/api/jobs/reminders/run", {"asOf": BRIEF["neededDate"]}, admin)
check("Pengingat deadline tidak dobel di hari yang sama", x["sent"]["deadline"] == 0, x)
call("POST", "/api/notifications/read", {}, dina); call("POST", "/api/notifications/read", {}, tari)
s, x = call("POST", f"/api/requests/{c1}/cancel", {"note": "Promo ditunda"}, agoy)
check("Lead membatalkan: pengaju dan desainer dikabari dengan alasan", titles(tari) == ["Request dibatalkan"] and titles(dina) == ["Request dibatalkan, tidak perlu dilanjutkan"] and "Promo ditunda" in call("GET", "/api/notifications", None, dina)[1]["items"][0]["body"], (titles(tari), titles(dina)))
check("Request batal tidak bisa diganti desainernya", call("POST", f"/api/requests/{c1}/reassign", {"designerId": raka_id}, agoy)[0] == 400)
c2 = fresh("Batal Pengaju")
call("POST", f"/api/requests/{c2}/check-brief", {"decision": "terima", "checked": CHECKED, "priority": "Normal", "designerId": raka_id}, agoy)
call("POST", "/api/notifications/read", {}, raka); call("POST", "/api/notifications/read", {}, tari)
call("POST", f"/api/requests/{c2}/cancel", {}, tari)
check("Pengaju membatalkan saat Antre: desainer dikabari, pengaju tidak", titles(raka) == ["Request dibatalkan, tidak perlu dilanjutkan"] and titles(tari) == [], (titles(raka), titles(tari)))
c3 = fresh("Urgent Lama", neededDate=workday_plus(1), urgentReason="x")
for tk in (budi, agoy, admin):
    call("POST", "/api/notifications/read", {}, tk)
s, x = call("POST", "/api/jobs/reminders/run", {"asOf": workday_plus(1)}, admin)
check("Urgent belum disetujui: Manager, Admin, dan Lead diingatkan", x["sent"]["urgent"] == 1 and all("Request urgent masih menunggu persetujuan kamu" in titles(tk) for tk in (budi, agoy, admin)), x)
call("POST", f"/api/requests/{c3}/approve-urgent", {}, budi)
call("POST", "/api/notifications/read", {}, budi); call("POST", "/api/notifications/read", {}, agoy)
s, x = call("POST", "/api/jobs/reminders/run", {"asOf": workday_plus(2)}, admin)
check("Setelah Manager setuju: hanya Creative Lead yang diingatkan lagi", "Request urgent masih menunggu persetujuan kamu" in titles(agoy) and titles(budi) == [], (titles(agoy), titles(budi)))
call("POST", f"/api/requests/{c3}/cancel", {}, tari)
for tk in (tari, dina, raka, agoy, budi, admin):
    call("POST", "/api/notifications/read", {}, tk)

print("Serah terima")
res = call("POST", f"/api/requests/{rid}/finish", {}, dina)
check("Selesai sebelum disetujui ditolak", res[0] == 400, res)
s, r = call("POST", f"/api/requests/{rid}/approve", None, tari)
check("Pengaju setuju -> Disetujui", r.get("status") == "Disetujui", r)
s, x = call("POST", "/api/jobs/reminders/run", {}, admin)
check("Hari disetujui: desainer belum diingatkan serah terima", x["sent"].get("serah-terima", 0) == 0, x)
s, x = call("POST", "/api/jobs/reminders/run", {"asOf": workday_plus(1)}, admin)
check("1 hari kerja kemudian: desainer diingatkan serah terima", x["sent"]["serah-terima"] == 1, x)
hn = [n for n in call("GET", "/api/notifications", None, dina)[1]["items"] if n["title"] == "File final belum diserahkan"]
check("Pengingat serah terima muncul di lonceng desainer", len(hn) == 1 and hn[0]["kind"] == "pengingat" and hn[0]["requestId"] == rid, hn)
check("Pengaju tidak menerima pengingat serah terima", not any(n["title"] == "File final belum diserahkan" for n in call("GET", "/api/notifications", None, tari)[1]["items"]))
s, x = call("POST", "/api/jobs/reminders/run", {"asOf": workday_plus(1)}, admin)
check("Pengingat serah terima tidak dobel di hari yang sama", x["sent"]["serah-terima"] == 0, x)
sugg = r["suggestedNames"][0]
check("Saran nama file DDMMYY_OPS_PromoB1G1_Final.png", sugg == date.today().strftime("%d%m%y") + "_OPS_PromoB1G1_Final.png", sugg)
res = call("POST", f"/api/requests/{rid}/finish", {"driveFolderLink": "https://drive", "thumbnailUrl": "https://contoh.id/t.png", "outputs": [{"fileLink": "", "fileName": ""}]}, dina)
check("Output tanpa tautan ditolak", res[0] == 400, res)
res = call("POST", f"/api/requests/{rid}/finish", {"driveFolderLink": "https://drive", "outputs": [{"fileLink": "https://f", "fileName": sugg}]}, dina)
check("Tanpa thumbnail ditolak", res[0] == 400, res)
s, r = call("POST", f"/api/requests/{rid}/finish", {"driveFolderLink": "https://drive", "thumbnailUrl": "https://contoh.id/t.png", "outputs": [{"fileLink": "https://f", "fileName": "asal.png"}]}, dina)
check("Selesai; nama tidak sesuai pola hanya peringatan", r.get("status") == "Selesai" and len(r["warnings"]) == 1, r)

s, n = call("GET", "/api/notifications", None, tari)
check("Pengaju dapat kabar file final diserahkan", n["items"][0]["kind"] == "selesai", n["items"][:1])
check("Desainer dapat kabar hasil disetujui", "disetujui" in [x["kind"] for x in call("GET", "/api/notifications", None, dina)[1]["items"]])
s, n = call("POST", "/api/notifications/read", {}, tari)
check("Tandai semua dibaca", n["unread"] == 0)

print("Info pembaruan")
s, c = call("GET", "/api/changelog", None, tari)
check("Pengguna baru melihat 1 info pembaruan terbaru", len(c["unseen"]) == 1 and c["unseen"][0] == c["entries"][0]["id"] and len(c["entries"]) >= 3, c["unseen"])
call("POST", "/api/changelog/seen", None, tari)
check("Setelah ditutup tidak muncul lagi", call("GET", "/api/changelog", None, tari)[1]["unseen"] == [])
check("Requester tidak bisa menulis info pembaruan", call("POST", "/api/changelog", {"title": "x", "items": ["y"]}, tari)[0] == 403)
check("Info pembaruan tanpa poin ditolak", call("POST", "/api/changelog", {"title": "x", "items": []}, agoy)[0] == 400)
s, e = call("POST", "/api/changelog", {"title": "Fitur uji", "items": ["Poin satu"]}, agoy)
check("Info baru dari Lead muncul sebagai belum dilihat", call("GET", "/api/changelog", None, tari)[1]["unseen"] == [e["id"]])
call("DELETE", f"/api/changelog/{e['id']}", None, agoy)
check("Info pembaruan tanpa login ditolak", call("GET", "/api/changelog")[0] == 401)

print("Galeri & dashboard")
g = call("GET", "/api/gallery", None, lia)[1]
check("Karya tampil di galeri", any(x["id"] == rid for x in g), g)
s, x = call("POST", f"/api/requests/{rid}/react", {"emoji": "🔥"}, lia)
check("Reaksi tercatat", s == 200 and lia_id in x["reactions"]["🔥"], x)
res = call("POST", f"/api/gallery/{rid}/pick", None, tari)
check("Karya Pilihan hanya oleh Lead", res[0] == 403, res)
s, d = call("GET", "/api/dashboard", None, agoy)
ops = [p for p in d["perDivision"] if p["division"] == "Operasional"][0]
extra = 1 if date.today().isoweekday() < 6 else 0  # request "Hari ini" yang dibatalkan ikut terhitung
check("Dashboard: hitungan Operasional (total, urgent, brief dikembalikan, tepat waktu)",
      ops["total"] == 5 + extra and round(ops["urgentPct"] * ops["total"] / 100) == 2 and round(ops["returnedPct"] * ops["total"] / 100) == 1 and d["totals"]["onTimePct"] == 100.0, ops)

print("Jam kerja")
wm = lambda a, b: call("GET", f"/api/workhours?frm={a}&to={b}", None, agoy)[1]
check("Jumat 16.00 -> Senin 09.00 = 2 jam kerja", wm("2026-12-11T16:00", "2026-12-14T09:00")["minutes"] == 120)
check("Senin 07.00 -> 18.00 = 8 jam (istirahat 12-13 tidak dihitung)", wm("2026-12-14T07:00", "2026-12-14T18:00")["minutes"] == 480)
check("Sabtu -> Minggu = 0", wm("2026-12-12T08:00", "2026-12-13T17:00")["minutes"] == 0)
check("11.30 -> 13.30 = 1 jam", wm("2026-12-14T11:30", "2026-12-14T13:30")["minutes"] == 60)
check("Senin 08.00 -> Rabu 17.00 = 24 jam = 3 hari kerja", wm("2026-12-14T08:00", "2026-12-16T17:00")["minutes"] == 1440 and wm("2026-12-14T08:00", "2026-12-16T17:00")["hoursPerDay"] == 8)
check("Pukul 17.30 dan hari Sabtu dihitung lembur; 16.59 tidak", wm("2026-12-14T08:00", "2026-12-14T17:30")["overtimeAtEnd"] and wm("2026-12-11T08:00", "2026-12-12T10:00")["overtimeAtEnd"] and not wm("2026-12-14T08:00", "2026-12-14T16:59")["overtimeAtEnd"])
sat = date.today() + timedelta(days=(6 - date.today().isoweekday()) % 7 + 14)
s, x = call("POST", "/api/requests", {**BRIEF, "title": "Sabtu", "neededDate": sat.isoformat()}, tari)
check("Tanggal dibutuhkan hari Sabtu ditolak", call("POST", f"/api/requests/{x['id']}/submit", None, tari)[0] == 400)
call("DELETE", f"/api/requests/{x['id']}", None, tari)
check("Jam kerja tidak valid ditolak", call("PUT", "/api/settings", {"workHours": {"start": "17:00", "end": "08:00"}}, agoy)[0] == 400)
check("Requester tidak bisa mengubah jam kerja", call("PUT", "/api/settings", {"workHours": {"start": "09:00", "end": "18:00"}}, tari)[0] == 403)

print("Performa")
s, pf = call("GET", "/api/performance", None, agoy)
fl = [x for x in pf["perType"] if x["type"] == "Flyer / Poster / Voucher"][0]
check("Per jenis: Flyer 1 selesai, lama dalam jam kerja (< 1 jam), 2 ronde revisi, 0% sekali jadi",
      fl["selesai"] == 1 and 0 <= fl["avgHours"] < 1 and 0 <= fl["avgDraftHours"] < 1 and fl["avgRevisi"] == 2 and fl["sekaliJadiPct"] == 0 and fl["onTimePct"] == 100.0 and fl["minLeadDays"] == 3 and fl["overSla"] is False, fl)
dn = [x for x in pf["perDesigner"] if x["name"] == "Dina T"][0]
check("Lead melihat semua desainer; Dina: 2 ditangani, 1 selesai, draft tepat waktu 100%",
      pf["scope"] == "all" and len(pf["perDesigner"]) >= 2 and dn["total"] == 2 and dn["selesai"] == 1 and dn["draftOnTimePct"] == 100.0 and "overtimeActions" in dn and pf["hoursPerDay"] == 8, dn)
s, pd = call("GET", "/api/performance", None, dina)
check("Desainer hanya melihat performanya sendiri", pd["scope"] == "self" and [x["name"] for x in pd["perDesigner"]] == ["Dina T"])
s, pr = call("GET", "/api/performance", None, tari)
check("Pengaju melihat rata-rata per jenis, tanpa data per desainer", pr["scope"] == "none" and pr["perDesigner"] == [] and len(pr["perType"]) >= 1)
check("Performa tanpa login ditolak", call("GET", "/api/performance")[0] == 401)
far = (date.today() + timedelta(days=400)).isoformat()
check("Periode tanpa data tidak error", call("GET", f"/api/performance?frm={far}&to={far}", None, agoy)[1]["perType"] == [])

print("Report Direksi")
import os
month = date.today().strftime("%Y-%m")
check("Tanpa login ditolak", call("GET", "/api/direksi/report")[0] == 401)
check("Bulan salah format ditolak", call("GET", "/api/direksi/report?month=2026-13", None, agoy)[0] == 422)
res = call("GET", "/api/direksi/report", None, agoy)
check("Creative Lead bisa membuka", res[0] == 200, res)
dk = res[1]
mm = {x["key"]: x for x in dk["metrics"]}
base = call("GET", f"/api/dashboard?frm={dk['period']['from']}&to={dk['period']['to']}", None, agoy)[1]["totals"]
check("Angka sama dengan Dashboard", all(mm[k2]["value"] == base[k2] for k2 in ("total", "selesai", "onTimePct", "avgDays", "avgRevisi", "urgentPct", "returnedPct")), (mm, base))
check("Bulan berjalan ditandai", dk["isCurrent"] and mm["total"]["partial"] is True and mm["onTimePct"]["partial"] is False and mm["openNow"]["value"] is not None)
check("Butir perhatian berbentuk standar", all(a["level"] in ("bad", "warn") and a["title"] and a["detail"] for a in dk["attention"]))
old = call("GET", "/api/direksi/report?month=2025-01", None, agoy)[1]
check("Bulan lama: posisi saat ini kosong", not old["isCurrent"] and {x["key"]: x for x in old["metrics"]}["openNow"]["value"] is None and old["attention"] == [])
check("Catatan terlalu panjang ditolak", call("PUT", f"/api/direksi/notes?month={month}", {"issues": "y" * 4001}, agoy)[0] == 422)
res = call("PUT", f"/api/direksi/notes?month={month}", {"highlights": " Tepat waktu naik ", "decisions": "Tambah 1 designer"}, agoy)
check("Catatan tersimpan", res[0] == 200 and res[1]["highlights"] == "Tepat waktu naik" and res[1]["updatedBy"], res)
res = call("PUT", f"/api/direksi/notes?month={month}", {"issues": "Brief sering kurang"}, agoy)
check("Kolom yang tidak dikirim tidak terhapus", res[1]["decisions"] == "Tambah 1 designer" and res[1]["issues"] == "Brief sering kurang", res)


def call_key(path, key=None):
    req = urllib.request.Request(BASE + path)
    if key:
        req.add_header("X-API-Key", key)
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read() or "null")
    except urllib.error.HTTPError as e:
        return e.code, None


check("API standar tanpa kunci ditolak", call_key("/api/public-metrics/direksi")[0] == 401)
check("API standar kunci salah ditolak", call_key("/api/public-metrics/direksi", "salah")[0] == 401)
if os.environ.get("REPORT_HUB_API_KEY"):
    res = call_key("/api/public-metrics/direksi?to=" + date.today().isoformat(), os.environ["REPORT_HUB_API_KEY"])
    check("API standar terbuka dengan kunci", res[0] == 200 and res[1]["app"] == "creative" and res[1]["granularity"] == "month"
          and [x["value"] for x in res[1]["metrics"]] == [x["value"] for x in dk["metrics"]] and res[1]["notes"]["issues"] == "Brief sering kurang", res)

print("Ubah nama")
check("Creative Lead tidak bisa mengubah nama", call("PUT", f"/api/users/{tari_id}", {"name": "Tari Baru"}, agoy)[0] == 403)
check("Requester tidak bisa mengubah namanya sendiri", call("PUT", f"/api/users/{tari_id}", {"name": "Tari Baru"}, tari)[0] == 403)
check("Nama yang sudah dipakai ditolak", call("PUT", f"/api/users/{tari_id}", {"name": "lia t"}, admin)[0] == 400)
check("Nama terlalu pendek ditolak", call("PUT", f"/api/users/{tari_id}", {"name": " T "}, admin)[0] == 400)
s, x = call("PUT", f"/api/users/{tari_id}", {"name": "  Tari   Wulandari "}, admin)
check("Admin mengubah nama (spasi dirapikan)", s == 200 and x["name"] == "Tari Wulandari", x)
check("Nama baru muncul di daftar masuk", any(n["name"] == "Tari Wulandari" for n in call("GET", "/api/auth/names", None, admin)[1]))
check("Kartu request ikut berganti nama pengaju", any(c["requesterName"] == "Tari Wulandari" for c in call("GET", "/api/queue", None, admin)[1]["cards"]) and not any(c["requesterName"] == "Tari T" for c in call("GET", "/api/queue", None, admin)[1]["cards"]))
s, x = call("PUT", f"/api/users/{dina_id}", {"name": "Dina Pratiwi"}, admin)
check("Nama desainer di kartu ikut berganti", any(c.get("designerName") == "Dina Pratiwi" for c in call("GET", "/api/queue", None, admin)[1]["cards"]))
check("Pengguna tetap bisa masuk dengan PIN lama", call("POST", "/api/auth/login", {"userId": tari_id, "pin": "111111"})[0] == 200)
check("Admin bisa mengubah namanya sendiri", call("PUT", f"/api/users/{admin_id}", {"name": "Admin CRK"}, admin)[1]["name"] == "Admin CRK")

print("Email")
check("Status email hanya untuk Admin", call("GET", "/api/email/status", None, agoy)[0] == 403)
s, es = call("GET", "/api/email/status", None, admin)
check("Status email terbaca", s == 200 and es["mode"] in ("off", "smtp", "resend"), es.get("mode"))
check("Email uji tanpa alamat ditolak", call("POST", "/api/email/test", {}, admin)[0] == 400)
s, me2 = call("PUT", "/api/me/prefs", {"emailNotify": False}, tari)
check("Pengaju bisa mematikan email progres", me2["prefs"]["emailNotify"] is False)
if es["mode"] == "off":
    check("Tanpa pengaturan email: tidak ada email tercatat", es["sent"] == 0 and es["failed"] == 0)
    check("Email uji ditolak bila email belum diatur", call("POST", "/api/email/test", {"to": "a@citarasakuliner.com"}, admin)[0] == 400)
else:
    check("Email progres tercatat terkirim, hanya ke pengaju", es["sent"] > 0 and all(x["userId"] in (tari_id, pur_id) for x in es["log"] if x.get("kind") != "uji"), [x.get("to") for x in es["log"]][:5])
    n0 = es["sent"]
    s, x = call("POST", "/api/requests", {**BRIEF, "title": "Tanpa email"}, tari)
    call("POST", f"/api/requests/{x['id']}/submit", None, tari)
    call("POST", f"/api/requests/{x['id']}/check-brief", {"decision": "kembalikan", "missing": ["Referensi ada"], "note": "x"}, agoy)
    import time; time.sleep(1)
    check("Email tidak dikirim setelah pengaju mematikannya", call("GET", "/api/email/status", None, admin)[1]["sent"] == n0)
    s, e = call("POST", "/api/email/test", {"to": "uji@citarasakuliner.com"}, admin)
    check("Email uji Admin terkirim", s == 200 and e["status"] == "terkirim", e)
call("PUT", "/api/me/prefs", {"emailNotify": True}, tari)

print("Wajib login")
for path in ("/api/queue", "/api/gallery", "/api/brand-kit", "/api/auth/names"):
    check(f"Tanpa login {path} ditolak", call("GET", path)[0] == 401)
check("Pengaturan dasar tetap terbuka untuk form daftar, tanpa data pengguna", call("GET", "/api/settings")[0] == 200 and "users" not in call("GET", "/api/settings")[1])
check("Masuk dengan email kantor (huruf besar/kecil bebas)", call("POST", "/api/auth/login", {"login": "RAKA.T@citarasakuliner.com", "pin": "111111"})[0] == 200)
check("Masuk dengan nama", call("POST", "/api/auth/login", {"login": "  raka   t ", "pin": "111111"})[0] == 200)
res = call("POST", "/api/auth/login", {"login": "tidak.ada@citarasakuliner.com", "pin": "111111"})
check("Nama tak dikenal: pesan umum, tanpa membocorkan ada/tidaknya akun", res[0] == 400 and "atau PIN salah" in msg(res), res)
check("Divisi lain melihat antrean setelah masuk, tetap tanpa isi brief", call("GET", "/api/queue", None, lia)[0] == 200 and "purpose" not in call("GET", "/api/queue", None, lia)[1]["cards"][0])

print("Siapa yang online")
check("Presence tanpa login ditolak", call("POST", "/api/presence", {"path": "/"})[0] == 401)
call("POST", "/api/presence", {"path": "/"}, lia)
call("POST", "/api/presence", {"path": f"/r/{rid}"}, raka)
s, pr = call("POST", "/api/presence", {"path": "/ajukan/abc"}, agoy)
lab = {o["name"]: o["label"] for o in pr["online"]}
check("Daftar online memuat halaman tiap orang", lab.get("Lia T") == "Antrean" and lab.get("Raka T", "").startswith("Request CR-") and lab.get("Agoy T") == "Racik Brief (mengisi brief)", lab)
check("Diri sendiri di urutan pertama dan ditandai", pr["online"][0]["me"] is True and pr["online"][0]["name"] == "Agoy T")
check("Satu orang satu baris walau detak berulang", len(call("POST", "/api/presence", {"path": "/galeri"}, agoy)[1]["online"]) == len(pr["online"]))
check("Daftar online tidak memuat email atau PIN", all("email" not in o and "pinHash" not in o for o in pr["online"]))
check("Requester dan desainer tidak melihat daftar online", call("POST", "/api/presence", {"path": "/"}, lia)[1]["online"] == [] and call("POST", "/api/presence", {"path": "/"}, raka)[1]["online"] == [])
check("Admin melihat daftar online", len(call("POST", "/api/presence", {"path": "/"}, admin)[1]["online"]) >= 3)
call("DELETE", "/api/presence", None, lia)
check("Keluar: hilang dari daftar online", "Lia T" not in [o["name"] for o in call("POST", "/api/presence", {"path": "/"}, agoy)[1]["online"]])

print("Login")
for i in range(4):
    call("POST", "/api/auth/login", {"userId": lia_id, "pin": "000000"})
res = call("POST", "/api/auth/login", {"userId": lia_id, "pin": "000000"})
check("5 PIN salah -> terkunci", res[0] == 423, res)
res = call("POST", "/api/auth/login", {"userId": lia_id, "pin": "111111"})
check("PIN benar tetap terkunci 15 menit", res[0] == 423, res)

print(f"\n{ok} lolos, {fail} gagal")
sys.exit(1 if fail else 0)
