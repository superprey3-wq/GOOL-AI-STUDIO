import { useEffect, useRef, useState } from 'react'
import type { PointerEvent } from 'react'

const BASE = 'http://localhost:7860/gool'
const stages: Record<string, string> = { script: 'Сценарий', audio: 'Озвучка', refs: 'Персонажи', keyframes: 'Раскадровка', clips: 'Анимация', smooth: 'Улучшение видео', music: 'Музыка', edit: 'Монтаж' }
type Job = { frame_error?: string; status: string; stage: string; progress: number; log: string[]; id: string | null; elapsed_seconds?: number; stage_seconds?: number; repair_source?: string; target_seconds?: number; estimated_video_seconds?: number; script?: {id:string;title:string;target_seconds:number;continuity_summary?:string;scenes:{prompt:string;lines:{speaker?:string;text?:string}[]}[]} }

function editingDraft(raw: string): NonNullable<Job["script"]> | null { try { return JSON.parse(raw) } catch { return null } }

function StudioPlayer({src, fps, onMark}: {src:string; fps:number; onMark?:(time:number,end:boolean)=>void}) {
  const video = useRef<HTMLVideoElement>(null)
  const [time,setTime] = useState(0)
  const [duration,setDuration] = useState(0)
  const [error,setError] = useState('')
  function seek(t:number) { if(video.current && Number.isFinite(video.current.duration)) video.current.currentTime=Math.max(0,Math.min(video.current.duration,t)) }
  return <div className="rounded border border-border-subtle p-3 space-y-2 bg-black text-white">
    <video ref={video} controls playsInline preload="metadata" className="w-full object-contain" style={{height:'min(60vh, 640px)'}} src={src} onLoadedMetadata={e=>setDuration(e.currentTarget.duration)} onTimeUpdate={e=>setTime(e.currentTarget.currentTime)} onError={()=>setError('Не удалось воспроизвести видео. Проверьте доступность файла и кодек MP4.')}/>
    {error && <p className="text-red-400">{error}</p>}
    <input aria-label="Временная шкала" type="range" className="w-full" min={0} max={duration || 0} step={0.01} value={time} onChange={e=>seek(Number(e.target.value))}/>
    <div className="flex flex-wrap gap-2 items-center">
      <span>{time.toFixed(2)} / {duration.toFixed(2)} сек.</span>
      <button className="border rounded p-2" onClick={()=>{video.current?.pause();seek(time-1/fps)}}>− кадр</button>
      <button className="border rounded p-2" onClick={()=>{video.current?.pause();seek(time+1/fps)}}>+ кадр</button>
      <button className="border rounded p-2" onClick={()=>{void video.current?.requestFullscreen().catch(e=>setError(String(e)))}}>На весь экран</button>
      {onMark && <><button className="border rounded p-2" onClick={()=>onMark(time,false)}>Начало фрагмента</button><button className="border rounded p-2" onClick={()=>onMark(time,true)}>Конец фрагмента</button></>}
    </div>
    <p className="text-xs">Шаг кадра рассчитан по выбранному FPS.</p>
  </div>
}

type DirectorNotes = {camera:string;lighting:string;wardrobe:string;location_id:string}
function DirectorPanel({initial,locations,busy,onSave}: {initial?:DirectorNotes;locations:Record<string,string>;busy:boolean;onSave:(notes:DirectorNotes & {location_description:string})=>Promise<void>}) {
  const [notes,setNotes]=useState<DirectorNotes>(initial||{camera:'',lighting:'',wardrobe:'',location_id:''})
  const [description,setDescription]=useState(locations[notes.location_id]||'')
  const [saved,setSaved]=useState(false)
  const fields: [keyof DirectorNotes,string][]=[['camera','Камера и ракурс'],['lighting','Освещение'],['wardrobe','Одежда'],['location_id','Название постоянной локации']]
  return <details className="border rounded p-2"><summary>Режиссёрские настройки</summary>
    {fields.map(([key,label])=><label key={key} className="block text-xs">{label}<input className="block w-full bg-bg-surface border rounded p-1" maxLength={1000} value={notes[key]} onChange={e=>{const value=e.target.value;setNotes(old=>({...old,[key]:value}));if(key==='location_id')setDescription(locations[value]||'');setSaved(false)}}/></label>)}
    <label className="block text-xs">Выбрать сохранённую локацию<select className="block w-full bg-bg-surface border rounded" value={Object.prototype.hasOwnProperty.call(locations,notes.location_id)?notes.location_id:''} onChange={e=>{const value=e.target.value;setNotes(old=>({...old,location_id:value}));setDescription(locations[value]||'');setSaved(false)}}><option value="">Новая / без локации</option>{Object.keys(locations).map(k=><option key={k}>{k}</option>)}</select></label>
    <textarea className="block w-full bg-bg-surface border rounded p-1" maxLength={2000} placeholder="Постоянные детали интерьера (лучше по-английски)" value={description} onChange={e=>{setDescription(e.target.value);setSaved(false)}}/>
    <button className="border rounded p-1" disabled={busy||!!notes.location_id.trim()&&!description.trim()} onClick={()=>{void onSave({...notes,location_description:description}).then(()=>setSaved(true)).catch(()=>setSaved(false))}}>Сохранить настройки</button>
    <p className="text-xs">{saved?'Сохранено. Перегенерируйте кадр.':'Настройки применяются при следующей генерации кадра и анимации.'}</p>
  </details>
}

