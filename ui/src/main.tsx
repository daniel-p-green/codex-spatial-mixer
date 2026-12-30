import { createRoot } from 'react-dom/client'
import { useCallback, useEffect, useRef, useState } from 'react'
import { CheckCircle2, ChevronDown, CircleAlert, Headphones, LoaderCircle, Plus, Redo2, SlidersHorizontal, Speaker, Undo2, Upload, X } from 'lucide-react'
import { Monitor, type Analysis } from './audio'
import { ListeningRoom, Focus } from './Listen'
import { Exporter, Importer, ProjectChooser, type Panel } from './Dialogs'
import { Field } from './Field'
import { Inspector, Picture, Strips } from './Tracks'
import { Timeline, Transport } from './Timeline'
import { api, clamp, projectURL, type Catalog, type Project, type Target, type Track } from './model'
import './style.css'
import './listen.css'

type Entry = { doc: Project, selected: number }

function App() {
  const [catalog, setCatalog] = useState<Catalog>()
  const [session, setSession] = useState('')
  const [doc, setDoc] = useState<Project>()
  const [selected, select] = useState(0)
  const [preview, setPreview] = useState<Project['video']>(null)
  const [time, setTime] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [loop, setLoop] = useState(false)
  const [listening, setListening] = useState(false)
  const [analysis, setAnalysis] = useState<Analysis>()
  const modeButton = useRef<HTMLButtonElement>(null)
  const [target, setTarget] = useState<Target>('binaural')
  const [zoom, setZoom] = useState(1)
  const [volume, setVolume] = useState(.8)
  const [meters, setMeters] = useState<number[]>([])
  const [loading, setLoading] = useState(0)
  const [panel, show] = useState<Panel>()
  const [files, setFiles] = useState<File[]>([])
  const [notice, setNotice] = useState('')
  const [saveState, setSaveState] = useState<'saved'|'saving'|'error'>('saved')
  const [bus] = useState(() => new Monitor(setLoading, setNotice))
  const current = useRef<Project | undefined>(undefined)
  const key = useRef('')
  const revision = useRef(0)
  const dirty = useRef(false)
  const saving = useRef<Promise<number> | null>(null)
  const timer = useRef<number | undefined>(undefined)
  const undoStack = useRef<Entry[]>([]), redoStack = useRef<Entry[]>([])
  const last = useRef({ group: '', time: 0 })

  const flush = useCallback(async (): Promise<number> => {
    window.clearTimeout(timer.current)
    if (saving.current) return saving.current
    if (!dirty.current) return revision.current
    const save = async () => {
      try {
        while (dirty.current && current.current) {
          const snapshot = current.current
          const result = await api<{ revision: number }>(projectURL(key.current), 'PUT',
            { ...snapshot, revision: revision.current })
          revision.current = result.revision
          setPreview(snapshot.video)
          if (current.current === snapshot) dirty.current = false
        }
        setSaveState('saved')
        return revision.current
      } catch (e) {
        setSaveState('error')
        setNotice((e as Error).message)
        throw e
      } finally { saving.current = null }
    }
    saving.current = save()
    return saving.current
  }, [])

  const install = useCallback((id: string, value: Project, fresh: boolean, preserve = false) => {
    const before = current.current
    const t = fresh ? (value.art === 'night-crossing' ? 6.5 : 0) : Math.min(bus.time, value.duration)
    bus.clear()
    bus.seek(t)
    setMeters([])
    setAnalysis(undefined)
    if (!value.tracks.length) setListening(false)
    setPlaying(false)
    setTime(t)
    setZoom(1)
    if (fresh || preserve) {
      undoStack.current = []
      redoStack.current = []
    }
    if (!preserve) {
      const firstObject = value.tracks.findIndex(t => t.kind === 'object')
      select(!fresh && before && value.tracks.length > before.tracks.length ? before.tracks.length : Math.max(0, firstObject))
    } else select(i => clamp(i, 0, Math.max(0, value.tracks.length - 1)))
    current.current = value
    revision.current = value.revision
    key.current = id
    dirty.current = false
    setSaveState('saved')
    setSession(id)
    setPreview(value.video)
    setDoc(value)
    setNotice('')
    show(undefined)
    setFiles([])
    document.title = value.title + ' · Soundstage'
  }, [bus])

  const refresh = useCallback(async () => {
    const result = await api<Catalog>('api')
    setCatalog(result)
    return result
  }, [])
  const open = useCallback(async (id: string) => {
    try {
      await flush()
      const value = await api<Project>(projectURL(id))
      install(id, value, true)
    } catch (e) { setNotice((e as Error).message); show(undefined) }
  }, [flush, install])

  useEffect(() => {
    refresh().then(x => open(x.first)).catch(e => setNotice(e.message))
    return () => { window.clearTimeout(timer.current); bus.dispose() }
  }, [bus, refresh, open])

  useEffect(() => {
    if (!doc || !session) return
    bus.sync(session, doc, target)
    if (!doc.tracks.length) {
      bus.pause()
      setPlaying(false)
      setListening(false)
    }
  }, [session, doc, target, bus])

  useEffect(() => {
    const unload = (e: BeforeUnloadEvent) => {
      if (dirty.current || saving.current) { e.preventDefault(); e.returnValue = true }
    }
    const sync = async () => {
      const id = key.current
      if (!id || panel || dirty.current || saving.current || bus.playing || document.hidden) return
      try {
        const info = await api<{ revision: number }>(projectURL(id) + '/revision')
        if (info.revision === revision.current || dirty.current) return
        const value = await api<Project>(projectURL(id))
        if (key.current === id && !dirty.current && !saving.current && !bus.playing && value.revision > revision.current) {
          install(id, value, false, true)
          setNotice('Loaded changes saved outside this editor.')
        }
      } catch (e) { setNotice((e as Error).message) }
    }
    const each = window.setInterval(sync, 4500)
    window.addEventListener('focus', sync)
    window.addEventListener('beforeunload', unload)
    return () => {
      window.clearInterval(each)
      window.removeEventListener('focus', sync)
      window.removeEventListener('beforeunload', unload)
    }
  }, [bus, install, panel])

  useEffect(() => {
    if (!doc) return
    let frame = 0, lastTime = 0, wasPlaying = false, previous = [-100, -100]
    const tick = (now: number) => {
      if (bus.playing && bus.time >= doc.duration) {
        if (loop) bus.seek(0)
        else { bus.pause(); bus.seek(doc.duration) }
      }
      if ((bus.playing || wasPlaying) && (now - lastTime > 25 || !bus.playing)) {
        const nowPlaying = bus.time
        setTime(nowPlaying)
        if (listening) setAnalysis(bus.analyse(nowPlaying))
        const peaks = bus.peaks()
        previous = peaks.map((v, i) => bus.playing ? Math.max(v, previous[i] - 1.25) : -100)
        setMeters(previous)
        lastTime = now
      }
      if (bus.playing !== wasPlaying) setPlaying(bus.playing)
      wasPlaying = bus.playing
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [bus, doc?.duration, loop, listening])

  const seek = useCallback((t: number) => {
    if (!current.current) return
    t = clamp(t, 0, current.current.duration)
    bus.seek(t)
    setAnalysis(undefined)
    setTime(t)
  }, [bus])
  const stop = () => {
    bus.pause()
    setAnalysis(undefined)
    setMeters([])
    setPlaying(false)
    setTime(Math.min(bus.time, current.current?.duration ?? 0))
  }
  const toggle = () => {
    if (bus.playing) stop()
    else bus.play()
    setPlaying(bus.playing)
  }
  const switchMode = () => {
    if (!doc?.tracks.length) return
    setAnalysis(undefined)
    setListening(!listening)
    modeButton.current?.focus({ preventScroll: true })
  }
  const modal = (which: Panel, dropped: File[] = []) => {
    stop()
    if (which === 'open') refresh().catch(e => setNotice(e.message))
    setFiles(dropped)
    show(which)
  }
  const close = () => { show(undefined); setFiles([]) }

  function change(value: Project) {
    current.current = value
    dirty.current = true
    setSaveState('saving')
    setDoc(value)
    window.clearTimeout(timer.current)
    timer.current = window.setTimeout(() => void flush().catch(() => {}), 330)
  }
  function edit(value: Project, group = '') {
    const prior = current.current!
    const now = performance.now()
    if (!group || group !== last.current.group || now - last.current.time > 700) {
      undoStack.current.push({ doc: prior, selected })
      if (undoStack.current.length > 80) undoStack.current.shift()
    }
    redoStack.current = []
    last.current = { group, time: now }
    change(value)
  }
  function modify(i: number, patch: Partial<Track>, group?: string) {
    const before = current.current!
    const duration = !before.video && patch.at !== undefined
      ? Math.max(before.duration, (Math.round(patch.at * 48000) + before.tracks[i].frames) / 48000)
      : before.duration
    edit({ ...before, duration, tracks: before.tracks.map((t, j) => j === i ? { ...t, ...patch } : t) }, group)
  }
  function history(back: boolean) {
    const stack = back ? undoStack : redoStack, dest = back ? redoStack : undoStack
    const entry = stack.current.pop()
    if (!entry || !current.current) return
    last.current.group = ''
    dest.current.push({ doc: current.current, selected })
    select(entry.selected)
    change(entry.doc)
    if (bus.time > entry.doc.duration) seek(entry.doc.duration)
  }

  useEffect(() => {
    const keyboard = (e: KeyboardEvent) => {
      if (e.defaultPrevented || panel || !doc) return
      if (e.key === 'Escape' && listening) {
        switchMode()
        return
      }
      if ((e.target as Element).matches('input,select,textarea,[contenteditable]')) return
      if (!e.repeat && !e.metaKey && !e.ctrlKey && !e.altKey && e.key.toLowerCase() === 'l') switchMode()
      if (e.code === 'Space') { e.preventDefault(); if (!e.repeat) toggle() }
      if (e.key === 'Home') { e.preventDefault(); seek(0) }
      if (e.key === 'End') { e.preventDefault(); stop(); seek(doc.duration) }
      if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
        e.preventDefault()
        seek(bus.time + (e.key === 'ArrowRight' ? 1 : -1) * (e.shiftKey ? 1 : 1 / doc.fps))
      }
      if (e.metaKey || e.ctrlKey) {
        if (!listening && e.key.toLowerCase() === 'z') { e.preventDefault(); history(!e.shiftKey) }
        if (e.key.toLowerCase() === 's') { e.preventDefault(); void flush().catch(() => {}) }
      }
    }
    window.addEventListener('keydown', keyboard)
    return () => window.removeEventListener('keydown', keyboard)
  })

  if (!doc || !catalog) return <main className="start">{notice || 'Opening Soundstage…'}</main>
  const t = doc.tracks[selected]
  const silenced = t && (t.mute || !t.solo && doc.tracks.some(track => track.solo))
  const live = listening && playing ? analysis : undefined
  return <main className={'workbench' + (listening ? ' listening' : '')} onDragOver={e => e.preventDefault()} onDrop={e => {
    e.preventDefault()
    if (!panel && !listening && e.dataTransfer.files.length) modal('import', Array.from(e.dataTransfer.files))
  }}>
    <header>
      <div className="brand"><svg width="31" height="34" viewBox="0 0 31 34" fill="none" role="img" aria-label="Soundstage">
        <path d="M3 12v10M8 6v22M13 3v28M18 6v22M23 9v16M28 13v8" stroke="currentColor" strokeWidth="3" strokeLinecap="round"/>
      </svg><h1>Soundstage</h1></div>
      <button className="project-name outline" onClick={() => modal('open')} title="Open or create a project">
        <span>{doc.title}</span><ChevronDown size={18}/></button>
      <button className="icon status" aria-label={saveState === 'saved' ? 'Changes saved' : saveState === 'error' ? 'Retry save' : 'Saving'}
        title={saveState === 'saved' ? 'All changes saved locally' : 'Save now'}
        onClick={() => void flush().catch(() => {})}>
        {saveState === 'saved' ? <CheckCircle2/> : saveState === 'saving' ? <LoaderCircle className="spin"/> : <CircleAlert className="error"/>}
      </button>
      <span className="spacer"/>
      <button className="icon history" disabled={!undoStack.current.length} title="Undo" aria-label="Undo" onClick={() => history(true)}><Undo2/></button>
      <button className="icon history" disabled={!redoStack.current.length} title="Redo" aria-label="Redo" onClick={() => history(false)}><Redo2/></button>
      <button className="outline mode-toggle" ref={modeButton} onClick={switchMode}
        aria-label={listening ? 'Mixer' : 'Listen'} title={listening ? 'Return to mixer (Esc)' : 'Listening mode (L)'}
        aria-keyshortcuts={listening ? 'L Escape' : 'L'} disabled={!doc.tracks.length}>
        {listening ? <SlidersHorizontal size={18}/> : <Headphones size={18}/>}
        <span>{listening ? 'Mixer' : 'Listen'}</span>
      </button>
      <button className="outline import" onClick={() => modal('import')}><Plus size={17}/>Import</button>
      <button className="primary export" disabled={!doc.tracks.length} onClick={() => modal('export')}><Upload size={18}/>Export</button>
    </header>
    <div className={'mix' + (preview ? ' with-video' : doc.art ? ' with-art' : '')}>
      {listening && <>
        <div className="listening-info">
          <button className="listening-title" title={doc.title + ' · Open projects'} onClick={() => modal('open')}>
            <span>{doc.title}</span><ChevronDown/>
          </button>
          <div className="listening-hint">{target === 'binaural'
            ? <><Headphones/> Headphones on</> : <><Speaker/> Stereo monitor</>}</div>
          {t && <Focus track={t} index={selected} time={time} silenced={silenced}/>}
        </div>
        <ListeningRoom tracks={doc.tracks} time={time} selected={selected} select={select} analysis={live}/>
      </>}
      <Strips hidden={listening} tracks={doc.tracks} selected={selected} select={select} change={modify} add={() => modal('import')}/>
      <Field hidden={listening} tracks={doc.tracks} time={time} selected={selected} select={select} seek={seek} stop={stop}
        change={(i, keys, group) => modify(i, { keys }, group)}/>
      <aside>
        <Picture session={session} doc={{ ...doc, video: preview }} time={time} playing={playing} attach={() => modal('picture')}/>
        <Inspector track={t} index={selected} time={time} duration={doc.video ? doc.duration : 120}
          update={(values, group) => modify(selected, values, group)} seek={seek} stop={stop}
          remove={() => {
            edit({ ...doc, tracks: doc.tracks.filter((_,i) => i !== selected) })
            select(Math.max(0, selected - 1))
          }}/>
      </aside>
    </div>
    <Transport {...{ doc, time, playing, listening, loop, target, setTarget, zoom, setZoom, volume, meters, toggle, seek, loading }}
      setVolume={v => { setVolume(v); bus.volume = v; bus.levels() }} repeat={() => setLoop(!loop)}
      master={master => edit({ ...doc, master }, 'master')}/>
    <Timeline session={session} doc={doc} selected={selected} select={select} time={time} zoom={listening ? 1 : zoom}
      listening={listening} levels={live?.levels} seek={seek} fail={setNotice}/>
    {panel === 'open' && <ProjectChooser {...{ catalog, open, close }} current={session} setPanel={show}/>}
    {panel === 'export' && <Exporter {...{ session, doc, catalog, flush, close }}/>}
    {(panel === 'import' || panel === 'new' || panel === 'picture') &&
      <Importer {...{ session, time, close, flush, files }} kind={panel} ffmpeg={catalog.ffmpeg}
        apply={(id, value, fresh) => {
          if (!fresh) { undoStack.current.push({ doc, selected }); redoStack.current = [] }
          install(id, value, fresh)
          void refresh().catch(e => setNotice(e.message))
        }}/>}
    {notice && <div className="notice" role="status">{notice}
      <button className="icon" aria-label="Dismiss" onClick={() => setNotice('')}><X size={15}/></button></div>}
  </main>
}

createRoot(document.getElementById('root')!).render(<App/>)
