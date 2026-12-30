import { ChevronDown, ChevronLeft, ChevronRight, Diamond, Maximize2, Minimize2, MoreHorizontal, Plus, Speaker, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState, type CSSProperties } from 'react'
import { clamp, formatDB, indexAt, number, position, projectURL, putKey, round, tint,
  type Mode, type Project, type Track, type Update, type XYZ } from './model'

function Slider({ value, min, max, step, name, change, reset }: {
  value: number, min: number, max: number, step: number, name: string,
  change: (n: number) => void, reset?: number
}) {
  return <input type="range" aria-label={name} min={min} max={max} step={step} value={value}
    style={{ '--amount': (value - min) / (max - min) * 100 + '%' } as CSSProperties}
    onChange={e => change(Number(e.target.value))}
    onDoubleClick={() => reset !== undefined && change(reset)}/>
}

export function Strips({ tracks, selected, select, change, add, hidden }: {
  hidden?: boolean,
  tracks: Track[], selected: number, select: (i: number) => void,
  change: (i: number, patch: Partial<Track>, group?: string) => void, add: () => void
}) {
  const list = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const box = list.current, item = box?.children[selected] as HTMLElement | undefined
    if (!box || !item) return
    if (item.offsetTop < box.scrollTop) box.scrollTop = item.offsetTop
    else if (item.offsetTop + item.offsetHeight > box.scrollTop + box.clientHeight)
      box.scrollTop = item.offsetTop + item.offsetHeight - box.clientHeight
  }, [selected, hidden])
  if (hidden) return null
  return <section className="strips" aria-label="Mix tracks">
    <div className="section-heading">
      <h2>Tracks <span>({tracks.length})</span></h2>
      <button className="icon outline" aria-label="Add tracks" title="Add tracks" onClick={add}><Plus/></button>
    </div>
    <div className="strip-list" ref={list}>
      {!tracks.length && <button className="add-empty" onClick={add}><Plus/> Import audio</button>}
      {tracks.map((t, i) => <div key={t.id} className={'strip ' + (selected === i ? 'chosen' : '')}
        style={tint(i)} onClick={() => select(i)}>
        <span className="track-stripe"/>
        <div className="strip-head">
          <button className="track-name" onClick={() => select(i)} title={t.name}>
            <b>{number(i)}</b><strong>{t.name}</strong>
          </button>
          {(['mute','solo'] as const).map(k => <button key={k} className={'small ' + k}
            aria-label={(k === 'mute' ? 'Mute ' : 'Solo ') + t.name} aria-pressed={t[k]}
            onClick={() => change(i, { [k]: !t[k] })}>{k[0].toUpperCase()}</button>)}
        </div>
        <div className="strip-fader">
          <Slider name={t.name + ' gain'} min={-60} max={12} step={.1} value={t.gain} reset={0}
            change={gain => change(i, { gain }, 'gain' + t.id)}/>
          <output>{formatDB(t.gain)}</output>
        </div>
      </div>)}
    </div>
  </section>
}

function Numeric({ label, value, min, max, set }: {
  label: string, value: number, min: number, max: number, set: (n: number) => void
}) {
  const [text, setText] = useState<string | null>(null)
  return <label>{label}<input type="number" step=".001" min={min} max={max} aria-label={label + ' position'}
    value={text ?? String(Number(value.toFixed(3)))} onFocus={e => e.target.select()}
    onChange={e => {
      setText(e.currentTarget.value)
      const v = e.currentTarget.valueAsNumber
      if (Number.isFinite(v) && v >= min && v <= max) set(round(v))
    }}
    onBlur={e => {
      if (Number.isFinite(e.currentTarget.valueAsNumber) && text !== null && (+text < min || +text > max))
        set(clamp(+text, min, max))
      setText(null)
    }} onKeyDown={e => { if (e.key === 'Enter') e.currentTarget.blur() }}/></label>
}

export function Picture({ doc, session, time, playing, attach }: {
  doc: Project, session: string, time: number, playing: boolean, attach: () => void
}) {
  const ref = useRef<HTMLVideoElement>(null)
  const [large, enlarge] = useState(false)
  const [failed, setFailed] = useState(false)
  useEffect(() => { setFailed(false) }, [doc.video?.proxy])
  useEffect(() => {
    const v = ref.current
    if (!v) return
    if (Math.abs(v.currentTime - time) > (playing ? .065 : .012)) v.currentTime = time
    if (playing && v.paused && !v.ended) void v.play().catch(() => {})
    if (!playing && !v.paused) v.pause()
  }, [playing, time, doc.video])
  useEffect(() => {
    if (!large) return
    const escape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { e.preventDefault(); enlarge(false) }
    }
    // Close the picture first. A second Escape can leave listening mode.
    window.addEventListener('keydown', escape, true)
    return () => window.removeEventListener('keydown', escape, true)
  }, [large])
  return <div className={'picture' + (large ? ' expanded' : '')}>
    {doc.video && !failed ? <video ref={ref} playsInline muted preload="auto"
      src={projectURL(session) + '/picture/' + doc.video.proxy.split('/')[1]}
      onLoadedMetadata={e => { e.currentTarget.currentTime = time }} onError={() => setFailed(true)}/>
    : doc.art && !failed ? <img src="night-crossing.png" alt="Night Crossing, a train arriving in the rain"/>
    : <button className="add-empty" onClick={attach}><Plus/>{failed ? 'Replace preview' : 'Attach picture'}</button>}
    {(doc.video || doc.art) && <button className="icon enlarge" aria-label={large ? 'Close preview' : 'Expand preview'}
      onClick={() => enlarge(!large)}>{large ? <Minimize2/> : <Maximize2/>}</button>}
  </div>
}