function RegionRepair({src, busy, cast, onRepair}: {src:string;busy:boolean;cast:{key:string;name:string}[];onRepair:(payload:{prompt:string;region:number[];character:string|null})=>void}) {
  const [start,setStart]=useState<number[]|null>(null)
  const [region,setRegion]=useState<number[]|null>(null)
  const [prompt,setPrompt]=useState('')
  const [character,setCharacter]=useState('')
  function point(e: PointerEvent<HTMLDivElement>) {
    const b=e.currentTarget.getBoundingClientRect()
    return [Math.max(0,Math.min(1,(e.clientX-b.left)/b.width)),Math.max(0,Math.min(1,(e.clientY-b.top)/b.height))]
  }
  function update(a:number[],b:number[]) {setRegion([Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[0],b[0]),Math.max(a[1],b[1])])}
  return <details className="border rounded p-2"><summary>Исправить область кадра</summary>
    <p className="text-xs">Выделите прямоугольник мышью.</p>
    <div className="relative select-none" style={{touchAction:'none'}} onPointerDown={e=>{if(busy)return;e.currentTarget.setPointerCapture(e.pointerId);const p=point(e);setStart(p);update(p,p)}} onPointerMove={e=>{if(start)update(start,point(e))}} onPointerUp={e=>{if(start)update(start,point(e));setStart(null)}} onPointerCancel={()=>setStart(null)}>
      <img src={src} draggable={false} className="block w-full" alt="Выделение области"/>
      {region && <div className="absolute border-2 border-yellow-400 pointer-events-none" style={{left:region[0]*100+'%',top:region[1]*100+'%',width:(region[2]-region[0])*100+'%',height:(region[3]-region[1])*100+'%'}}/>}
    </div>
    <textarea className="block w-full bg-bg-surface border rounded p-2" placeholder="Что должно быть в выделенной области (лучше по-английски)" value={prompt} onChange={e=>setPrompt(e.target.value)}/>
    <select className="bg-bg-surface border rounded p-2" value={character} onChange={e=>setCharacter(e.target.value)}><option value="">Без эталона</option>{cast.map(c=><option key={c.key} value={c.key}>{c.name}</option>)}</select>
    <button className="border rounded p-2" disabled={busy||!prompt.trim()||!region||region[2]-region[0]<0.03||region[3]-region[1]<0.03} onClick={()=>{if(region)onRepair({prompt,region,character:character||null})}}>Исправить выделенное</button>
  </details>
}

