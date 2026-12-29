import { CheckCircle2, Download, FileAudio2, FileVideo2, FolderPlus, Upload, X } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { api, projectURL, type Catalog, type Project, type Report } from './model'

export type Panel = 'export' | 'import' | 'new' | 'open' | 'picture'

export function Modal({ title, children, close, busy = false }: {
  title: string, children: ReactNode, close: () => void, busy?: boolean
}) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const el = ref.current!
    el.showModal()
    return () => el.close()
  }, [])
  return <dialog ref={ref} onCancel={e => { e.preventDefault(); if (!busy) close() }}
    onClick={e => { if (e.target === ref.current && !busy) close() }} aria-label={title}>
    <div className="modal-inner">
      <div className="modal-heading"><h2>{title}</h2>
        <button className="icon" aria-label="Close dialog" onClick={close} disabled={busy}><X/></button></div>
      {children}
    </div>
  </dialog>
}

export function ProjectChooser({ catalog, current, open, setPanel, close }: {
  catalog: Catalog, current: string, open: (key: string) => void, setPanel: (p: Panel) => void,
  close: () => void
}) {
  return <Modal title="Projects" close={close}>
    <div className="choices">
      {catalog.projects.map(p => <button key={p.key} aria-pressed={p.key === current}
        onClick={() => open(p.key)}><span>{p.title}</span><small>{p.key}</small>
        {current === p.key && <CheckCircle2 size={18}/>}</button>)}
    </div>
    <div className="modal-actions"><button className="primary" onClick={() => setPanel('new')}><FolderPlus/>New project</button></div>
  </Modal>
}

