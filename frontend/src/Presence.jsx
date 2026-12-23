import { useEffect, useState } from 'react'
import { useLocation } from 'react-router-dom'
import { api, useApp } from './lib.jsx'
import { Avatar, Modal } from './ui.jsx'

// Detak tiap 25 detik selama tab terlihat; server menganggap offline setelah 75 detik tanpa detak.
export function usePresence() {
  const { user } = useApp()
  const loc = useLocation()
  const [online, setOnline] = useState([])
  useEffect(() => {
    if (!user) { setOnline([]); return }
    let alive = true
    const beat = async () => {
      if (document.hidden) return
      try { const d = await api('/presence', { method: 'POST', body: { path: loc.pathname } }); if (alive) setOnline(d.online) } catch { /* coba lagi nanti */ }
    }
    beat()
    const id = setInterval(beat, 25000)
    document.addEventListener('visibilitychange', beat)
    return () => { alive = false; clearInterval(id); document.removeEventListener('visibilitychange', beat) }
  }, [user?.id, loc.pathname]) // eslint-disable-line react-hooks/exhaustive-deps
  return online
}

export function PresenceBar({ online, compact }) {
  const [open, setOpen] = useState(false)
  if (!online.length) return null
  const others = online.filter((o) => !o.me)
  return (
    <>
      <button onClick={() => setOpen(true)} aria-label={`${online.length} orang sedang online. Lihat siapa dan sedang membuka apa.`}
        className={compact ? 'inline-flex items-center gap-1.5 min-h-[44px] px-2 rounded-xl font-bold text-sm' : 'inline-flex items-center gap-2 min-h-[44px] pl-2 pr-3 rounded-full border-2 border-ink bg-card shadow-pop-sm font-bold text-sm'}>
        {!compact && (
          <span className="flex -space-x-2">
            {online.slice(0, 5).map((o) => <Avatar key={o.id} user={o} size={28} />)}
          </span>
        )}
        <span className="w-2.5 h-2.5 rounded-full bg-[#2ECC71] border border-ink pulse-soft" />
        {online.length} online
      </button>
      <Modal open={open} onClose={() => setOpen(false)} title={`Sedang online (${online.length})`}>
        <ul className="space-y-2">
          {online.map((o) => (
            <li key={o.id} className="flex items-center gap-3 rounded-xl border-2 border-ink p-2.5 bg-card">
              <span className="relative shrink-0"><Avatar user={o} size={38} /><span className="absolute -bottom-0.5 -right-0.5 w-3 h-3 rounded-full bg-[#2ECC71] border-2 border-ink" /></span>
              <span className="min-w-0">
                <span className="block font-bold truncate">{o.name}{o.me ? ' (kamu)' : ''}</span>
                <span className="block text-xs font-semibold text-muted truncate">{o.role} · {o.division}</span>
                <span className="block text-sm font-semibold">Sedang membuka: {o.label}</span>
              </span>
            </li>
          ))}
        </ul>
        <p className="text-xs font-semibold text-muted mt-3">{others.length === 0 ? 'Belum ada orang lain yang online. ' : ''}Daftar diperbarui tiap 25 detik. Orang dianggap online selama aplikasinya terbuka di layar. Daftar ini hanya terlihat oleh Creative Lead dan Admin.</p>
      </Modal>
    </>
  )
}
