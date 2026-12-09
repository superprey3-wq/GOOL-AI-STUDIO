import { useEffect, useState } from 'react'

const BASE = 'http://localhost:7860/gool'
const stages: Record<string, string> = { audio: 'Озвучка', refs: 'Персонажи', keyframes: 'Раскадровка', clips: 'Анимация', smooth: 'Улучшение видео', music: 'Музыка', edit: 'Монтаж' }
type Job = { status: string; stage: string; progress: number; log: string[]; id: string | null }

export default function GoolStudio() {
  const [episode, setEpisode] = useState('archive13')
  const [job, setJob] = useState<Job | null>(null)
  const [connectionError, setConnectionError] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [approved, setApproved] = useState(false)
  useEffect(() => {
    let alive = true
    const poll = async () => {
      try {
        const res = await fetch(BASE + '/status')
        if (!res.ok) throw new Error(`HTTP ${res.status}: ${await res.text()}`)
        const data = await res.json()
        if (alive) { setJob(data); setConnectionError('') }
      } catch (e) { if (alive) { setJob(null); setConnectionError(String(e)) } }
    }
    void poll()
    const timer = setInterval(poll, 2000)
    return () => { alive = false; clearInterval(timer) }
  }, [])
  async function action(path: string) {
    setBusy(true); setError('')
    try {
      const res = await fetch(BASE + path, { method: 'POST' })
      if (!res.ok) throw new Error(await res.text())
      const data = await res.json()
      if (path === '/approve-test-refs') setApproved(true)
      else setJob(data)
    } catch (e) { setError(String(e)) }
    finally { setBusy(false) }
  }
  const disabled = busy || !job || job.status === 'running'
  return <section className="h-full overflow-auto p-6 space-y-4">
    <h1 className="text-xl font-semibold">GOOL AI STUDIO — мультсериалы</h1>
    <p className="text-sm text-text-muted">Локальная генерация эпизода: от озвучки до MP4. Экспериментальный режим.</p>
    <select className="bg-bg-surface border border-border-subtle rounded p-2" value={episode} onChange={e => setEpisode(e.target.value)} disabled={disabled}>
      <option value="archive13">Архив 13 — серия 1, часть 1</option>
      <option value="relationships">Зверские отношения — серия 1</option>
    </select>
    <div className="flex flex-wrap gap-3">
      <button className="border border-border-subtle rounded px-4 py-2 disabled:opacity-50" disabled={disabled} onClick={() => void action('/approve-test-refs')}>{approved ? 'Образы сохранены' : 'Утвердить Кейна и Элис из теста'}</button>
      <button className="bg-accent text-white rounded px-4 py-2 disabled:opacity-50" disabled={disabled} onClick={() => void action('/start/' + episode)}>Создать мультфильм</button>
    </div>
    {!job && <p>Нет связи с модулем GOOL: {connectionError}</p>}
    {error && <p className="text-red-400 break-words">{error}</p>}
    {job && <div className="space-y-2">
      <p>{({idle:'Готов к запуску',running:'Генерация',done:'Готово',error:'Ошибка'} as Record<string,string>)[job.status]} · {stages[job.stage] || ''} · {job.progress}%</p>
      <progress className="w-full" max={100} value={job.progress}/>
      <pre className="text-xs whitespace-pre-wrap max-h-60 overflow-auto bg-bg-surface p-3 rounded">{job.log.join('\n')}</pre>
      {job.status === 'done' && <><video key={job.id} controls className="max-h-96 max-w-full" src={BASE + '/video?id=' + job.id}/><a className="underline" href={BASE + '/video?id=' + job.id} download="GOOL.mp4">Сохранить MP4</a></>}
    </div>}
  </section>
}