export function Importer({ kind, session, time, close, apply, flush, files: dropped, ffmpeg }: {
  kind: 'new' | 'import' | 'picture', session: string, time: number, close: () => void,
  apply: (key: string, doc: Project, fresh: boolean) => void,
  flush: () => Promise<number>, files: File[], ffmpeg: boolean
}) {
  const [mode, setMode] = useState(kind === 'new' ? 'blank' : kind === 'picture' ? 'video' : 'files')
  const [files, setFiles] = useState<File[]>(dropped)
  const [title, setTitle] = useState('')
  const [duration, setDuration] = useState('16')
  const [fps, setFps] = useState('24')
  const [at, setAt] = useState('0')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const fresh = mode !== 'files' && mode !== 'video'
  const needFile = !['demo', 'blank'].includes(mode)
  const video = mode === 'video' || mode === 'picture'
  const submit = async () => {
    setError('')
    setBusy(true)
    try {
      const rev = await flush()
      const form = new FormData()
      for (const f of files) form.append('file', f)
      if (fresh) {
        form.set('kind', mode)
        form.set('title', title.trim() || files[0]?.name.replace(/\.[^.]+$/, '') || '')
        form.set('duration', duration)
        form.set('fps', fps)
        const r = await api<{ key: string, doc: Project }>('api/projects', 'POST', form)
        apply(r.key, r.doc, true)
      } else {
        form.set('revision', String(rev))
        form.set('at', at)
        apply(session, await api<Project>(projectURL(session) + '/import', 'POST', form), false)
      }
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  return <Modal title={kind === 'new' ? 'New project' : kind === 'picture' ? 'Attach picture' : 'Import'}
    busy={busy} close={close}>
    <form onSubmit={e => { e.preventDefault(); void submit() }}>
      <fieldset disabled={busy}>
        <label>Source<select value={mode} onChange={e => { setMode(e.target.value); setError(''); setFiles([]) }}>
          {kind !== 'new' && <><option value="files">Audio or picture in this project</option>
            <option value="video">Attach or replace picture</option></>}
          <option value="adm">ADM BWF as a new project</option>
          <option value="picture">New project from picture</option>
          <option value="blank">Empty project</option><option value="demo">Night Crossing demo</option>
        </select></label>
        {needFile && <label className="file-drop" onDragOver={e => e.preventDefault()} onDrop={e => {
          e.preventDefault(); e.stopPropagation(); setFiles(Array.from(e.dataTransfer.files))
        }}>
          <Upload/><strong>{files.length ? files.length > 1 ? files.length + ' selected files' : files[0].name : 'Drop or choose files'}</strong>
          <small>{mode === 'adm' ? '7.1.2 bed with up to 32 objects · 48 kHz, 24-bit'
            : video ? 'MP4 or MOV · original sound will be muted' : 'Mono or stereo stems · optional MP4 or MOV'}</small>
          <input type="file" aria-label="Choose files" multiple={mode === 'files'}
            accept={mode === 'adm' ? '.wav,.bwf' : video ? '.mp4,.mov' : '.wav,.aif,.aiff,.flac,.ogg,.opus,.mp3,.m4a,.aac,.mp4,.mov'}
            onChange={e => setFiles(Array.from(e.target.files ?? []))}/>
        </label>}
        {fresh && <label>Project name<input value={title} maxLength={120} required={mode === 'blank'}
          placeholder={mode === 'demo' ? 'Night Crossing' : files[0]?.name.replace(/\.[^.]+$/, '') ?? 'My session'}
          onChange={e => setTitle(e.target.value)}/></label>}
        {mode === 'blank' && <div className="paired">
          <label>Seconds<input type="number" step="any" min=".01" max="120" required
            value={duration} onChange={e => setDuration(e.target.value)}/></label>
          <label>Frames per second<select value={fps} onChange={e => setFps(e.target.value)}>
            {[23.976,24,25,29.97,30,50,59.94,60].map(v => <option key={v}>{v}</option>)}</select></label>
        </div>}
        {mode === 'files' && time > 0 && <label>Place audio at<select value={at} onChange={e => setAt(e.target.value)}>
          <option value="0">Start of project</option><option value={time}>Playhead · {time.toFixed(3)} s</option>
        </select></label>}
        {needFile && mode !== 'adm' && !ffmpeg && <p className="error">Install FFmpeg and ffprobe to import these files.</p>}
        {error && <p className="error" role="alert">{error}</p>}
        <div className="modal-actions"><small>Saved on this computer</small>
          <button className="primary" disabled={(needFile && !files.length) || (mode !== 'files' && files.length > 1)}>
            {busy ? 'Opening…' : fresh ? 'Create project' : 'Import'}</button></div>
      </fieldset>
    </form>
  </Modal>
}

export function Exporter({ session, doc, catalog, flush, close }: {
  session: string, doc: Project, catalog: Catalog, flush: () => Promise<number>, close: () => void
}) {
  const [target, setTarget] = useState('binaural')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState<Report>()
  const targets = [
    ['binaural', 'Binaural', 'Headphone WAV · measured HRTFs'],
    ['stereo', 'Stereo', 'Two-channel speaker WAV'],
    ['5.1', '5.1 surround', 'Six-channel WAV'],
    ['7.1.4', '7.1.4 immersive', 'Twelve-channel WAV'],
    ['adm', 'ADM BWF', 'Editable 7.1.2 bed and moving objects'],
    ['apple', 'Apple Spatial Audio', catalog.apple ? 'APAC 7.1.4 · ' + (doc.video ? 'movie' : 'audio MP4') : 'Requires Apple APAC on macOS 26+'],
    ['movie', 'Headphone movie', doc.video ? 'Original picture · binaural AAC' : 'Attach an MP4 or MOV first'],
  ]
  const render = async () => {
    setBusy(true)
    setError('')
    try {
      const revision = await flush()
      setResult(await api<Report>(projectURL(session) + '/export', 'POST', { revision, format: target }))
    } catch (e) { setError((e as Error).message) } finally { setBusy(false) }
  }
  return <Modal title={result ? 'Mix exported' : 'Export mix'} close={close} busy={busy}>
    {result ? <>
      <div className="receipt"><CheckCircle2 size={42}/><strong>{result.file}</strong>
        <span>{result.channels} channels · {result.duration.toFixed(2)} s · {(result.bytes / 1e6).toFixed(1)} MB</span>
        <small>Saved to {session}/exports</small>
        {result.trimDb !== 0 && <small>Applied {result.trimDb.toFixed(2)} dB to prevent clipping.</small>}
        {result.peakDb === null && <span className="error">Silent output. Check mute and solo.</span>}
      </div>
      <div className="modal-actions"><button className="outline" onClick={() => setResult(undefined)}>Another format</button>
        <a className="primary" href={projectURL(session) + '/export/' + result.file} download><Download/>Download</a></div>
    </> : <>
      <div className="formats">
        {targets.map(([value, label, detail]) => <button key={value} aria-pressed={target === value}
          disabled={busy || (value === 'apple' && !catalog.apple) || (value === 'movie' && (!doc.video || !catalog.ffmpeg))}
          onClick={() => { setTarget(value); setError('') }}>
          {value === 'movie' || (value === 'apple' && doc.video) ? <FileVideo2/> : <FileAudio2/>}
          <span><strong>{label}</strong><small>{detail}</small></span>
          {target === value && <CheckCircle2 size={18}/>}</button>)}
      </div>
      {doc.tracks.some(t => t.solo || t.mute) && <p>Mute and solo are active in this export.</p>}
      {(target === 'apple' || target === 'adm') && <p>Dolby Atmos streaming delivery requires a separate licensed encoder.</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <div className="modal-actions"><small>48 kHz · {doc.duration.toFixed(2)} s</small>
        <button className="primary" disabled={busy} onClick={render}>{busy ? 'Rendering…' : 'Export mix'}</button></div>
    </>}
  </Modal>
}
