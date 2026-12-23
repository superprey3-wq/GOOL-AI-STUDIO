import { useEffect, useState } from 'react'

const BASE = 'http://localhost:7860/director'
const NEW_YEAR_TRIAL = [
  'Две сцены для новогодних «Звёзд с Сергеем». Сохрани внешность обоих. Без титров и музыки.',
  '1. Общий план: Сергей со звездой в руке делает два шага к ёлке и говорит: «Валера, достанешь до верхушки?» Валера молчит.',
  '2. Камера ниже и ближе к маленькой чёрно-белой панде. Валера подтягивает табурет к ёлке: «С табуретом достану!» Сергей молчит.',
].join('\n')
type Character = { name: string; description: string; image_ready: boolean; voice_ready: boolean }
type Registry = { characters: Record<string, Character>; studio_ready: boolean }
type Scene = { speaker: string; text: string; frame: string; action: string; camera: string; reference?: string }
type Plan = { title: string; target_seconds: number; scenes: Scene[] }
type Quality = { status: string; reason: string }
type Job = { pilot?: boolean; ingredients?: boolean; risks?: string[][]; quality?: Record<string, Quality>; frames?: (string | null)[]; invalid_plan?: boolean; id: string; status: string; stage: string; progress: number; message: string; log: string[]; plan: Plan | null; error: string | null }
type State = { ingredients?: { installed: boolean; references_ready: boolean; sheet_ready?: boolean; filename: string; download_gb: number }; board_mode?: string | null; registry: Registry; job: Job | null }
async function request<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const headers: Record<string, string> = { 'x-gool-studio': 'director' }
  if (body !== undefined) headers['Content-Type'] = body instanceof Blob ? 'application/octet-stream' : 'application/json'
  const res = await fetch(BASE + path, { method, headers, body: body === undefined ? undefined : body instanceof Blob ? body : JSON.stringify(body) })
  if (!res.ok) {
    const data = await res.json().catch(() => ({}))
    throw new Error(typeof data.detail === 'string' ? data.detail : `Ошибка HTTP ${res.status}`)
  }
  return res.json()
}