export function Inspector({ track: t, index, time, update, seek, stop, remove, duration }: {
  track?: Track, index: number, time: number, update: Update, seek: (t: number) => void,
  stop: () => void, remove: () => void, duration: number
}) {
  const [more, setMore] = useState(false)
  const [name, setName] = useState('')
  const [start, setStart] = useState('')
  useEffect(() => { setMore(false) }, [t?.id])
  if (!t) return <section className="inspector"><h2>No track selected</h2></section>
  const xyz = position(t.keys, time), key = indexAt(t.keys, time)
  const next = t.keys.find(k => k[0] > time + .000011)
  const prev = t.keys[(key >= 0 ? key : next ? t.keys.indexOf(next) : t.keys.length) - 1]
  const setAxis = (axis: number, n: number) => {
    const p: XYZ = [...xyz]
    p[axis] = n
    stop()
    update({ keys: putKey(t.keys, time, p) }, 'axis' + t.id + axis + time)
  }
  const toggle = () => {
    stop()
    if (key === -1) update({ keys: putKey(t.keys, time, xyz.map(round) as XYZ) })
    else if (t.keys.length > 1) update({ keys: t.keys.filter((_, i) => i !== key) })
  }
  const step = key < 0 ? 'Add keyframe' : 'Remove keyframe'
  return <section className="inspector" style={tint(index)} aria-label="Track inspector">
    <div className="inspect-title"><i/><h2 title={t.name}>{t.name}</h2>
      <button className={'icon ' + (more ? 'lit' : '')} aria-label="Track settings"
        onClick={() => { setName(t.name); setStart(String(t.at)); setMore(!more) }}><MoreHorizontal/></button>
    </div>
    {more ? <form className="track-form" onSubmit={e => {
      e.preventDefault()
      if (name.trim()) { update({ name: name.trim(), at: Number(start) }); setMore(false) }
    }}>
      <label>Track name<input value={name} required maxLength={120} onChange={e => setName(e.target.value)}/></label>
      <label>Start (s)<input type="number" required min={0} max={Math.max(0, (Math.round(duration * 48000) - t.frames) / 48000)} step="any"
        value={start} onChange={e => setStart(e.target.value)}/></label>
      <small>{(t.frames / 48000).toFixed(2)} s source · {t.levels.length} gain keys</small>
      <div><button type="button" onClick={() => { remove(); setMore(false) }}><Trash2 size={16}/>Remove</button>
        <button className="primary" disabled={!name.trim()}>Apply</button></div>
    </form> : t.kind === 'bed' ? <div className="bed-info">
      <Speaker size={34}/><h3>7.1.2 bed</h3>
      <span>Ten fixed speaker channels</span>
      <small>L · R · C · LFE · Lss · Rss · Lrs · Rrs · Lts · Rts</small>
    </div> : <>
      <div className="position">
        <div><span>Position</span><small title="Position keys"><Diamond size={14}/>{t.keys.length} {t.keys.length === 1 ? 'key' : 'keys'}</small></div>
        <div className="axes">{['X','Y','Z'].map((axis, i) => <Numeric key={axis} label={axis}
          min={i === 2 ? 0 : -1} max={1} value={xyz[i]} set={n => setAxis(i, n)}/>)}</div>
      </div>
      <div className="size-control"><span>Size</span><Slider min={0} max={1} step={.01} name="Object size"
        value={t.size} reset={0} change={size => update({ size }, 'size' + t.id)}/>
        <output>{Math.round(100 * t.size)} %</output></div>
      <label className="mode-control">Binaural<span className="select">
        <select value={t.mode} aria-label="Binaural distance"
          onChange={e => update({ mode: e.target.value as Mode })}>
          <option value="near">Near</option><option value="mid">Mid</option>
          <option value="far">Far</option><option value="off">Off</option>
        </select><ChevronDown size={16}/></span></label>
      <div className="key-controls">
        <button className="outline" disabled={!prev} onClick={() => prev && seek(prev[0])}
          aria-label="Previous keyframe"><ChevronLeft size={16}/><Diamond size={13}/></button>
        <button className="outline" disabled={key >= 0 && t.keys.length === 1} onClick={toggle}>
          <Diamond size={15} fill={key >= 0 ? 'var(--track)' : 'none'}/>{step}</button>
        <button className="outline" disabled={!next} onClick={() => next && seek(next[0])}
          aria-label="Next keyframe"><Diamond size={13}/><ChevronRight size={16}/></button>
      </div>
    </>}
  </section>
}