export default function GoolStudio() {
  const [hostMode,setHostMode]=useState(true)
  const [hostDate,setHostDate]=useState('2026-12-13')
  const [hostText,setHostText]=useState('')
  const [transcript,setTranscript]=useState('')
  const [hostVoice,setHostVoice]=useState<File|null>(null)
  const [hostStatus,setHostStatus]=useState<{portrait_ready:boolean;voice_ready:boolean;transcript?:string}|null>(null)
  const [hostRevision,setHostRevision]=useState(0)
  const [sergeyFrame,setSergeyFrame]=useState<File|null>(null)
  const [valeraFrame,setValeraFrame]=useState<File|null>(null)
  async function renderPreview() {
    if (!sergeyFrame || !valeraFrame) return
    const frames = new FormData()
    frames.append('first',sergeyFrame)
    frames.append('second',valeraFrame)
    setBusy(true);setError('')
    try {
      const r=await fetch(BASE+'/presenter/preview',{method:'POST',headers:{'X-Gool-Studio':'presenter-preview'},body:frames})
      const data=await r.json()
      if(!r.ok)throw new Error(typeof data.detail==='string' ? data.detail : 'Не удалось запустить пробный фрагмент.')
      setJob(data)
    } catch(e) {setError(String(e))} finally {setBusy(false)}
  }
  useEffect(()=>{fetch(BASE+'/presenter').then(r=>r.json()).then(data=>{setHostStatus(data);setTranscript(data.transcript||'')}).catch(e=>setError(String(e)))},[hostRevision])
  async function hostUpload(path:string,file:File) {
    setBusy(true);setError('')
    try {const r=await fetch(BASE+path,{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file});if(!r.ok)throw new Error(await r.text());setHostRevision(v=>v+1)}catch(e){setError(String(e))}finally{setBusy(false)}
  }
  const [episode, setEpisode] = useState('archive13')
  const [job, setJob] = useState<Job | null>(null)
  const [connectionError, setConnectionError] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [approved, setApproved] = useState(false)
  const [characters,setCharacters] = useState<{key:string;name:string;series:string;description:string;approved:boolean;candidate:boolean}[]>([])
  const [characterDescriptions,setCharacterDescriptions] = useState<Record<string,string>>({})
  const [castRevision,setCastRevision] = useState(0)
  useEffect(()=>{
    fetch(BASE+'/characters').then(async r=>{if(!r.ok)throw new Error(await r.text());return r.json()}).then(data=>{setCharacters(data);setCastRevision(v=>v+1)}).catch(e=>setError(String(e)))
  },[job?.status,busy])
  const [review, setReview] = useState(true)
  const [aspect, setAspect] = useState('9:16')
  const [intro, setIntro] = useState(true)
  const [resolution, setResolution] = useState('1080')
  const [fps, setFps] = useState('24')
  const [duration,setDuration] = useState('30')
  const [idea,setIdea] = useState('')
  const [scriptText,setScriptText] = useState('')
  const draft = editingDraft(scriptText)
  function patchDraft(change: (d: NonNullable<Job["script"]>) => void) {
    const d = editingDraft(scriptText); if (!d) return; change(d); setScriptText(JSON.stringify(d))
  }
  const [editingScript,setEditingScript] = useState(false)
  async function saveScript() {
    if (!job?.script) return
    setBusy(true); setError('')
    try {
      const revised = JSON.parse(scriptText)
      const res = await fetch(BASE+'/scripts/'+job.script.id,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(revised)})
      if (!res.ok) throw new Error(await res.text())
      setJob(await res.json()); setEditingScript(false)
    } catch(e) {setError(String(e))} finally {setBusy(false)}
  }
  const [largeFrames,setLargeFrames] = useState(false)
  const reviewPanel = useRef<HTMLDivElement>(null)
  useEffect(() => { if (job?.status === 'review') reviewPanel.current?.scrollIntoView({block:'start',behavior:'smooth'}) }, [job?.status,job?.id])
  const [frames, setFrames] = useState<{number: number; prompt: string; digest: string|null; director?:DirectorNotes; locations?:Record<string,string>; review?: {verdict:string; reasons:string[]}|null}[]>([])
  const [reviewReasons,setReviewReasons] = useState<Record<number,string>>({})
  async function saveVerdict(frame: typeof frames[number], verdict:string) {
    setBusy(true); setError('')
    try {
      const res=await fetch(BASE+'/frames/'+frame.number+'/verdict',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({digest:frame.digest,verdict,reasons:verdict==='wrong'?[reviewReasons[frame.number]||'other']:[]})})
      if(!res.ok) throw new Error(await res.text())
      const review=await res.json(); setFrames(old=>old.map(f=>f.number===frame.number&&f.digest===frame.digest?{...f,review}:f))
    } catch(e) {setError(String(e))} finally {setBusy(false)}
  }
  const [revision, setRevision] = useState(0)
  const [descriptions, setDescriptions] = useState<Record<number,string>>({})
  const [projects, setProjects] = useState<{id:string;modified:number;editable?:boolean}[]>([])
  const [selectedProject, setSelectedProject] = useState("")
  const [repairStart, setRepairStart] = useState("0")
  const [repairEnd, setRepairEnd] = useState("2")
  const [replacement, setReplacement] = useState<File | null>(null)
  async function importVideo(file: File) {
    setBusy(true); setError("")
    try {
      const res = await fetch(BASE + "/projects/import", {method:"POST", headers:{"Content-Type":"application/octet-stream"}, body:file})
      if (!res.ok) throw new Error(await res.text())
      const data = await res.json()
      const library = await fetch(BASE + "/projects")
      if (!library.ok) throw new Error(await library.text())
      setProjects(await library.json()); setSelectedProject(data.id)
    } catch(e) {setError(String(e))} finally {setBusy(false)}
  }
  async function repairVideo() {
    if (!replacement || !selectedProject) return
    setBusy(true); setError("")
    try {
      const res = await fetch(BASE + "/projects/" + selectedProject + "/repair?start=" + encodeURIComponent(repairStart) + "&end=" + encodeURIComponent(repairEnd), {method:"POST", headers:{"Content-Type":"application/octet-stream"}, body:replacement})
      if (!res.ok) throw new Error(await res.text())
      setJob(await res.json())
    } catch(e) {setError(String(e))} finally {setBusy(false)}
  }
  useEffect(() => {
    fetch(BASE + "/projects").then(r => { if (!r.ok) throw new Error("Не удалось открыть библиотеку"); return r.json() }).then(setProjects).catch(e => setError(String(e)))
  }, [job?.status])
  useEffect(() => {
    if (job?.status !== 'review') return
    let alive = true
    fetch(BASE + '/frames').then(async res => { if (!res.ok) throw new Error(await res.text()); return res.json() }).then(data => { if (alive) { setFrames(data); setDescriptions({}); setRevision(v => v + 1) } }).catch(e => { if (alive) setError(String(e)) })
    return () => { alive = false }
  }, [job?.status, job?.id])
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
  async function action(path: string, body?: object) {
    setBusy(true); setError('')
    try {
      const res = await fetch(BASE + path, { method: 'POST', ...(body ? {headers: {'Content-Type':'application/json'}, body: JSON.stringify(body)} : {}) })
      if (!res.ok) throw new Error(await res.text())
      const data = await res.json()
      if (path === '/approve-test-refs') setApproved(true)
      else setJob(data)
    } catch (e) { setError(String(e)) }
    finally { setBusy(false) }
  }
  async function uploadFrame(number: number, file: File) {
    setBusy(true); setError('')
    try {
      const res = await fetch(BASE + '/frames/' + number + '/image', {method:'PUT', headers:{'Content-Type':'application/octet-stream'}, body:file})
      if (!res.ok) throw new Error(await res.text())
      setRevision(v => v + 1)
    } catch(e) { setError(String(e)) }
    finally { setBusy(false) }
  }
  const disabled = busy || !job || (job.status === 'running' || job.status === 'review')
  const quality = "?review=" + review + "&aspect=" + encodeURIComponent(aspect) + "&intro=" + intro + "&resolution=" + resolution + "&fps=" + fps
  if(hostMode) return <section className="h-full overflow-auto p-6 space-y-4" style={{colorScheme:"dark"}}>
    <h1 className="text-xl font-semibold">GOOL AI STUDIO — Звёзды с Сергеем</h1>
    <button className="border rounded p-2" onClick={()=>setHostMode(false)}>Мультсериалы и редактор</button>
    <p>Первый режим: озвученный вертикальный видеомакет. Анимация губ пока не подключена.</p>
    <label className="block">Образ ведущего <input type="file" accept="image/*" disabled={disabled} onChange={e=>{const f=e.target.files?.[0];if(f)void hostUpload('/presenter/portrait',f)}}/></label>
    {hostStatus?.portrait_ready&&<img className="max-h-80 object-contain" src={BASE+'/presenter/portrait?v='+hostRevision}/>}
    <label className="block">Запись голоса <input type="file" accept="audio/*" onChange={e=>setHostVoice(e.target.files?.[0]||null)}/></label>
    <textarea className="w-full bg-bg-surface border rounded p-2" placeholder="Точный текст записи голоса" value={transcript} onChange={e=>setTranscript(e.target.value)}/>
    <button className="border rounded p-2" disabled={disabled||!hostVoice||!transcript.trim()} onClick={()=>{if(hostVoice)void hostUpload('/presenter/voice?transcript='+encodeURIComponent(transcript),hostVoice)}}>Сохранить голос</button>
    {hostStatus?.voice_ready&&<audio controls src={BASE+'/presenter/voice?v='+hostRevision}/>}
    <label className="block">Дата выпуска <input type="date" value={hostDate} onChange={e=>setHostDate(e.target.value)}/></label>
    <textarea className="w-full bg-bg-surface border rounded p-2" rows={12} placeholder="Текст гороскопа или поздравления" value={hostText} onChange={e=>setHostText(e.target.value)}/>
    <button className="border rounded p-3" disabled={disabled||!hostStatus?.portrait_ready||!hostStatus?.voice_ready||!hostText.trim()||!hostDate} onClick={()=>void action('/presenter/render',{text:hostText,date:hostDate})}>Создать выпуск (макет)</button>
    <button className="border rounded p-3" disabled={disabled||!hostStatus?.voice_ready||!hostText.trim()||!hostDate} onClick={()=>void action('/presenter/render',{text:hostText,date:hostDate,audio_only:true})}>Прослушать озвучку</button>
    <div className="border rounded p-3 space-y-2">
      <h2 className="font-semibold">Пробный фрагмент LTX</h2>
      <p className="text-sm">Два отдельных кадра: Сергей идёт к знакам зодиака, Валера поднимает банку. Студия использует готовые реплики 7 и 8 и сохраняет ролик отдельно. Нужен уже запущенный сервер LTX первого выпуска; собирать схему в ComfyUI не надо.</p>
      <label className="block">Кадр 7: Сергей, общий план <input type="file" accept="image/png,image/jpeg" disabled={disabled} onChange={e=>setSergeyFrame(e.target.files?.[0]||null)}/></label>
      <label className="block">Кадр 8: Валера с банкой, ближе <input type="file" accept="image/png,image/jpeg" disabled={disabled} onChange={e=>setValeraFrame(e.target.files?.[0]||null)}/></label>
      <button className="border rounded p-3" disabled={disabled||!sergeyFrame||!valeraFrame} onClick={()=>void renderPreview()}>Собрать пробный фрагмент</button>
    </div>
    <p>{job?.status} {job?.progress}%</p>
    {(error||connectionError)&&<p className="text-red-400">{error||connectionError}</p>}
    <pre className="whitespace-pre-wrap">{job?.log.join('\n')}</pre>
    {job?.status==='done'&&job.stage==='audio'&&<audio controls src={BASE+'/presenter/generated-audio/'+job.id}/>}
    {job?.status==='done'&&job.stage!=='audio'&&<StudioPlayer fps={24} src={BASE+'/video?v='+job.id}/>}
  </section>
  return <section className="h-full overflow-auto p-6 space-y-4" style={{colorScheme:"dark"}}>
    <button className="border rounded p-2" onClick={()=>setHostMode(true)}>Звёзды с Сергеем</button>
    <h1 className="text-xl font-semibold">GOOL AI STUDIO — мультсериалы</h1>
    <p className="text-sm text-text-muted">Локальная генерация эпизода: от озвучки до MP4. Экспериментальный режим.</p>
    <div className="grid grid-cols-2 gap-3">
      {[['archive13','Архив 13','Мистический детектив'],['relationships','Зверские отношения','Романтическая комедия']].map(([id,title,desc]) => <button key={id} disabled={disabled} onClick={() => setEpisode(id)} aria-pressed={episode === id} className={'text-left rounded border p-4 ' + (episode === id ? 'border-accent' : 'border-border-subtle')}><strong>{title}</strong><p className="text-sm text-text-muted">{desc}</p></button>)}
    </div>
    <div className="border rounded p-4 space-y-3">
      <h2 className="font-semibold">Персонажи мультсериала</h2>
      <div className="grid grid-cols-2 gap-3">
        {characters.filter(c=>c.series===episode).map(c=><div key={c.key} className="border rounded p-3 space-y-2">
          <strong>{c.name}</strong><p>{c.approved?'Утверждён':c.candidate?'Ожидает утверждения':'Образ отсутствует'}</p>
          {(c.approved||c.candidate)&&<img className="w-full object-contain max-h-80" src={BASE+'/characters/'+c.key+'/image?approved='+c.approved+'&v='+castRevision} alt={c.name}/>}
          {c.approved&&<button className="border rounded p-2" disabled={disabled} onClick={()=>void action('/characters/'+c.key+'/unapprove')}>Отменить утверждение</button>}
          {!c.approved&&<><label className="block">Описание внешности (лучше по-английски)<textarea className="block w-full bg-bg-surface border rounded p-2" rows={4} disabled={disabled} value={characterDescriptions[c.key]??c.description} onChange={e=>setCharacterDescriptions(prev=>({...prev,[c.key]:e.target.value}))}/></label><button className="border rounded p-2" disabled={disabled} onClick={()=>void action('/characters/'+c.key+'/generate',{description:characterDescriptions[c.key]??c.description})}>{c.candidate?'Другой вариант':'Создать образ'}</button>{c.candidate&&<button className="border rounded p-2" disabled={disabled} onClick={()=>void action('/characters/'+c.key+'/approve')}>Утвердить образ</button>}</>}
        </div>)}
      </div>
    </div>
    <label className="block space-y-1"><span>Формат публикации</span>
      <select className="block bg-bg-surface border border-border-subtle rounded p-2" value={aspect} disabled={disabled} onChange={e => setAspect(e.target.value)}>
        <option value="9:16">9:16 — Reels, Shorts, Telegram (1080 × 1920)</option>
        <option value="16:9">16:9 — YouTube, Telegram (1920 × 1080)</option>
        <option value="1:1">1:1 — квадрат (1080 × 1080)</option>
      </select>
    </label>
    <div className="flex flex-wrap gap-4">
      <label>Разрешение <select className="bg-bg-surface border rounded p-2" disabled={disabled} value={resolution} onChange={e => setResolution(e.target.value)}>{['480','720','1080'].map(v => <option key={v}>{v}</option>)}</select></label>
      <label>FPS <select className="bg-bg-surface border rounded p-2" disabled={disabled} value={fps} onChange={e => setFps(e.target.value)}>{['24','30','48','60'].map(v => <option key={v}>{v}</option>)}</select></label>
    </div>
    {episode === 'archive13' && <label className="flex gap-2 items-center"><input type="checkbox" checked={intro} disabled={disabled} onChange={e => setIntro(e.target.checked)}/>Заставка «Архив 13» (5 секунд)</label>}
    <label className="flex gap-2 items-center"><input type="checkbox" checked={review} disabled={disabled} onChange={e => setReview(e.target.checked)}/>Режиссёрский режим — проверить кадры перед анимацией</label>
    <select className="bg-bg-surface border border-border-subtle rounded p-2" value={episode} onChange={e => setEpisode(e.target.value)} disabled={disabled}>
      <option value="archive13">Архив 13 — серия 1, часть 1</option>
      <option value="relationships">Зверские отношения — серия 1</option>
    </select>
    <div className="flex flex-wrap gap-3">
      {episode==="archive13" && <button className="border border-border-subtle rounded px-4 py-2 disabled:opacity-50" disabled={disabled} onClick={() => void action('/approve-test-refs')}>{approved ? 'Образы сохранены' : 'Утвердить Кейна и Элис из теста'}</button>}
      <button className="bg-accent text-white rounded px-4 py-2 disabled:opacity-50" disabled={disabled} onClick={() => void action('/start/' + episode + '?review=' + review + '&aspect=' + encodeURIComponent(aspect) + '&intro=' + intro + '&resolution=' + resolution + '&fps=' + fps)}>Создать мультфильм</button>
    </div>
    <div className="border rounded p-4 space-y-3">
      <h2 className="font-semibold">Сценарист — продолжение сюжета</h2>
      <label>Целевая длительность без заставки <select disabled={disabled} value={duration} onChange={e=>setDuration(e.target.value)}>{[15,30,60,120,180,300,600].map(v=><option key={v} value={v}>{v} сек.</option>)}</select></label>
      <textarea className="block w-full border rounded p-2 bg-bg-surface" value={idea} onChange={e=>setIdea(e.target.value)} placeholder="Пожелания к сюжету" disabled={disabled}/>
      <button disabled={disabled} className="border rounded px-4 py-2" onClick={()=>void action("/scripts/draft?series="+episode+"&seconds="+duration,{idea})}>Создать сценарий с учётом памяти</button>
      {job?.status==="script_ready" && job.script && <div className="space-y-2">
        <h3>{job.script.title} — цель {job.script.target_seconds} сек.</h3>
        {job.script.scenes.map((sc,i)=><div key={i} className="border rounded p-2"><p>Сцена {i+1}: {sc.prompt}</p>{sc.lines.map((line,j)=><p key={j}>{line.speaker}: {line.text}</p>)}</div>)}
        <p>{job.script.continuity_summary}</p>
        <button disabled={busy} onClick={()=>{setScriptText(JSON.stringify(job.script,null,2));setEditingScript(true)}} className="border rounded px-3 py-2">Редактировать сценарий</button>
        {editingScript && <div>{draft && <div className="space-y-3"><label>Название<input className="block w-full border rounded p-2 bg-bg-surface" value={draft.title} onChange={e=>patchDraft(d=>{d.title=e.target.value})}/></label>{draft.scenes.map((sc,i)=><div key={i} className="border rounded p-3"><strong>Сцена {i+1}</strong><textarea className="block w-full border rounded p-2 bg-bg-surface" value={sc.prompt} onChange={e=>patchDraft(d=>{d.scenes[i].prompt=e.target.value})}/>{sc.lines.map((line,j)=><label key={j} className="block">{line.speaker || "Звуковой эффект"}{line.text !== undefined && <textarea className="block w-full border rounded p-2 bg-bg-surface" value={line.text} onChange={e=>patchDraft(d=>{d.scenes[i].lines[j].text=e.target.value})}/>}</label>)}</div>)}<label>Память сюжета<textarea className="block w-full border rounded p-2 bg-bg-surface" value={draft.continuity_summary || ""} onChange={e=>patchDraft(d=>{d.continuity_summary=e.target.value})}/></label></div>}<button disabled={busy} onClick={()=>void saveScript()}>Проверить и сохранить</button><button disabled={busy} onClick={()=>setEditingScript(false)}>Отмена</button></div>}
        <button disabled={busy || editingScript} className="bg-accent text-white rounded px-4 py-2" onClick={()=>void action("/scripts/"+job.script!.id+"/render"+quality)}>Утвердить сценарий и создать мультфильм</button>
      </div>}
    </div>
    {!job && <p>Нет связи с модулем GOOL: {connectionError}</p>}
    {error && <p className="text-red-400 break-words">{error}</p>}
    {job && <div className="space-y-2">
      <p>{({idle:'Готов к запуску',running:'Генерация',done:'Готово',review:'Ожидает утверждения кадров',script_ready:'Сценарий готов',error:'Ошибка'} as Record<string,string>)[job.status]} · {stages[job.stage] || ''} · {job.progress}%</p>
      {job.status === "running" ? <p className="text-sm">С начала задания: {Math.floor((job.elapsed_seconds ?? 0)/60)} мин {(job.elapsed_seconds ?? 0)%60} сек · текущий этап: {job.stage_seconds ?? 0} сек</p> : job.status === "review" ? <p className="text-sm">Генерация приостановлена. Ожидается проверка кадров пользователем.</p> : null}
      {job.status === 'running' && job.progress > 0 && <p className="text-xs">Грубая оценка остатка по завершённым этапам: {Math.ceil((job.elapsed_seconds ?? 0)*(100-job.progress)/job.progress/60)} мин (этапы имеют разную длительность)</p>}
      {job.target_seconds != null && job.estimated_video_seconds != null && <p>Цель: {job.target_seconds} сек. · по озвучке: {job.estimated_video_seconds} сек. (без заставки)</p>}
      <progress className="w-full" max={100} value={job.progress}/>
      <pre className="text-xs whitespace-pre-wrap max-h-60 overflow-auto bg-bg-surface p-3 rounded">{job.log.join('\n')}</pre>
      {job.status === 'error' && job.id && ['clips','smooth','music','edit'].includes(job.stage) && <button disabled={busy} className="border rounded px-4 py-2" onClick={()=>void action('/retry-render')}>Продолжить после ошибки</button>}
      {job.status === 'review' && <div ref={reviewPanel} className="space-y-3">
        {job.frame_error && <p className="text-red-400">{job.frame_error}</p>}
        <h2 className="font-semibold">Проверьте раскадровку</h2><label className="flex gap-2"><input type="checkbox" checked={largeFrames} onChange={e=>setLargeFrames(e.target.checked)}/>Увеличенные кадры</label><label className="flex gap-2"><input type="checkbox" checked={intro} onChange={e=>setIntro(e.target.checked)}/>Добавить заставку «Архив 13» (5 секунд)</label>
        <p>Контроль качества: принято {frames.filter(f=>f.review?.verdict==='approved').length} · брак {frames.filter(f=>f.review?.verdict==='wrong').length} · не проверено {frames.filter(f=>!f.review).length}</p>
        <div className="grid grid-cols-2 lg:grid-cols-3 gap-3">
          {frames.map(frame => <article key={frame.number} className="border border-border-subtle rounded p-2 space-y-2">
            <img className="w-full object-contain" style={{maxHeight:largeFrames?400:150}} onError={e=>{e.currentTarget.alt="Не удалось загрузить кадр "+frame.number}} src={BASE + '/frames/' + frame.number + '?v=' + revision} alt={'Кадр ' + frame.number}/>
            <p>Сцена {frame.number} — {frame.review?.verdict==='approved'?'Принят':frame.review?.verdict==='wrong'?'Брак: '+frame.review.reasons.join(', '):'Не проверен'}</p>
            <div className="flex flex-wrap gap-2"><button disabled={busy||!frame.digest} className="border rounded p-1" onClick={()=>void saveVerdict(frame,'approved')}>Кадр принят</button>
            <select className="bg-bg-surface border rounded" value={reviewReasons[frame.number]||'other'} onChange={e=>setReviewReasons(old=>({...old,[frame.number]:e.target.value}))}>{Object.entries({identity:'Внешность',anatomy:'Анатомия',outfit:'Одежда',location:'Локация',pose:'Поза',other:'Другое'}).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select>
            <button disabled={busy||!frame.digest} className="border rounded p-1" onClick={()=>void saveVerdict(frame,'wrong')}>Отметить брак</button></div>
            <label className="block text-xs">Заменить своим изображением<input type="file" accept="image/png,image/jpeg,image/webp" disabled={busy} onChange={e => { const file = e.target.files?.[0]; if(file) void uploadFrame(frame.number,file) }}/></label>
            <label className="block text-xs">Описание кадра<textarea className="block w-full bg-bg-surface border rounded p-2" rows={3} value={descriptions[frame.number] ?? frame.prompt} onChange={e => setDescriptions(old => ({...old, [frame.number]:e.target.value}))}/></label>
            <button disabled={busy} className="border rounded px-2 py-1" onClick={() => void action('/frames/' + frame.number + '/regenerate', {prompt: descriptions[frame.number] ?? frame.prompt})}>Перегенерировать кадр</button>
            <DirectorPanel key={job.id+':'+frame.number+':'+revision} initial={frame.director} locations={frame.locations||{}} busy={busy} onSave={async notes=>{setBusy(true);setError('');try{const res=await fetch(BASE+'/frames/'+frame.number+'/director',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(notes)});if(!res.ok)throw new Error(await res.text());const refreshed=await fetch(BASE+'/frames');if(!refreshed.ok)throw new Error(await refreshed.text());setFrames(await refreshed.json())}catch(e){setError(String(e));throw e}finally{setBusy(false)}}}/>
            <RegionRepair cast={characters.filter(c=>c.approved)} src={BASE + "/frames/" + frame.number + "?v=" + revision} busy={busy} onRepair={payload=>void action("/frames/"+frame.number+"/repair",payload)}/>
          </article>)}
        </div>
        {frames.some(f=>!f.digest||f.review?.verdict==="wrong") && <p className="text-red-400">Исправьте отсутствующие или бракованные кадры перед анимацией.</p>}
        <button disabled={busy || !frames.length || frames.some(f=>!f.digest||f.review?.verdict==="wrong")} className="bg-accent text-white rounded px-4 py-2" onClick={() => void action('/resume?intro='+intro)}>Утвердить кадры и начать анимацию</button>
        <button disabled={busy} className="border rounded px-4 py-2 ml-2" onClick={() => void action("/discard-review")}>Закрыть редактор</button>
      </div>}
      {job.status === 'done' && job.repair_source && <div className="grid grid-cols-2 gap-3"><div><h3>До исправления</h3><video controls className="w-full" src={BASE+'/projects/'+job.repair_source+'/video'}/></div><div><h3>После исправления</h3><video controls className="w-full" src={BASE+'/projects/'+job.id+'/video'}/></div></div>}
      {job.status === 'done' && <><StudioPlayer key={job.id} fps={Number(fps)} src={BASE + '/video?id=' + job.id}/><a className="underline" href={BASE + '/video?id=' + job.id} download="GOOL.mp4">Сохранить MP4</a></>}
    </div>}
    <div className="space-y-2 border-t border-border-subtle pt-4">
      <h2 className="font-semibold">Библиотека мультфильмов</h2>
      <label className="block">Импорт MP4 (до 200 МБ)<input type="file" accept="video/mp4" disabled={disabled} onChange={e=>{const file=e.target.files?.[0]; if(file) void importVideo(file)}}/></label>
      <select className="bg-bg-surface border rounded p-2 max-w-full" value={selectedProject} onChange={e => setSelectedProject(e.target.value)}>
        <option value="">Выберите сохранённый проект</option>
        {projects.map(p => <option key={p.id} value={p.id}>{new Date(p.modified*1000).toLocaleString('ru-RU')} — {p.id.slice(0,8)}</option>)}
      </select>
      {selectedProject && <><StudioPlayer key={selectedProject} fps={Number(fps)} src={BASE + '/projects/' + selectedProject + '/video'} onMark={(t,end)=>end?setRepairEnd(t.toFixed(2)):setRepairStart(t.toFixed(2))}/><button disabled={disabled || !projects.find(p=>p.id===selectedProject)?.editable} className="border rounded px-4 py-2" onClick={() => void action("/projects/" + selectedProject + "/edit")}>{busy ? "Открываем редактор…" : job?.status === "review" ? "Редактор открыт выше" : "Исправить сцены (создать копию)"}</button><div className="space-y-2 border rounded p-3"><h3>GOOL AI REPAIR — заменить фрагмент</h3><label>Начало, сек <input type="number" min="0" step="0.1" value={repairStart} onChange={e=>setRepairStart(e.target.value)}/></label><label>Конец, сек <input type="number" min="0" step="0.1" value={repairEnd} onChange={e=>setRepairEnd(e.target.value)}/></label><input type="file" accept="video/mp4" onChange={e=>setReplacement(e.target.files?.[0] ?? null)}/><button disabled={disabled || !replacement || Number(repairStart)<0 || Number(repairEnd)<=Number(repairStart)} onClick={()=>void repairVideo()} className="border rounded px-4 py-2">Заменить фрагмент и сохранить копию</button></div></>}
    </div>
  </section>
}
