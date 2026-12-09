import { useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { motion } from 'framer-motion'
import { Bar, BarChart, CartesianGrid, Cell, LabelList, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { Download } from 'lucide-react'
import { toast } from 'sonner'
import { api, fmtDate, fmtNum, useApp, useLoad, ymd } from '../lib.jsx'
import { Avatar, Btn, Empty, PageTitle, Skeleton, Tile } from '../ui.jsx'

function periods() {
  const t = new Date()
  const monday = new Date(t); monday.setDate(t.getDate() - ((t.getDay() + 6) % 7))
  const m1 = new Date(t.getFullYear(), t.getMonth(), 1)
  const pm1 = new Date(t.getFullYear(), t.getMonth() - 1, 1)
  const pmEnd = new Date(t.getFullYear(), t.getMonth(), 0)
  const d90 = new Date(t); d90.setDate(t.getDate() - 89)
  return {
    'Minggu ini': [ymd(monday), ymd(t)],
    'Bulan ini': [ymd(m1), ymd(t)],
    'Bulan lalu': [ymd(pm1), ymd(pmEnd)],
    '90 hari': [ymd(d90), ymd(t)],
  }
}

function Panel({ title, insight, children }) {
  return (
    <motion.section className="card p-4 min-w-0" initial={{ opacity: 0, y: 24 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true, margin: '-40px' }}>
      <h2 className="font-display font-extrabold text-lg">{title}</h2>
      {insight && <p className="text-sm font-semibold text-muted mt-0.5 mb-2">{insight}</p>}
      {children}
    </motion.section>
  )
}

const pctTxt = (v) => (v === null || v === undefined ? '-' : `${fmtNum(v, 1)}%`)

export default function Dashboard() {
  const { isLead, settings } = useApp()
  const P = useMemo(periods, [])
  const [period, setPeriod] = useState('Bulan ini')
  const [division, setDivision] = useState('')
  const [from, to] = P[period]
  const { data: d } = useLoad(() => api(`/dashboard?frm=${from}&to=${to}${division ? `&division=${encodeURIComponent(division)}` : ''}`), [from, to, division])
  const { data: pf } = useLoad(() => api(`/performance?frm=${from}&to=${to}`), [from, to])

  const exportCsv = async () => {
    try {
      const blob = await api('/export/requests.csv')
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob); a.download = 'creative-requests.csv'; a.click()
    } catch (e) { toast.error(e.message) }
  }

  const head = (
    <PageTitle tone="bg-brand-sun" sub={d ? `${fmtDate(d.from)} – ${fmtDate(d.to)}` : ''} right={isLead && <Btn onClick={exportCsv}><Download size={18} /> Unduh CSV</Btn>}>Dashboard</PageTitle>
  )
  const filters = (
    <div className="flex gap-2 flex-wrap mb-4">
      {Object.keys(P).map((k) => (
        <button key={k} onClick={() => setPeriod(k)} className={`relative min-h-[44px] px-3 rounded-xl border-2 border-ink font-bold text-sm ${period === k ? 'text-white' : 'bg-card'}`}>
          {period === k && <motion.span layoutId="ptab" className="absolute inset-0 bg-brand rounded-[10px]" />}<span className="relative">{k}</span>
        </button>
      ))}
      <select className="input !w-auto" value={division} onChange={(e) => setDivision(e.target.value)} aria-label="Filter divisi">
        <option value="">Semua divisi</option>{settings.divisions.map((x) => <option key={x.name} value={x.name}>{x.emoji} {x.name}</option>)}
      </select>
    </div>
  )
  if (!d) return <>{head}{filters}<Skeleton rows={4} /></>
  const t = d.totals
  if (t.total === 0) return <>{head}{filters}<Empty mood="bingung" title="Belum ada request di periode ini."><Link to="/ajukan" className="btn-primary">Ajukan request</Link></Empty></>

  const topUrgent = [...d.perDivision].filter((x) => x.urgentPct > 0).sort((a, b) => b.urgentPct - a.urgentPct)[0]
  const topReturned = [...d.perDivision].filter((x) => x.returnedPct > 0).sort((a, b) => b.returnedPct - a.returnedPct)[0]
  const full = d.perDesigner.filter((x) => x.active >= x.capacity)

  return (
    <div>
      {head}{filters}
      <div className="grid grid-cols-2 md:grid-cols-4 xl:grid-cols-7 gap-3 mb-5">
        <Tile label="Total request" value={t.total} tone="!bg-brand text-white" />
        <Tile label="Selesai" value={t.selesai} />
        <Tile label="Tepat waktu" value={t.onTimePct} digits={0} suffix="%" hint={t.onTimePct === null ? 'belum ada yang selesai' : 'dari yang selesai'} />
        <Tile label="Rata-rata lama pengerjaan" {...durTile(t.avgHours, pf?.hoursPerDay || 8)} hint="jam kerja, diterima → selesai" />
        <Tile label="Rata-rata ronde revisi" value={t.avgRevisi} digits={1} />
        <Tile label="Request urgent" value={t.urgentPct} suffix="%" tone={t.urgentPct > 20 ? '!bg-brand-tint text-brand-char' : ''} />
        <Tile label="Brief dikembalikan" value={t.returnedPct} suffix="%" tone={t.returnedPct > 20 ? '!bg-brand-tint text-brand-char' : ''} />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <Panel title="Request per divisi" insight={`${d.perDivision[0].division} paling banyak mengajukan: ${d.perDivision[0].total} request.`}>
          <div style={{ height: Math.max(180, d.perDivision.length * 44) }}>
            <ResponsiveContainer>
              <BarChart data={d.perDivision} layout="vertical" margin={{ left: 10, right: 30 }}>
                <XAxis type="number" hide allowDecimals={false} />
                <YAxis type="category" dataKey="division" width={110} tick={{ fontSize: 12, fontWeight: 700, fill: 'rgb(var(--ink))' }} axisLine={false} tickLine={false} />
                <Tooltip cursor={{ fill: 'rgb(var(--ink) / .06)' }} formatter={(v) => [v, 'Request']} />
                <Bar dataKey="total" radius={[0, 8, 8, 0]} stroke="#1F1A1A" strokeWidth={2}>
                  {d.perDivision.map((x) => <Cell key={x.division} fill={x.color} />)}
                  <LabelList dataKey="total" position="right" style={{ fontWeight: 800, fill: 'rgb(var(--ink))' }} />
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Panel>

        <Panel title="Kebiasaan brief per divisi"
          insight={[topUrgent && `${topUrgent.division} paling sering urgent (${pctTxt(topUrgent.urgentPct)}).`, topReturned && `${topReturned.division} paling sering dikembalikan brief-nya (${pctTxt(topReturned.returnedPct)}).`].filter(Boolean).join(' ') || 'Tidak ada request urgent atau brief dikembalikan. Rapi!'}>
          <div className="overflow-x-auto">
            <table className="w-full text-sm min-w-[520px]">
              <thead><tr className="text-left text-xs text-muted">{['Divisi', 'Request', 'Urgent', 'Brief dikembalikan', 'Rata-rata revisi', 'Tepat waktu', 'Jam di pengaju'].map((h) => <th key={h} className="py-2 pr-3 font-bold">{h}</th>)}</tr></thead>
              <tbody>
                {d.perDivision.map((x) => (
                  <tr key={x.division} className="border-t border-ink/10 font-semibold">
                    <td className="py-2 pr-3 whitespace-nowrap"><span className="inline-block w-2.5 h-2.5 rounded-full border border-ink mr-1.5" style={{ background: x.color }} />{x.emoji} {x.division}</td>
                    <td className="tabular-nums">{x.total}</td>
                    <td className={`tabular-nums ${x.urgentPct > 20 ? 'text-brand font-extrabold' : ''}`}>{pctTxt(x.urgentPct)}</td>
                    <td className={`tabular-nums ${x.returnedPct > 20 ? 'text-brand font-extrabold' : ''}`}>{pctTxt(x.returnedPct)}</td>
                    <td className="tabular-nums">{fmtNum(x.avgRevisi, 1)}</td>
                    <td className="tabular-nums">{pctTxt(x.onTimePct)}</td>
                    <td className="tabular-nums">{fmtNum(x.avgHoursWithRequester, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Panel>

        <Panel title="Jenis request" insight={`Paling sering: ${d.perType[0].type} (${d.perType[0].total}).`}>
          <div className="space-y-2">
            {d.perType.map((x, i) => (
              <div key={x.type}>
                <div className="flex justify-between text-sm font-bold"><span className="truncate pr-2">{x.type}</span><span>{x.total}</span></div>
                <div className="h-3 rounded-full bg-ink/10 overflow-hidden"><motion.div className="h-full bg-brand-orange border-r-2 border-ink" initial={{ width: 0 }} whileInView={{ width: `${(x.total / d.perType[0].total) * 100}%` }} viewport={{ once: true }} transition={{ duration: 0.5, delay: i * 0.05 }} /></div>
              </div>
            ))}
          </div>
        </Panel>

        <Panel title="Beban kerja desainer" insight={d.perDesigner.length === 0 ? 'Belum ada desainer terdaftar.' : full.length ? `${full.map((x) => x.name).join(', ')} sudah penuh.` : 'Semua desainer masih punya ruang.'}>
          <div className="space-y-3">
            {d.perDesigner.map((x) => {
              const frac = Math.min(1, x.active / x.capacity)
              return (
                <div key={x.name} className="flex items-center gap-3">
                  <Avatar name={x.name} />
                  <div className="flex-1 min-w-0">
                    <div className="flex justify-between text-sm font-bold"><span className="truncate">{x.name} <span className="text-muted font-semibold">· {x.specialty}</span></span><span>{x.active}/{x.capacity} aktif · {x.selesai} selesai</span></div>
                    <div className="h-3.5 rounded-full border-2 border-ink bg-card overflow-hidden"><motion.div className="h-full" style={{ background: frac >= 1 ? '#D7191F' : frac >= 0.7 ? '#C98A1B' : '#2E7D4F' }} initial={{ width: 0 }} whileInView={{ width: `${frac * 100}%` }} viewport={{ once: true }} /></div>
                  </div>
                </div>
              )
            })}
          </div>
        </Panel>

        <Panel title="Tren mingguan" insight="Request masuk dan selesai per minggu (mulai Senin).">
          <div className="h-56">
            <ResponsiveContainer>
              <LineChart data={d.weekly.map((w) => ({ ...w, label: fmtDate(w.week, { year: false }) }))} margin={{ left: -20, right: 10, top: 10 }}>
                <CartesianGrid stroke="rgb(var(--ink) / .1)" vertical={false} />
                <XAxis dataKey="label" tick={{ fontSize: 12, fontWeight: 700, fill: 'rgb(var(--ink))' }} axisLine={false} tickLine={false} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: 'rgb(var(--muted))' }} axisLine={false} tickLine={false} />
                <Tooltip />
                <Line type="monotone" dataKey="masuk" name="Masuk" stroke="#D7191F" strokeWidth={3} dot={{ r: 5, stroke: '#1F1A1A', strokeWidth: 2 }} />
                <Line type="monotone" dataKey="selesai" name="Selesai" stroke="#2E7D4F" strokeWidth={3} dot={{ r: 5, stroke: '#1F1A1A', strokeWidth: 2 }} />
                <Line type="monotone" dataKey="urgent" name="Urgent" stroke="#C98A1B" strokeWidth={3} strokeDasharray="5 4" dot={{ r: 4 }} />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <div className="flex gap-4 text-xs font-bold mt-1">
            <span className="text-brand">● Masuk</span><span className="text-brand-green">● Selesai</span><span className="text-brand-amber">┄ Urgent</span>
          </div>
        </Panel>

        <Panel title="Lewat deadline" insight={d.overdue.length ? `${d.overdue.length} request perlu perhatian.` : 'Tidak ada yang lewat deadline.'}>
          <div className="space-y-2">
            {d.overdue.map((c) => (
              <Link key={c.id} to={`/r/${c.id}`} className="flex items-center justify-between gap-2 rounded-xl border-2 border-brand p-2.5 text-sm hover:bg-brand-tint/40">
                <div className="min-w-0"><div className="font-bold truncate">{c.code} · {c.title}</div><div className="text-muted font-semibold">{c.division} · {c.designerName || 'belum ada desainer'} · {c.status}</div></div>
                <span className="font-bold text-brand whitespace-nowrap">{fmtDate(c.deadlineFinal, { year: false })}</span>
              </Link>
            ))}
          </div>
        </Panel>
      </div>

      {pf && <Performance pf={pf} />}
    </div>
  )
}

// Lama pengerjaan: di bawah satu hari kerja tampil sebagai jam, selebihnya sebagai hari kerja.
const dur = (h, hpd) => (h === null || h === undefined ? '-' : h < 1 ? `${Math.round(h * 60)} menit` : h < hpd ? `${fmtNum(h, 1)} jam` : `${fmtNum(h / hpd, 1)} hari`)
const durTile = (h, hpd) => (h === null || h === undefined ? { value: null } : h < 1 ? { value: Math.round(h * 60), digits: 0, suffix: ' mnt' } : h < hpd ? { value: h, digits: 1, suffix: ' jam' } : { value: h / hpd, digits: 1, suffix: ' hari' })

function Stat({ label, value, warn }) {
  return (
    <div className={`rounded-xl border-2 border-ink px-2.5 py-2 ${warn ? 'bg-brand-tint text-brand-char' : 'bg-paper'}`}>
      <div className="font-display font-black text-xl leading-none tabular-nums">{value}</div>
      <div className="text-[11px] font-bold mt-1 leading-tight">{label}</div>
    </div>
  )
}

function Performance({ pf }) {
  const tm = pf.team
  const types = pf.perType
  const hpd = pf.hoursPerDay || 8
  const wh = pf.workHours || {}
  const DAY = ['', 'Senin', 'Selasa', 'Rabu', 'Kamis', 'Jumat', 'Sabtu', 'Minggu']
  const wd = pf.workDays || [1, 2, 3, 4, 5]
  const dayText = wd.length > 1 && wd[wd.length - 1] - wd[0] === wd.length - 1 ? `${DAY[wd[0]]}–${DAY[wd[wd.length - 1]]}` : wd.map((d) => DAY[d]).join(', ')
  const hari = (h) => dur(h, hpd)
  const timed = types.filter((x) => x.avgHours !== null)
  const scale = Math.max(1, ...timed.map((x) => Math.max(x.maxHours ?? x.avgHours, (x.minLeadDays || 0) * hpd)))
  const slowest = [...timed].sort((a, b) => b.avgHours - a.avgHours)[0]
  const over = timed.filter((x) => x.overSla)
  const insight = timed.length === 0
    ? 'Belum ada request selesai di periode ini, jadi lama pengerjaan belum bisa dihitung.'
    : `Paling lama: ${slowest.type} (${hari(slowest.avgHours)} kerja).` + (over.length ? ` ${over.length} jenis rata-ratanya melewati batas minimal pengajuan: ${over.map((x) => x.type.split(' / ')[0]).join(', ')}.` : ' Semua jenis masih di dalam batas minimal pengajuan.')
  return (
    <div className="mt-8">
      <h2 className="title-xl text-3xl md:text-4xl mb-1">Performa tim Creative</h2>
      <p className="text-sm font-semibold text-muted mb-4">Lama pengerjaan dihitung dalam jam kerja ({dayText} {wh.start}–{wh.end}{wh.breakStart ? `, istirahat ${wh.breakStart}–${wh.breakEnd}` : ''}; 1 hari kerja = {fmtNum(hpd, 1)} jam), dari brief diterima sampai file final diserahkan. Pekerjaan di luar jam itu dicatat sebagai lembur. Mengikuti periode di atas, semua divisi.</p>

      <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-3 mb-5">
        <Tile label="Rata-rata lama pengerjaan" {...durTile(tm.avgHours, hpd)} hint="jam kerja" tone="!bg-brand-sun text-brand-char" />
        <Tile label="Rata-rata ke draft pertama" {...durTile(tm.avgDraftHours, hpd)} hint="jam kerja" />
        <Tile label="Request dengan lembur" value={tm.overtimeRequests} hint={`${tm.overtimeActions} kali kirim di luar jam kerja`} tone={tm.overtimeRequests ? '!bg-brand-tint text-brand-char' : ''} />
        <Tile label="Selesai tepat waktu" value={tm.onTimePct} suffix="%" />
        <Tile label="Sekali jadi (tanpa revisi)" value={tm.sekaliJadiPct} suffix="%" />
        <Tile label="Rata-rata ronde revisi" value={tm.avgRevisi} digits={1} />
      </div>

      <div className="grid grid-cols-1 gap-4">
        <Panel title="Rata-rata lama pengerjaan per jenis request" insight={insight}>
          <div className="space-y-3 mb-4">
            {timed.map((x, i) => (
              <div key={x.type}>
                <div className="flex justify-between gap-2 text-sm font-bold"><span className="truncate">{x.type}</span><span className={`whitespace-nowrap ${x.overSla ? 'text-brand' : ''}`}>{hari(x.avgHours)}</span></div>
                <div className="relative h-5 rounded-full border-2 border-ink bg-card overflow-visible mt-0.5">
                  <motion.div className={`h-full rounded-full ${x.overSla ? 'bg-brand' : 'bg-brand-orange'}`} initial={{ width: 0 }} whileInView={{ width: `${Math.max(3, (x.avgHours / scale) * 100)}%` }} viewport={{ once: true }} transition={{ duration: 0.5, delay: i * 0.05 }} />
                  {x.minLeadDays != null && <span className="absolute -top-1.5 -bottom-1.5 w-1 bg-ink rounded" style={{ left: `calc(${((x.minLeadDays * hpd) / scale) * 100}% - 2px)` }} title={`Batas minimal pengajuan ${x.minLeadDays} hari kerja`} />}
                </div>
              </div>
            ))}
            {timed.length > 0 && <p className="text-xs font-semibold text-muted"><span className="inline-block w-1 h-3 bg-ink rounded align-middle mr-1.5" />Garis hitam = batas minimal hari kerja saat mengajukan (SLA). Batang merah = rata-rata melewati batas itu.</p>}
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-sm min-w-[640px]">
              <thead><tr className="text-left text-xs text-muted">{['Jenis request', 'Selesai / total', 'Rata-rata', 'Tercepat – terlama', 'Draft pertama', 'Batas SLA', 'Tepat waktu', 'Revisi', 'Lembur'].map((h) => <th key={h} className="py-2 pr-3 font-bold">{h}</th>)}</tr></thead>
              <tbody>
                {types.map((x) => (
                  <tr key={x.type} className="border-t border-ink/10 font-semibold">
                    <td className="py-2 pr-3">{x.type}</td>
                    <td className="tabular-nums">{x.selesai} / {x.total}</td>
                    <td className={`tabular-nums ${x.overSla ? 'text-brand font-extrabold' : ''}`}>{hari(x.avgHours)}</td>
                    <td className="tabular-nums">{x.minHours === null ? '-' : `${hari(x.minHours)} – ${hari(x.maxHours)}`}</td>
                    <td className="tabular-nums">{hari(x.avgDraftHours)}</td>
                    <td className="tabular-nums">{x.minLeadDays == null ? '-' : `${x.minLeadDays} hari`}</td>
                    <td className="tabular-nums">{pctTxt(x.onTimePct)}</td>
                    <td className="tabular-nums">{fmtNum(x.avgRevisi, 1)}</td>
                    <td className="tabular-nums">{x.overtimeRequests || '-'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {types.some((x) => x.selesai > 0 && x.selesai < 3) && <p className="text-xs font-semibold text-muted mt-2">Jenis dengan kurang dari 3 request selesai belum bisa dijadikan patokan.</p>}
        </Panel>

        {pf.scope !== 'none' && (
          <Panel title={pf.scope === 'self' ? 'Performa saya' : 'Performa per desainer'} insight={pf.scope === 'self' ? 'Hanya kamu dan Creative Lead yang melihat angka ini.' : 'Hanya Creative Lead dan Admin yang melihat semua desainer.'}>
            <div className="grid md:grid-cols-2 gap-3">
              {pf.perDesigner.map((x) => (
                <div key={x.id} className="rounded-2xl border-2 border-ink p-3 bg-card">
                  <div className="flex items-center gap-2.5 mb-2.5">
                    <Avatar user={x} size={40} />
                    <div className="min-w-0"><div className="font-display font-extrabold truncate">{x.name}</div><div className="text-xs font-semibold text-muted">{x.specialty} · {x.active}/{x.capacity} aktif sekarang</div></div>
                  </div>
                  <div className="grid grid-cols-3 gap-2">
                    <Stat label="Selesai / ditangani" value={`${x.selesai}/${x.total}`} />
                    <Stat label="Rata-rata lama pengerjaan" value={hari(x.avgHours)} />
                    <Stat label="Sampai draft pertama" value={hari(x.avgDraftHours)} />
                    <Stat label="Draft tepat waktu" value={pctTxt(x.draftOnTimePct)} warn={x.draftOnTimePct !== null && x.draftOnTimePct < 80} />
                    <Stat label="Final tepat waktu" value={pctTxt(x.onTimePct)} warn={x.onTimePct !== null && x.onTimePct < 80} />
                    <Stat label="Sekali jadi" value={pctTxt(x.sekaliJadiPct)} />
                    <Stat label="Rata-rata revisi" value={fmtNum(x.avgRevisi, 1)} />
                    <Stat label="Dikembalikan review internal" value={x.internalBounce} />
                    <Stat label="Request dengan lembur" value={x.overtimeRequests} warn={x.overtimeRequests > 0} />
                  </div>
                </div>
              ))}
            </div>
            {pf.perDesigner.length === 0 && <p className="font-semibold text-muted">Belum ada desainer terdaftar.</p>}
            <p className="text-xs font-semibold text-muted mt-3">Jumlah revisi dan lama pengerjaan juga dipengaruhi kelengkapan brief dan kecepatan pengaju merespons, jadi jangan dibaca sebagai nilai orangnya saja. Lembur = mulai, kirim hasil, atau serah terima di luar jam kerja.</p>
          </Panel>
        )}
      </div>
    </div>
  )
}