const btn = 'rounded-lg px-4 py-2 bg-bg-muted hover:bg-bg-surface border border-border-subtle disabled:opacity-40'
const mainBtn = 'rounded-lg px-5 py-2 bg-accent text-white font-semibold disabled:opacity-40'
export default function Director() {
  const [state, setState] = useState<State | null>(null)
  const [message, setMessage] = useState('')
  const [seconds, setSeconds] = useState(30)
  const [automatic, setAutomatic] = useState(false)
  const [ingredients, setIngredients] = useState(false)
  const [pilotMode, setPilotMode] = useState<'anchor' | 'guide' | 'stable' | 'refine'>('anchor')
  const [quality, setQuality] = useState(true)
  const [transcript, setTranscript] = useState('')
  const [voice, setVoice] = useState<File | null>(null)
  const [error, setError] = useState('')
  const [pending, setPending] = useState(false)
  const job = state?.job
  const complete = !!job?.frames?.length && job.frames.every(Boolean)
  const active = job?.status === 'boarding' || job?.status === 'planning' || job?.status === 'rendering'
  const busy = pending || active
  const registry = state?.registry
  const ready = !!registry?.studio_ready && !!registry.characters.sergey?.voice_ready && !!registry.characters.valera?.voice_ready
  const canAutoBoard = !!state?.board_mode && !!registry?.studio_ready
  const canUseMode = !ingredients || !!(state?.ingredients?.installed && state.ingredients.references_ready)
  const canAutoRender = ready && canAutoBoard && canUseMode
  const maySend = !busy && !!message.trim() && (!automatic || canAutoRender)

  const missing = registry ? [
    !registry.studio_ready && 'общий кадр студии',
    !registry.characters.sergey.voice_ready && 'голос Сергея',
    !registry.characters.valera.voice_ready && 'голос Валеры и точная расшифровка записи',
  ].filter(Boolean).join(', ') : ''
  useEffect(() => {
    let alive = true
    let timer: ReturnType<typeof setTimeout>
    const poll = async () => {
      try {
        const data = await request<State>('/status')
        if (alive) setState(data)
      } catch (e) {
        if (alive) setError(String(e))
      } finally {
        if (alive) timer = setTimeout(poll, 2000)
      }
    }
    void poll()
    return () => { alive = false; clearTimeout(timer) }
  }, [])
  async function act(fn: () => Promise<unknown>) {
    setPending(true); setError('')
    try {
      await fn()
      setState(await request<State>('/status'))
    } catch (e) { setError(String(e)) }
    finally { setPending(false) }
  }
  const board = (index: number, redraw = false, missing = false, frame?: string) => act(() =>
    request('/jobs/' + job?.id + '/board?index=' + index + '&redraw=' + redraw + '&missing=' + missing, 'POST', frame === undefined ? undefined : { frame }))
  async function send(revision: boolean) {
    if (!maySend) return
    await act(async () => {
      await request<Job>('/chat', 'POST', { message, seconds, render: automatic, ingredients, quality, storyboard: !automatic && canAutoBoard, previous: revision ? job?.id : undefined })
      setMessage('')
    })
  }
  const upload = (key: string, file?: File) => {
    if (file) void act(() => request('/reference/' + key, 'POST', file))
  }
  return (
    <div className="h-full overflow-y-auto p-5 md:p-8 bg-bg-base text-text-primary">
      <div className="max-w-6xl mx-auto">
        <header className="mb-6">
          <div className="text-xs text-text-muted uppercase tracking-widest">GOOL AI STUDIO · локальный режим</div>
          <h1 className="text-3xl font-semibold mt-2">Звёзды с Сергеем</h1>
          <p className="text-text-secondary mt-2">Вставь сценарий. Режиссёр спланирует сцены, нарисует кадры, озвучит героев и соберёт видео. Начни с плана. Если FLUX и общий кадр готовы, студия также нарисует раскадровку. Голоса нужны только для видео.</p>
        </header>
        <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1fr)_300px] gap-5">
          <section className="rounded-2xl bg-bg-surface border border-border-subtle p-5 flex flex-col gap-5 min-w-0">
            {!job && <div className="py-6">
              <h2 className="text-xl font-medium">Какой выпуск снимаем?</h2>
              <p className="mt-2 text-sm text-text-secondary">Например: Сергей подходит к ёлке, Валера запутался в гирлянде. Весёлый новогодний выпуск на русском языке.</p>
              <button className={btn + ' mt-4'} onClick={() => { setMessage(NEW_YEAR_TRIAL); setSeconds(10); setAutomatic(false) }} disabled={busy}>Новогодний тест · 10 сек.</button>
            </div>}
            {job && <>
              <div className="self-end max-w-[90%] bg-bg-muted rounded-2xl px-4 py-3 whitespace-pre-wrap text-sm">{job.message}</div>
              <div className="rounded-xl border border-border-subtle p-4">
                <div className="flex items-center justify-between gap-3">
                  <span className="font-semibold">Режиссёр · {job.invalid_plan ? 'Нужна правка сцен' : job.status === 'boarding' ? 'Рисую сцены' : job.status === 'planned' ? (complete ? 'Раскадровка готова' : 'План готов') : job.status === 'done' ? 'Выпуск готов' : job.status === 'error' ? 'Ошибка' : job.stage}</span>
                  <span className="text-sm tabular-nums">{job.progress}%</span>
                </div>
                <div className="mt-3 h-2 rounded-full bg-bg-muted overflow-hidden"><div className="h-full bg-accent transition-all" style={{ width: job.progress + '%' }} /></div>
                {job.error && <p className="text-error text-sm mt-3 whitespace-pre-wrap">{job.error}</p>}
                {!!job.log.length && <details className="mt-3 text-xs text-text-secondary" open={active}>
                  <summary className="cursor-pointer">Ход работы</summary>
                  <div className="max-h-40 overflow-auto mt-2 whitespace-pre-wrap">{job.log.slice(-12).join('\n')}</div>
                </details>}
              </div>
              {job.plan && <div>
                <h2 className="font-semibold text-lg">{job.plan.title}</h2>
                <p className="text-sm text-text-muted mb-3">Цель: {job.plan.target_seconds} сек. · {job.plan.scenes.length} сцен{job.status === 'done' ? (job.ingredients ? ' · Ingredients' : ' · LTX Stable') : ''}</p>
                {!job.invalid_plan && <div className="mb-4 space-y-3">
                  <div className="flex flex-wrap gap-2 items-center">
                    <strong>{job.pilot ? "Референс теста" : "Раскадровка"} · {job.frames?.filter(Boolean).length ?? 0}/{job.plan.scenes.length}</strong>
                    {state?.board_mode && <button className={btn} disabled={busy} onClick={() => board(0)}>
                      {job.frames?.some(Boolean) ? 'Перерисовать все' : 'Создать раскадровку'}
                    </button>}
                    {state?.board_mode && job.frames?.some(Boolean) && !complete && <button className={btn} disabled={busy} onClick={() => board(0, false, true)}>Дорисовать недостающие</button>}
                  </div>
                  <p className="text-xs text-text-secondary">{state?.board_mode === 'Schnell'
                    ? 'FLUX Schnell · проверь сходство и реквизит. «Изменить сильнее» даёт больше свободы и может изменить внешность.'
                    : state?.board_mode ? 'FLUX Kontext · проверь героев и реквизит перед анимацией.'
                    : 'Локальный FLUX не найден. Можно загрузить свою картинку для каждой сцены.'}</p>
                  <div className="grid gap-3 sm:grid-cols-2">
                    {job.plan.scenes.map((scene, i) => {
                      const fid = job.frames?.[i]
                      const url = BASE + '/jobs/' + fid + '/frames/' + (i + 1)
                      return <article key={i} className="rounded-xl border border-border-subtle bg-bg-base p-3 space-y-2">
                        <p className="text-sm font-semibold">{i + 1} · {scene.speaker === 'sergey' ? 'Сергей' : 'Валера'}</p>
                        {fid ? <a href={url} target="_blank" rel="noreferrer"><img className="w-full rounded-lg" src={url} alt={'Кадр ' + (i + 1)} /></a>
                          : <div className="aspect-video grid place-items-center rounded-lg bg-bg-muted text-sm">Кадр ещё не готов</div>}
                        <p className="text-sm">{scene.text}</p>
                        {!!job.risks?.[i]?.length && <p className="text-xs text-warning">Риски: {job.risks[i].join(' · ')}</p>}
                        {job.status === 'done' && <>
                          <a className="text-accent text-xs" href={BASE + '/jobs/' + job.id + '/clips/' + (i + 1)} target="_blank" rel="noreferrer">Посмотреть сцену</a>
                          {job.quality?.[String(i + 1)] && <p className={'text-xs ' + (job.quality[String(i + 1)].status === 'warn' ? 'text-warning' : 'text-text-secondary')}>
                            {({pass:'Без явных дефектов', warn:'Нужен просмотр', uncertain:'Не уверена', unavailable:'Нет проверки'} as Record<string,string>)[job.quality[String(i + 1)].status]} · {job.quality[String(i + 1)].reason}</p>}
                          <button className={btn + ' text-xs block'} disabled={busy || !canUseMode} onClick={() => void act(() => request('/jobs/' + job.id + '/retry/' + (i + 1), 'POST', { ingredients, quality }))}>Переснять только эту сцену</button>
                        </>}
                        {state?.board_mode && <details className="text-xs">
                          <summary className="cursor-pointer">Изменить описание кадра</summary>
                          <form key={job.id} onSubmit={e => {
                            e.preventDefault()
                            void board(i + 1, false, false, String(new FormData(e.currentTarget).get('frame')))
                          }}>
                            <textarea name="frame" className="mt-2 w-full bg-bg-muted p-2 rounded" rows={5} defaultValue={scene.frame} maxLength={800} required disabled={busy} />
                            <button className={btn} disabled={busy}>Нарисовать по описанию (EN)</button>
                          </form>
                        </details>}
                        <div className="flex gap-2 flex-wrap text-xs">
                          {state?.board_mode && <button className={btn} disabled={busy} onClick={() => board(i + 1)}>{fid ? 'Перерисовать' : 'Нарисовать'}</button>}
                          {state?.board_mode === 'Schnell' && fid && <button className={btn} disabled={busy} onClick={() => board(i + 1, true)}>Изменить сильнее</button>}
                          <label className={btn + ' cursor-pointer'}>Свой кадр<input className="hidden" type="file" accept="image/png,image/jpeg,image/webp" disabled={busy} onChange={e => {
                            const file = e.target.files?.[0]
                            if (file) void act(() => request('/jobs/' + job.id + '/frames/' + (i + 1), 'POST', file))
                            e.target.value = ''
                          }} /></label>
                        </div>
                      </article>
                    })}
                  </div>
                </div>}
                <div className="space-y-2">
                  {job.plan.scenes.map((scene, i) => <details key={i} className="rounded-lg bg-bg-base p-3 border border-border-subtle">
                    <summary className="cursor-pointer text-sm"><strong>{i + 1}. {scene.speaker === 'sergey' ? 'Сергей' : 'Валера'}</strong> — {scene.text}</summary>
                    <div className="mt-2 text-xs text-text-secondary space-y-1">
                      <p>Кадр: {scene.frame}</p><p>Движение: {scene.action}</p><p>Камера: {scene.camera}</p>
                    </div>
                  </details>)}
                </div>
                {job.invalid_plan && <div className="mt-4">
                  <p className="text-warning text-sm">Вместо описаний сцен остались подсказки. Исправление сохранит исходный запрос.</p>
                  <button className={mainBtn + ' mt-2'} disabled={busy} onClick={() => void act(() => request('/jobs/' + job.id + '/repair', 'POST'))}>Исправить план</button>
                </div>}
                {missing && <p className="mt-3 text-warning text-sm">Для видео добавь справа — {missing}.</p>}
                {!active && !job.invalid_plan && job.status !== 'done' && (complete || (!job.frames && canAutoBoard)) && <button className={mainBtn + ' mt-4'} disabled={busy || !ready || !canUseMode} onClick={() => void act(() => request('/jobs/' + job.id + '/render', 'POST', { ingredients, quality }))}>{complete ? 'Создать видео по раскадровке' : 'Нарисовать сцены и создать видео'}</button>}
              </div>}
              {job.status === 'done' && <div>
                <video className="w-full rounded-xl bg-black" controls src={BASE + '/jobs/' + job.id + '/video'} />
                <a className="inline-block text-accent mt-2 text-sm" download href={BASE + '/jobs/' + job.id + '/video'}>Сохранить MP4</a>
              </div>}
            </>}
            <form className="mt-auto border-t border-border-subtle pt-4" onSubmit={e => { e.preventDefault(); void send(false) }}>
              <textarea className="w-full rounded-xl bg-bg-base border border-border-subtle p-3 resize-y min-h-[110px] focus:outline-none focus:border-accent" value={message} onChange={e => setMessage(e.target.value)} maxLength={6000} disabled={busy} placeholder="Напиши тему, готовый текст или изменения к предыдущему плану…" />
              <div className="flex items-center gap-3 flex-wrap mt-3 text-sm">
                <label>Длительность <select className="bg-bg-muted rounded p-2" value={seconds} onChange={e => setSeconds(Number(e.target.value))} disabled={busy}>{[5, 10, 15, 20, 30, 45, 60].map(s => <option key={s} value={s}>{s} сек.</option>)}</select></label>
                <label className="flex items-center gap-2"><input type="checkbox" checked={automatic} onChange={e => setAutomatic(e.target.checked)} disabled={busy || (!automatic && !canAutoRender)} /> Автоматически до MP4</label>
                <button className={mainBtn} type="submit" disabled={!maySend}>{automatic ? 'Создать выпуск' : canAutoBoard ? 'План и раскадровка' : 'Составить план'}</button>
                {job?.plan && <button className={btn} type="button" disabled={!maySend} onClick={() => void send(true)}>Уточнить план</button>}
              </div>
              {state && !canAutoBoard && <p className="text-xs text-text-secondary mt-2">
                Без {state.board_mode ? 'общего кадра студии' : 'локального FLUX'} можно составить план и добавить свои кадры.
              </p>}
              {error && <p className="text-error mt-3 text-sm">{error}</p>}
            </form>
          </section>
          <aside className="space-y-4">
            <section className="rounded-2xl border border-border-subtle bg-bg-surface p-4">
              <h2 className="font-semibold mb-3">Постоянные персонажи</h2>
              {(['sergey','valera'] as const).map(key => <div key={key} className="border-b border-border-subtle py-3 last:border-0">
                <div className="flex items-center justify-between"><strong>{key === 'sergey' ? 'Сергей' : 'Валера'}</strong><span className="text-xs text-text-muted">{registry?.characters[key]?.voice_ready ? 'Голос готов' : 'Нет голоса'}</span></div>
                <p className="text-xs text-text-secondary mt-1">{key === 'sergey' ? 'Используется сохранённый голос ведущего.' : 'Маленькая чёрно-белая панда.'}</p>
                <label className={btn + ' block mt-2 text-xs cursor-pointer'}>{registry?.characters[key]?.image_ready ? 'Заменить референс' : 'Добавить референс'}<input type="file" accept="image/png,image/jpeg,image/webp" className="hidden" disabled={busy} onChange={e => { upload(key, e.target.files?.[0]); e.target.value = '' }} /></label>
              </div>)}
              <div className="mt-3">
                <label className="text-xs text-text-secondary">Отдельный образец голоса Валеры (PCM WAV)</label>
                <input className="text-xs w-full mt-2" type="file" accept=".wav,audio/wav" disabled={busy} onChange={e => setVoice(e.target.files?.[0] ?? null)} />
                <textarea className="w-full rounded bg-bg-base border border-border-subtle text-xs p-2 mt-2" value={transcript} onChange={e => setTranscript(e.target.value)} placeholder="Точный текст записи" disabled={busy} />
                <button className={btn + ' mt-2 text-xs'} disabled={busy || !voice || !transcript.trim()} onClick={() => { if (voice) void act(() => request('/valera-voice?transcript=' + encodeURIComponent(transcript), 'POST', voice)) }}>Сохранить голос Валеры</button>
                <p className="text-xs text-text-muted mt-2">Голос Сергея: «Прежние инструменты» → «Мультсериалы».</p>
              </div>
            </section>
            <section className="rounded-2xl border border-border-subtle bg-bg-surface p-4">
              <h2 className="font-semibold">Студия</h2>
              <p className="text-sm text-text-secondary mt-2">Утверждённый общий кадр обоих героев. Используется для сохранения внешности и окружения.</p>
              <label className={btn + ' block mt-3 text-xs cursor-pointer'}>{registry?.studio_ready ? 'Общий кадр сохранён · заменить' : 'Загрузить общий кадр'}<input type="file" accept="image/png,image/jpeg,image/webp" className="hidden" disabled={busy} onChange={e => { upload('studio', e.target.files?.[0]); e.target.value = '' }} /></label>
              {!ready && <p className="mt-3 text-xs text-warning">Для рендера нужны общий кадр и оба голоса.</p>}
            </section>
            <section className="rounded-2xl border border-border-subtle bg-bg-surface p-4 space-y-3">
              <h2 className="font-semibold">Постоянство внешности</h2>
              <label className="block text-sm">Режим анимации
                <select className="w-full bg-bg-muted rounded p-2 mt-1" disabled={busy} value={ingredients ? 'ingredients' : 'stable'} onChange={e => setIngredients(e.target.value === 'ingredients')}>
                  <option value="stable">Стабильный · текущий LTX</option>
                  <option value="ingredients">Ingredients · эксперимент</option>
                </select>
              </label>
              <p className="text-xs text-text-secondary">{state?.ingredients?.installed ? 'Адаптер найден. Совместимость проверяется при запуске.' : 'Ingredients: требуется 1,31 ГБ весов (скачивание только вручную).'}
                {' '}{state?.ingredients?.references_ready ? 'Все референсы готовы.' : 'Нужны отдельные кадры Сергея и Валеры.'}</p>
              <label className={btn + ' block text-xs cursor-pointer'}>{state?.ingredients?.sheet_ready ? 'Полный референсный лист готов · заменить' : 'Загрузить полный референсный лист'}<input type="file" accept="image/png,image/jpeg,image/webp" className="hidden" disabled={busy} onChange={e => { upload('ingredients', e.target.files?.[0]); e.target.value = '' }} /></label>
              <p className="text-xs text-text-secondary">Наш формат: Сергей сверху слева, Валера сверху справа; примерно нижние 55% — пустая студия и реквизит. Для одиночной сцены второй герой исключается из листа. Полный лист в Ingredients заменяет привязку к стартовому кадру FLUX.</p>
              <a className="text-xs text-accent break-all" href="https://huggingface.co/Lightricks/LTX-2.5-22b-IC-LoRA-Ingredients" target="_blank" rel="noreferrer">Модель Ingredients и условия доступа</a>
              <div className="border-t border-border-subtle pt-3 space-y-2">
                <p className="text-sm font-semibold">Сравнение качества · 5 секунд</p>
                <label className="block text-xs">Движок теста
                  <select className="w-full bg-bg-muted rounded p-2 mt-1" disabled={busy} value={pilotMode} onChange={e => setPilotMode(e.target.value as typeof pilotMode)}>
                    <option value="anchor">Ingredients + исходный кадр</option>
                    <option value="refine">Ingredients + кадр + детализация x2 (тест)</option>
                    <option value="stable">Stable LTX · исходный кадр</option>
                    <option value="guide">Ingredients · только лист (прежний)</option>
                  </select>
                </label>
                <p className="text-xs text-text-secondary">Без Gemma и FLUX. Исходный кадр не перерисовывается; сохраняется разрешение движка. Сравни того же героя в разных режимах. Детализация x2 использует установленные веса, но требует больше времени и памяти.</p>
                {(['sergey','valera'] as const).map(speaker => <button key={speaker} className={mainBtn + ' w-full text-xs'} disabled={busy || !registry?.studio_ready || !registry?.characters[speaker]?.image_ready || !registry?.characters[speaker]?.voice_ready || (pilotMode !== 'stable' && (!state?.ingredients?.installed || !state?.ingredients?.sheet_ready || !state?.ingredients?.references_ready))} onClick={() => { void act(() => request('/ingredients-pilot', 'POST', {speaker, quality:false, mode:pilotMode})) }}>
                    Тест · {speaker === 'sergey' ? 'Сергей' : 'Валера'}
                  </button>)}
              </div>
              <label className="flex items-start gap-2 text-sm"><input type="checkbox" checked={quality} disabled={busy} onChange={e => setQuality(e.target.checked)} /> Проверить сцены через Gemma (CPU)</label>
              <p className="text-xs text-text-muted">Выбранный режим применяется к следующему рендеру или пересъёмке. Проверка отмечает дефекты для просмотра, но не гарантирует идеальное сходство.</p>
            </section>
            <section className="rounded-2xl border border-border-subtle bg-bg-surface p-4 text-xs text-text-muted">
              <strong className="text-text-primary">RTX 4060 · 8 ГБ</strong>
              <p className="mt-2">Gemma → Qwen → FLUX → LTX → FFmpeg. Только локальные модели, по очереди. Без автоматического скачивания.</p>
            </section>
          </aside>
        </div>
      </div>
    </div>
  )
}
