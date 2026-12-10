import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { api, fmtDate, fmtNum } from '../lib.jsx'

const TOTAL = 6
const PRINT_CSS = `@media print {
  @page { size: A4 landscape; margin: 9mm }
  :root, :root.dark { --paper: 255 255 255; --card: 255 255 255; --ink: 31 26 26; --muted: 112 98 90 }
  html, body { background: white !important }
  aside, nav, header, .no-print, .fixed, .sticky, [data-sonner-toaster] { display: none !important }
  main { padding: 0 !important; max-width: none !important }
  main > [role=alert], main > a { display: none !important }
  .dk-slide { break-after: page; break-inside: avoid; border: 0 !important; box-shadow: none !important; background: white !important; min-height: 0 !important; margin: 0 !important; padding: 0 !important }
  .dk-slide:last-of-type { break-after: auto }
  .dk-slide .overflow-x-auto { overflow: visible !important }
  .dk-slide th, .dk-slide td { padding: 4px 6px !important; font-size: 10.5px !important }
  body { -webkit-print-color-adjust: exact; print-color-adjust: exact }
}`
const BULAN = ['Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember']
const monthLabel = (m) => (m ? `${BULAN[+m.slice(5) - 1]} ${m.slice(0, 4)}` : '')
const shiftMonth = (m, n) => { const d = new Date(+m.slice(0, 4), +m.slice(5) - 1 + n, 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}` }
const thisMonth = () => new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Jakarta' }).slice(0, 7)
const dec = (v, d = 1) => Number(v).toLocaleString('id-ID', { maximumFractionDigits: d })
const DECIMAL = ['hari kerja', 'putaran']
const val = (m, v = m.value) => (v == null ? '–' : m.unit === '%' ? `${dec(v)}%` : DECIMAL.includes(m.unit) ? dec(v, 2) : fmtNum(v))

/** Naik/turun dibanding bulan sebelumnya; selalu dengan teks, warna hanya bila arah baik/buruknya jelas. */
function Delta({ m, prevLabel }) {
  const c = 'text-xs text-muted'
  if (m.value == null) return <span className={c}>{m.agg === 'last' ? 'Hanya untuk bulan berjalan' : 'Belum ada data'}</span>
  if (m.agg === 'last') return <span className={c}>{m.note || 'Posisi saat ini'}</span>
  if (m.prev == null) return <span className={c}>{prevLabel}: belum ada data</span>
  // Bulan berjalan belum sebanding dengan bulan penuh; persen terhadap nol menyesatkan: tampilkan angka pembanding saja.
  if (m.partial || (m.unit === 'request' && m.prev <= 0)) return <span className={c}>{prevLabel}: {val(m, m.prev)}{m.partial ? ' (sebulan penuh)' : ''}</span>
  const diff = m.value - m.prev
  if (diff === 0) return <span className={c}>Sama dengan {prevLabel}</span>
  const up = diff > 0
  const size = m.unit === '%' ? `${dec(Math.abs(diff))} poin` : DECIMAL.includes(m.unit) ? `${dec(Math.abs(diff), 2)} ${m.unit}` : `${dec(Math.abs(diff) / Math.abs(m.prev) * 100)}%`
  const good = m.better === 'none' ? null : up === (m.better === 'up')
  return (
    <span className={`text-xs font-bold ${good === true ? 'text-brand-green' : good === false ? 'text-brand' : 'text-ink'}`}>
      {up ? '▲ Naik' : '▼ Turun'} {size} <span className="font-normal text-muted">vs {prevLabel} ({val(m, m.prev)})</span>
    </span>
  )
}

function Slide({ n, active, showAll, kicker, title, children }) {
  return (
    <section data-testid={`slide-${n}`} aria-hidden={!active && !showAll}
      className={`dk-slide card flex-col p-5 sm:p-8 ${active || showAll ? 'flex' : 'hidden print:flex'} ${showAll ? 'mb-6' : 'min-h-[calc(100dvh-360px)] md:min-h-[calc(100dvh-270px)]'}`}>
      <div className="mb-5 flex items-end justify-between gap-4 border-b-2 border-brand pb-3">
        <div className="min-w-0">
          <div className="text-[11px] font-bold uppercase tracking-[.12em] text-muted">{kicker}</div>
          <h2 className="text-2xl font-extrabold leading-tight text-brand sm:text-3xl">{title}</h2>
        </div>
        <div className="whitespace-nowrap text-xs tabular-nums text-muted">{n} / {TOTAL}</div>
      </div>
      <div className="min-h-0 flex-1">{children}</div>
    </section>
  )
}

const Tag = ({ children }) => <span className="inline-flex rounded-full border border-ink/30 px-2.5 py-0.5 text-xs font-bold">{children}</span>

function Big({ m, prevLabel }) {
  const bad = m.key === 'overdueNow' && m.value > 0
  return (
    <div className="rounded-xl border border-ink/20 bg-paper/60 p-4" data-testid={`big-${m.key}`}>
      <div className="text-xs font-bold text-muted sm:text-sm">{m.label}</div>
      <div className={`my-2 whitespace-nowrap font-display text-[clamp(1.4rem,3vw,2.3rem)] font-extrabold leading-none tabular-nums ${m.value == null ? 'text-muted/50' : bad ? 'text-brand' : 'text-ink'}`}>{val(m)}{m.value != null && DECIMAL.includes(m.unit) && <span className="text-sm font-bold text-muted"> {m.unit}</span>}</div>
      <Delta m={m} prevLabel={prevLabel} />
    </div>
  )
}

/** Request masuk vs selesai per minggu. Tanpa library grafik supaya hasil cetak sama dengan layar. */
function Weekly({ data }) {
  const max = Math.max(1, ...data.flatMap((w) => [w.masuk, w.selesai]))
  const h = (v) => `${v ? Math.max(3, Math.round(v / max * 100)) : 0}%`
  return (
    <div>
      <div className="flex h-44 items-end gap-3 border-b border-ink/30 sm:h-56 sm:gap-6" role="img" aria-label="Request masuk dan selesai per minggu">
        {data.map((w) => (
          <div key={w.week} className="flex h-full min-w-0 flex-1 items-end justify-center gap-1">
            <div className="w-1/2 max-w-[48px] rounded-t-sm bg-[#2F6DB5]" style={{ height: h(w.masuk) }} title={`Masuk ${w.masuk}`} />
            <div className="w-1/2 max-w-[48px] rounded-t-sm bg-brand-green" style={{ height: h(w.selesai) }} title={`Selesai ${w.selesai}`} />
          </div>
        ))}
      </div>
      <div className="mt-2 flex gap-3 sm:gap-6">
        {data.map((w) => (
          <div key={w.week} className="min-w-0 flex-1 text-center text-[11px]">
            <div className="font-bold">{fmtDate(w.week, { year: false })}</div>
            <div className="tabular-nums">{w.masuk} masuk · {w.selesai} selesai</div>
            {w.urgent > 0 && <div className="tabular-nums text-brand">{w.urgent} urgent</div>}
          </div>
        ))}
      </div>
      <div className="mt-4 flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted">
        <span><span className="mr-1.5 inline-block h-3 w-3 bg-[#2F6DB5] align-middle" />Request masuk</span>
        <span><span className="mr-1.5 inline-block h-3 w-3 bg-brand-green align-middle" />Sudah selesai (dari yang masuk minggu itu)</span>
        <span>Minggu dimulai hari Senin.</span>
      </div>
    </div>
  )
}

function Notes({ month, notes, onSaved }) {
  const [f, setF] = useState(notes)
  const [busy, setBusy] = useState(false)
  useEffect(() => { setF(notes) }, [notes, month])
  const dirty = ['highlights', 'issues', 'decisions'].some((k) => (f[k] || '') !== (notes[k] || ''))
  const save = async () => {
    setBusy(true)
    try { onSaved(await api(`/direksi/notes?month=${month}`, { method: 'PUT', body: { highlights: f.highlights, issues: f.issues, decisions: f.decisions } })); toast.success('Catatan meeting tersimpan') }
    catch (e) { toast.error(e.message || 'Gagal menyimpan') }
    setBusy(false)
  }
  const box = (k, label, hint) => (
    <div className="min-w-0">
      <label className="label" htmlFor={`note-${k}`}>{label}</label>
      <textarea id={`note-${k}`} className="input min-h-[150px] print:hidden" maxLength={4000} placeholder={hint} value={f[k] || ''} onChange={(e) => setF((p) => ({ ...p, [k]: e.target.value }))} />
      <div className="hidden min-h-[60px] whitespace-pre-wrap break-words text-sm print:block">{f[k] || '–'}</div>
    </div>
  )
  return (
    <div>
      <div className="grid gap-4 md:grid-cols-3 print:grid-cols-3">
        {box('highlights', 'Sorotan', 'Hal utama yang disampaikan ke direksi')}
        {box('issues', 'Kendala', 'Hambatan dan support yang dibutuhkan')}
        {box('decisions', 'Keputusan', 'Keputusan direksi, pemilik, dan tenggat')}
      </div>
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <span className="text-xs text-muted">{notes.updatedAt ? `Terakhir disimpan ${new Date(notes.updatedAt).toLocaleString('id-ID', { timeZone: 'Asia/Jakarta', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' })} WIB oleh ${notes.updatedBy}.` : 'Belum ada catatan untuk bulan ini.'}</span>
        <button className="btn-primary no-print" onClick={save} disabled={busy || !dirty}>{busy ? 'Menyimpan…' : dirty ? 'Simpan catatan' : 'Tersimpan'}</button>
      </div>
    </div>
  )
}

export default function Direksi() {
  const [month, setMonth] = useState(thisMonth())
  const [d, setD] = useState(null)
  const [error, setError] = useState('')
  const [idx, setIdx] = useState(0)
  const [showAll, setShowAll] = useState(false)
  const [isFull, setIsFull] = useState(false)
  const root = useRef(null)

  useEffect(() => {
    let live = true; setError('')
    api(`/direksi/report?month=${month}`).then((x) => { if (live) setD(x) }).catch((e) => { if (live) setError(e.message || 'Gagal memuat report') })
    return () => { live = false }
  }, [month])

  const go = useCallback((n) => setIdx((i) => Math.max(0, Math.min(TOTAL - 1, typeof n === 'function' ? n(i) : n))), [])
  useEffect(() => {
    const onKey = (e) => {
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(e.target.tagName)) return
      if (['ArrowRight', 'PageDown'].includes(e.key)) { e.preventDefault(); go((i) => i + 1) }
      else if (['ArrowLeft', 'PageUp'].includes(e.key)) { e.preventDefault(); go((i) => i - 1) }
    }
    const onFs = () => setIsFull(!!document.fullscreenElement)
    window.addEventListener('keydown', onKey); document.addEventListener('fullscreenchange', onFs)
    return () => { window.removeEventListener('keydown', onKey); document.removeEventListener('fullscreenchange', onFs) }
  }, [go])
  const toggleFull = () => { try { document.fullscreenElement ? document.exitFullscreen() : root.current?.requestFullscreen?.() } catch { /* browser tidak mendukung */ } }

  const ready = d && d.month === month
  const slide = (n) => ({ n, active: idx === n - 1, showAll })
  const prevLabel = ready ? monthLabel(d.prevMonth) : ''
  const M = ready ? Object.fromEntries(d.metrics.map((m) => [m.key, m])) : {}
  const LVL = { bad: ['border-brand', 'Perlu tindakan'], warn: ['border-brand-amber', 'Perlu dicek'] }
  const pill = 'inline-flex h-11 items-center rounded-xl border-2 border-ink bg-card'
  const th = 'bg-brand px-2 sm:px-3 py-2 text-left text-xs font-bold text-white whitespace-nowrap'
  const td = 'border-b border-ink/15 px-2 sm:px-3 py-2 text-sm'
  const R = ({ children, bad, hideSm }) => <td className={`${td} text-right tabular-nums ${bad ? 'font-bold text-brand' : ''} ${hideSm ? 'hidden sm:table-cell print:table-cell' : ''}`}>{children}</td>
  const pc = (v) => (v == null ? '–' : `${dec(v)}%`)
  const typeMax = ready ? Math.max(1, ...d.perType.map((t) => t.total)) : 1

  return (
    <div ref={root} className={isFull ? 'overflow-y-auto bg-paper p-4' : ''}>
      <style>{PRINT_CSS}</style>
      <div className="no-print">
        <h1 className="text-2xl font-extrabold">Report Direksi</h1>
        <p className="mb-3 text-sm text-muted">Bahan meeting direksi per bulan. Semua angka sama dengan halaman Dashboard untuk rentang tanggal yang sama.</p>
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <div className={pill}>
            <button className="h-10 w-10 text-lg" onClick={() => { setMonth(shiftMonth(month, -1)); go(0) }} aria-label="Bulan sebelumnya">‹</button>
            <span className="min-w-[124px] px-1 text-center text-sm font-bold">{monthLabel(month)}</span>
            <button className="h-10 w-10 text-lg" onClick={() => { setMonth(shiftMonth(month, 1)); go(0) }} aria-label="Bulan berikutnya">›</button>
          </div>
          <div className={pill}>
            <button className="h-10 w-10 text-lg disabled:opacity-40" onClick={() => go((i) => i - 1)} disabled={showAll || idx === 0} aria-label="Slide sebelumnya">‹</button>
            <span className="w-14 text-center text-xs tabular-nums" data-testid="slide-pos">{showAll ? 'semua' : `${idx + 1} / ${TOTAL}`}</span>
            <button className="h-10 w-10 text-lg disabled:opacity-40" onClick={() => go((i) => i + 1)} disabled={showAll || idx === TOTAL - 1} aria-label="Slide berikutnya">›</button>
          </div>
          <button className="btn" onClick={() => setShowAll((s) => !s)}>{showAll ? 'Mode slide' : 'Lihat semua'}</button>
          <button className="btn !hidden md:!inline-flex" onClick={toggleFull}>{isFull ? 'Keluar layar penuh' : 'Layar penuh'}</button>
          <button className="btn-primary" onClick={() => window.print()} disabled={!ready}>Cetak / PDF</button>
        </div>
      </div>
      {!ready ? (error ? <div className="card p-5 text-sm font-bold text-brand">{error}</div> : <div className="text-sm text-muted">Memuat report…</div>) : (
        <>
          <Slide {...slide(1)} kicker="CRK Group · Creative Request" title="Ringkasan Periode">
            <div className="mb-4 flex flex-wrap gap-2">
              <Tag>Periode: {monthLabel(d.month)}</Tag>
              <Tag>Pembanding: {prevLabel}</Tag>
              <Tag>Data per {d.today.split('-').reverse().join('/')}</Tag>
              {d.isCurrent && <Tag>Bulan berjalan</Tag>}
            </div>
            <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 print:grid-cols-3" data-testid="direksi-tiles">
              {['total', 'selesai', 'onTimePct', 'avgDays', 'avgRevisi', d.isCurrent ? 'overdueNow' : 'urgentPct'].map((k) => M[k] && <Big key={k} m={M[k]} prevLabel={prevLabel} />)}
            </div>
            <p className="mt-4 text-sm text-muted">
              Request urgent <b className="text-ink">{val(M.urgentPct)}</b> · Brief dikembalikan <b className="text-ink">{val(M.returnedPct)}</b>
              {d.isCurrent && <> · Masih berjalan <b className="text-ink">{val(M.openNow)}</b> · Menunggu pengaju <b className="text-ink">{val(M.waitingRequester)}</b></>}.
              {' '}Angka periode dihitung dari request yang masuk di bulan ini; lama pengerjaan dihitung dalam hari kerja dari brief diterima sampai selesai.
            </p>
          </Slide>

          <Slide {...slide(2)} kicker="Tren" title="Request Masuk vs Selesai per Minggu">
            {d.weekly.length ? <Weekly data={d.weekly} /> : <p className="text-sm text-muted">Belum ada request masuk di bulan ini.</p>}
          </Slide>

          <Slide {...slide(3)} kicker="Rincian" title="Per Divisi Pengaju">
            {!d.perDivision.length ? <p className="text-sm text-muted">Belum ada request masuk di bulan ini.</p> : (
              <div className="overflow-x-auto rounded-xl border border-ink/30">
                <table className="w-full border-collapse">
                  <thead><tr><th className={th}>Divisi</th><th className={`${th} text-right`}>Masuk</th><th className={`${th} hidden text-right sm:table-cell print:table-cell`}>Selesai</th><th className={`${th} text-right`}>Tepat waktu</th><th className={`${th} hidden text-right sm:table-cell print:table-cell`}>Lama (hari kerja)</th><th className={`${th} hidden text-right sm:table-cell print:table-cell`}>Revisi</th><th className={`${th} text-right`}>Urgent</th><th className={`${th} hidden text-right sm:table-cell print:table-cell`}>Brief dikembalikan</th></tr></thead>
                  <tbody>{d.perDivision.map((x) => (
                    <tr key={x.division}><td className={`${td} font-bold`}>{x.division}</td><R>{fmtNum(x.total)}</R><R hideSm>{fmtNum(x.selesai)}</R><R bad={x.onTimePct != null && x.onTimePct < 80}>{pc(x.onTimePct)}</R><R hideSm>{x.avgDays == null ? '–' : dec(x.avgDays)}</R><R hideSm>{x.avgRevisi == null ? '–' : dec(x.avgRevisi, 2)}</R><R bad={x.urgentPct > 20}>{pc(x.urgentPct)}</R><R hideSm bad={x.returnedPct > 30}>{pc(x.returnedPct)}</R></tr>
                  ))}</tbody>
                </table>
              </div>
            )}
            <p className="mt-2 text-xs text-muted">Merah: tepat waktu di bawah 80%, urgent di atas 20%, atau brief dikembalikan di atas 30%.<span className="sm:hidden print:hidden"> Kolom lain tampil di layar lebar dan di cetakan.</span></p>
          </Slide>

          <Slide {...slide(4)} kicker="Rincian" title="Jenis Request & Beban Tim">
            <div className="grid gap-8 lg:grid-cols-2 print:grid-cols-2">
              <div className="min-w-0">
                <h3 className="mb-2 text-sm font-bold">Jenis request yang masuk</h3>
                {!d.perType.length ? <p className="text-sm text-muted">Belum ada request.</p> : d.perType.map((t) => (
                  <div key={t.type} className="flex items-center gap-2 py-1 text-sm">
                    <span className="w-36 shrink-0 truncate sm:w-44">{t.type}</span>
                    <div className="h-5 min-w-0 flex-1 overflow-hidden rounded bg-paper"><div className="h-full bg-brand" style={{ width: `${t.total / typeMax * 100}%` }} /></div>
                    <b className="w-7 shrink-0 text-right tabular-nums">{t.total}</b>
                  </div>
                ))}
              </div>
              <div className="min-w-0">
                <h3 className="mb-2 text-sm font-bold">Tim Creative</h3>
                <div className="overflow-x-auto rounded-xl border border-ink/30">
                  <table className="w-full border-collapse">
                    <thead><tr><th className={th}>Nama</th><th className={`${th} text-right`}>Aktif</th><th className={`${th} text-right`}>Kapasitas</th><th className={`${th} text-right`}>Selesai</th></tr></thead>
                    <tbody>{d.perDesigner.map((x) => <tr key={x.name}><td className={td}><b>{x.name}</b>{x.specialty && <div className="text-xs text-muted">{x.specialty}</div>}</td><R bad={x.capacity && x.active > x.capacity}>{x.active}</R><R>{x.capacity}</R><R>{x.selesai}</R></tr>)}</tbody>
                  </table>
                </div>
                <p className="mt-2 text-xs text-muted">Aktif = request yang sedang dipegang hari ini. Selesai = dari request yang masuk di bulan ini.</p>
              </div>
            </div>
          </Slide>

          <Slide {...slide(5)} kicker="Tindak lanjut" title="Perlu Perhatian">
            {!d.attention.length ? <p className="text-sm">{d.isCurrent ? 'Tidak ada request lewat deadline, dan tepat waktu, urgent, serta kelengkapan brief masih dalam batas.' : 'Tidak ada butir untuk bulan ini. Request lewat deadline hanya ditampilkan untuk bulan berjalan.'}</p> : (
              <ul className="grid gap-2 lg:grid-cols-2 print:grid-cols-2" data-testid="direksi-attention">
                {d.attention.map((a, i) => (
                  <li key={i} className={`rounded-r-lg border-l-4 bg-paper/60 px-3 py-2 ${LVL[a.level]?.[0] || 'border-ink/30'}`}>
                    <div className="flex flex-wrap items-baseline justify-between gap-2"><span className="text-sm font-bold">{a.title}</span><span className="text-[11px] font-bold text-muted">{LVL[a.level]?.[1]}</span></div>
                    <div className="text-sm">{a.detail}</div>
                  </li>
                ))}
              </ul>
            )}
            {d.overdueCount > 15 && <p className="mt-2 text-xs text-muted">Ditampilkan 15 dari {d.overdueCount} request lewat deadline; sisanya ada di Antrean.</p>}
          </Slide>

          <Slide {...slide(6)} kicker="Penutup" title="Catatan & Keputusan Meeting">
            <Notes month={d.month} notes={d.notes} onSaved={(n) => setD({ ...d, notes: n })} />
          </Slide>

          {!showAll && (
            <div className="no-print mt-4 flex justify-center gap-1.5" role="tablist" aria-label="Pilih slide">
              {Array.from({ length: TOTAL }, (_, i) => (
                <button key={i} role="tab" aria-selected={i === idx} aria-label={`Slide ${i + 1}`} onClick={() => go(i)} className="flex h-6 items-center px-1">
                  <span className={`block h-2.5 rounded-full transition-all ${i === idx ? 'w-7 bg-brand' : 'w-2.5 bg-ink/25'}`} />
                </button>
              ))}
            </div>
          )}
          <p className="no-print mt-2 hidden text-center text-[11px] text-muted md:block">Tombol panah ← → di keyboard untuk pindah slide.</p>
        </>
      )}
    </div>
  )
}
