import { createContext, useContext, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { AnimatePresence, motion } from 'framer-motion'
import { toast } from 'sonner'
import { AlarmClock, Ban, Bell, Repeat, CheckCheck, Eye, Flame, Inbox, PartyPopper, Pencil, Play, Sparkles, ThumbsUp, Undo2 } from 'lucide-react'
import { api, blip, fmtDate, fmtDateTime, useApp } from './lib.jsx'
import { Btn, Mascot, Modal, spring } from './ui.jsx'

const KIND = {
  'hasil-siap': { icon: ThumbsUp, tone: 'bg-[#BFE3FF]' },
  'revisi-selesai': { icon: Pencil, tone: 'bg-brand-tint' },
  selesai: { icon: PartyPopper, tone: 'bg-brand-sun' },
  'brief-baru': { icon: Inbox, tone: 'bg-brand-cream' },
  urgent: { icon: Flame, tone: 'bg-brand text-white' },
  ditugaskan: { icon: Play, tone: 'bg-brand-orange' },
  'review-internal': { icon: Eye, tone: 'bg-[#DCCBFF]' },
  'revisi-diminta': { icon: Pencil, tone: 'bg-brand-tint' },
  disetujui: { icon: ThumbsUp, tone: 'bg-[#C9F0D6]' },
  'brief-diterima': { icon: ThumbsUp, tone: 'bg-[#C9F0D6]' },
  'brief-dikembalikan': { icon: Undo2, tone: 'bg-brand-tint' },
  ditolak: { icon: Undo2, tone: 'bg-ink/20' },
  pengingat: { icon: AlarmClock, tone: 'bg-brand-sun' },
  dibatalkan: { icon: Ban, tone: 'bg-ink/20' },
  dialihkan: { icon: Repeat, tone: 'bg-brand-cream' },
}

// Kabar yang hanya perlu diketahui; sisanya menunggu tindakan penerimanya.
const INFO_KINDS = ['brief-diterima', 'selesai', 'ditolak', 'dibatalkan', 'dialihkan']

const Ctx = createContext(null)
export const useNotify = () => useContext(Ctx)

export function NotifyProvider({ children }) {
  const { user } = useApp()
  const nav = useNavigate()
  const [data, setData] = useState({ items: [], unread: 0 })
  const [open, setOpen] = useState(false)
  const [news, setNews] = useState(null)
  const [newsOpen, setNewsOpen] = useState(false)
  const [digest, setDigest] = useState(false) // kabar belum dibaca yang wajib dikonfirmasi tiap masuk
  const known = useRef(null)

  const load = async () => {
    if (!user) return
    try {
      const d = await api('/notifications')
      const ids = new Set(d.items.map((n) => n.id))
      if (known.current === null) {
        // pertama kali setelah masuk: rangkum yang belum dibaca
        // Tampil tiap masuk / tiap aplikasi dibuka di tab baru. Muat ulang di tab yang sama tidak mengulang,
        // kecuali ada kabar yang belum pernah ditampilkan.
        const key = `cr_digest_${user.id}`
        let seen = []
        try { seen = JSON.parse(sessionStorage.getItem(key) || '[]') } catch { /* abaikan */ }
        const unreadIds = d.items.filter((n) => !n.read).map((n) => n.id)
        if (unreadIds.some((i) => !seen.includes(i))) {
          setDigest(true); blip(user.prefs?.sound, 'ding')
          try { sessionStorage.setItem(key, JSON.stringify(unreadIds)) } catch { /* abaikan */ }
        }
      } else {
        d.items.filter((n) => !n.read && !known.current.has(n.id)).slice(0, 3).forEach((n) => {
          toast(n.title, { description: `${n.code} · ${n.body}`, icon: '🔔', duration: 8000, action: { label: 'Buka', onClick: () => openItem(n) } })
          blip(user.prefs?.sound, 'ding')
        })
      }
      known.current = ids
      setData(d)
    } catch { /* coba lagi di putaran berikutnya */ }
  }

  useEffect(() => {
    known.current = null
    setData({ items: [], unread: 0 })
    if (!user) return
    load()
    api('/changelog').then((c) => { setNews(c); if (c.unseen.length) setNewsOpen(true) }).catch(() => {})
    const id = setInterval(() => { if (!document.hidden) load() }, 30000)
    const vis = () => { if (!document.hidden) load() }
    document.addEventListener('visibilitychange', vis)
    return () => { clearInterval(id); document.removeEventListener('visibilitychange', vis) }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id])

  const markRead = async (body) => {
    try { setData(await api('/notifications/read', { method: 'POST', body })) } catch { /* abaikan */ }
  }
  const openItem = (n) => {
    setOpen(false); setDigest(false)
    if (!n.read) markRead({ ids: [n.id] })
    if (n.requestId) nav(`/r/${n.requestId}`)
  }
  const closeNews = async () => {
    setNewsOpen(false)
    if (news?.unseen.length) {
      try { await api('/changelog/seen', { method: 'POST' }); setNews((s) => ({ ...s, unseen: [] })) } catch { /* abaikan */ }
    }
  }
  const showNews = async () => {
    try { setNews(await api('/changelog')) } catch { /* pakai data lama */ }
    setNewsOpen(true)
  }

  const unreadItems = data.items.filter((n) => !n.read)
  const todo = unreadItems.filter((n) => !INFO_KINDS.includes(n.kind))
  const info = unreadItems.filter((n) => INFO_KINDS.includes(n.kind))
  const shown = news ? (news.unseen.length ? news.entries.filter((e) => news.unseen.includes(e.id)) : news.entries.slice(0, 5)) : []

  return (
    <Ctx.Provider value={{ unread: data.unread, openPanel: () => setOpen(true), markRead, showNews, reload: load, newsUnseen: news?.unseen.length || 0, markNewsSeen: () => setNews((s) => (s ? { ...s, unseen: [] } : s)) }}>
      {children}

      <Modal open={digest} locked onClose={() => setDigest(false)} title={`${unreadItems.length} kabar menunggu kamu`}>
        <p className="text-sm font-semibold text-muted mb-3">Halo {user?.name}. Ini yang terjadi sejak terakhir kamu masuk. Ketuk kabar untuk membuka request-nya.</p>
        {[['Perlu tindakan kamu', todo, 'bg-brand text-white'], ['Untuk diketahui', info, 'bg-brand-sun text-brand-char']].map(([label, list, tone]) => list.length > 0 && (
          <section key={label} className="mb-3">
            <h3 className="flex items-center gap-2 font-display font-extrabold mb-1.5"><span className={`chip ${tone}`}>{list.length}</span>{label}</h3>
            <ul className="space-y-2">
              {list.map((n) => {
                const k = KIND[n.kind] || { icon: Bell, tone: 'bg-card' }
                return (
                  <li key={n.id}>
                    <button onClick={() => openItem(n)} className="w-full text-left flex gap-3 rounded-xl border-2 border-ink p-3 bg-card min-h-[56px]">
                      <span className={`w-10 h-10 rounded-full border-2 border-ink flex items-center justify-center shrink-0 ${k.tone.includes('text-white') ? '' : 'text-brand-char'} ${k.tone}`}><k.icon size={18} /></span>
                      <span className="min-w-0">
                        <span className="block font-bold leading-snug">{n.title}</span>
                        <span className="block text-sm font-medium">{n.body}</span>
                        <span className="block text-xs text-muted font-semibold mt-0.5">{n.code} · {n.byName} · {fmtDateTime(n.at)}</span>
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
          </section>
        ))}
        {data.unread > unreadItems.length && <p className="text-xs font-semibold text-muted mb-3">Dan {data.unread - unreadItems.length} kabar lama lainnya di lonceng.</p>}
        <div className="sticky bottom-0 bg-card pt-2 -mb-1 space-y-2">
          <Btn kind="primary" className="w-full !min-h-[50px]" onClick={() => setDigest(false)}>Oke, sudah saya lihat</Btn>
          <button className="btn-ghost w-full text-sm" onClick={() => { markRead({}); setDigest(false) }}><CheckCheck size={16} /> Tandai semua sudah dibaca</button>
          <p className="text-[11px] font-semibold text-muted text-center">Kabar yang belum dibuka akan tampil lagi saat kamu masuk berikutnya.</p>
        </div>
      </Modal>

      <Modal open={open} onClose={() => setOpen(false)} title="Kabar untuk kamu">
        {data.items.length === 0 ? (
          <div className="text-center py-6">
            <div className="flex justify-center"><Mascot mood="senang" size={84} /></div>
            <p className="font-display font-extrabold text-lg mt-2">Belum ada kabar.</p>
            <p className="text-sm text-muted font-semibold">Kabar muncul setiap ada request yang menunggu tindakan kamu atau berubah status.</p>
          </div>
        ) : (
          <>
            {data.unread > 0 && <button onClick={() => markRead({})} className="btn-ghost !min-h-[40px] text-sm mb-2"><CheckCheck size={16} /> Tandai semua sudah dibaca</button>}
            <ul className="space-y-2">
              {data.items.map((n) => {
                const k = KIND[n.kind] || { icon: Bell, tone: 'bg-card' }
                return (
                  <li key={n.id}>
                    <button onClick={() => openItem(n)} className={`w-full text-left flex gap-3 rounded-xl border-2 border-ink p-3 ${n.read ? 'bg-card opacity-70' : 'bg-brand-sun/30'}`}>
                      <span className={`w-10 h-10 rounded-full border-2 border-ink flex items-center justify-center shrink-0 ${k.tone.includes('text-white') ? '' : 'text-brand-char'} ${k.tone}`}><k.icon size={18} /></span>
                      <span className="min-w-0">
                        <span className="flex items-center gap-2 font-bold leading-snug">{!n.read && <span className="w-2.5 h-2.5 rounded-full bg-brand shrink-0" aria-label="Belum dibaca" />}{n.title}</span>
                        <span className="block text-sm font-medium">{n.body}</span>
                        <span className="block text-xs text-muted font-semibold mt-0.5">{n.code} · {n.byName} · {fmtDateTime(n.at)}</span>
                      </span>
                    </button>
                  </li>
                )
              })}
            </ul>
          </>
        )}
      </Modal>

      <Modal open={newsOpen && !digest} onClose={closeNews} title="Yang baru di Creative Request">
        <div className="space-y-3">
          {shown.map((e, i) => (
            <motion.div key={e.id} initial={{ opacity: 0, y: 14 }} animate={{ opacity: 1, y: 0 }} transition={{ ...spring, delay: i * 0.06 }} className="rounded-xl border-2 border-ink p-3 bg-paper">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="sticker bg-brand-sun text-brand-char"><Sparkles size={13} /> {fmtDate(e.date)}</span>
                {news?.unseen.includes(e.id) && <span className="chip bg-brand text-white">Baru</span>}
              </div>
              <p className="font-display font-extrabold text-lg mt-1.5">{e.title}</p>
              <ul className="list-disc pl-5 text-sm font-medium space-y-0.5 mt-1">{e.items.map((it) => <li key={it}>{it}</li>)}</ul>
            </motion.div>
          ))}
          {shown.length === 0 && <p className="font-semibold text-muted">Belum ada info pembaruan.</p>}
          <Btn kind="primary" className="w-full" onClick={closeNews}>Oke, mengerti</Btn>
        </div>
      </Modal>
    </Ctx.Provider>
  )
}

export function BellButton({ className = '' }) {
  const n = useNotify()
  const { user } = useApp()
  if (!user || !n) return null
  return (
    <button onClick={n.openPanel} className={`relative inline-flex items-center justify-center w-11 h-11 rounded-xl ${className}`} aria-label={n.unread ? `Kabar, ${n.unread} belum dibaca` : 'Kabar'}>
      <motion.span key={n.unread} animate={n.unread ? { rotate: [0, -18, 14, -8, 0] } : { rotate: 0 }} transition={{ duration: 0.6 }}><Bell size={22} /></motion.span>
      <AnimatePresence>
        {n.unread > 0 && (
          <motion.span initial={{ scale: 0 }} animate={{ scale: 1 }} exit={{ scale: 0 }} className="absolute -top-0.5 -right-0.5 min-w-[20px] h-5 px-1 rounded-full bg-brand-sun text-brand-char border-2 border-ink text-[11px] font-extrabold flex items-center justify-center">{n.unread > 9 ? '9+' : n.unread}</motion.span>
        )}
      </AnimatePresence>
    </button>
  )
}
