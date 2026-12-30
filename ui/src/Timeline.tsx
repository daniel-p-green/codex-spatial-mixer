import { ChevronDown, Headphones, Pause, Play, Repeat, SkipBack, Volume1, Volume2, VolumeX, ZoomIn, ZoomOut } from 'lucide-react'
import { memo, useEffect, useMemo, useRef, useState, type CSSProperties, type PointerEvent } from 'react'
import { TrackSymbol } from './Listen'
import { api, clamp, number, projectURL, timecode, tint, type Project, type Target, type Track } from './model'

function elapsed(time: number, fractions = false) {
  const pad = (n: number) => String(n).padStart(2, '0')
  const ticks = Math.floor(time * 100 + 1e-6)
  return pad(Math.floor(ticks / 6000)) + ':' + pad(Math.floor(ticks / 100) % 60) + (fractions ? '.' + pad(ticks % 100) : '')
}

type TransportProps = {
  listening: boolean,
  doc: Project, time: number, playing: boolean, toggle: () => void, seek: (n: number) => void,
  loop: boolean, repeat: () => void, meters: number[], target: Target, setTarget: (n: Target) => void,
  volume: number, setVolume: (v: number) => void, zoom: number, setZoom: (z: number) => void,
  loading: number, master: (gain: number) => void
}

export function Transport({ doc, time, playing, toggle, seek, listening, loop, repeat, meters, target, setTarget,
  volume, setVolume, zoom, setZoom, loading, master }: TransportProps) {
  const before = useRef(volume)
  const [edit, setEdit] = useState(false)
  useEffect(() => { if (listening) setEdit(false) }, [listening])
  return <div className="transport">
    <div className="transport-actions">
      <button className="icon" aria-label="Return to start" title="Return to start" onClick={() => seek(0)}><SkipBack/></button>
      <button className="primary play" aria-label={playing ? 'Pause' : 'Play'} title="Play / Pause (Space)"
        disabled={!doc.tracks.length} onClick={toggle}>{playing ? <Pause fill="currentColor"/> : <Play fill="currentColor"/>}</button>
      <button className="icon" aria-label="Loop" title="Loop" aria-pressed={loop} onClick={repeat}><Repeat/></button>
    </div>
    <div className="clock"><strong>{listening ? elapsed(time, true) : timecode(time,doc.fps)}</strong>
      <span> / {listening ? elapsed(doc.duration) : timecode(doc.duration,doc.fps)}</span></div>
    <span className="spacer"/>
    <label className="monitor select" title={loading ? 'Rendering ' + loading + ' tracks' : 'Monitor mix'}>
      <Headphones size={19}/><select value={target} aria-label="Monitor mix" onChange={e => setTarget(e.target.value as Target)}>
        <option value="binaural">Binaural</option><option value="stereo">Stereo</option>
      </select><ChevronDown size={16}/>{loading > 0 && <i className="loading"/>}
    </label>
    <div className="meters-wrap">
      <button className="meters" aria-label={listening ? 'Left and right output levels' : 'Master trim'}
        disabled={listening} onClick={() => setEdit(!edit)}
        title={listening ? 'Left and right levels before monitor volume' : 'Master trim ' + doc.master.toFixed(1) + ' dB · Click to edit'}>
        {[0, 1].map(i => {
          const db = meters[i] ?? -100
          return <span className="meter" key={i}><small>{i ? 'R' : 'L'}</small>
            <i><em style={{ clipPath: 'inset(0 ' + 100 * (1 - clamp((db + 60) / 60)) + '% 0 0)' }}/></i>
            <small>{db < -72 ? '−∞' : db.toFixed(1)} dB</small></span>
        })}
      </button>
      {!listening && edit && <div className="master-pop">
        <label>Master trim <output>{doc.master.toFixed(1)} dB</output></label>
        <input type="range" min={-60} max={12} step={.1} value={doc.master}
          style={{ '--amount': (doc.master + 60) / .72 + '%' } as CSSProperties} aria-label="Master trim dB"
          onChange={e => master(+e.target.value)} onDoubleClick={() => master(0)}/>
        <button onClick={() => setEdit(false)}>Done</button>
      </div>}
    </div>
    <div className="monitor-vol">
      <button className="icon" aria-label={volume ? 'Mute monitor' : 'Unmute monitor'}
        title="Monitor only" onClick={() => {
          if (volume) { before.current = volume; setVolume(0) } else setVolume(before.current || .8)
        }}>{volume > .5 ? <Volume2/> : volume > 0 ? <Volume1/> : <VolumeX/>}</button>
      <input type="range" min={0} max={1} step={.01} value={volume} aria-label="Monitor volume"
        style={{ '--amount': volume * 100 + '%' } as CSSProperties}
        onChange={e => setVolume(+e.target.value)}/>
    </div>
    {!listening && <div className="zoom">
      <button className="outline icon" aria-label="Zoom out" disabled={zoom <= 1} onClick={() => setZoom(zoom / 2)}><ZoomOut/></button>
      <button className="outline icon" aria-label="Zoom in" disabled={zoom >= 16} onClick={() => setZoom(zoom * 2)}><ZoomIn/></button>
    </div>}
  </div>
}

const Wave = memo(function Wave({ session, track, duration, active, jump, fail, zoom }: {
  session: string, track: Track, duration: number, active: boolean, zoom: number,
  jump: (t: number) => void, fail: (s: string) => void
}) {
  const [peaks, setPeaks] = useState<number[]>([])
  useEffect(() => {
    let done = false
    api<number[]>(projectURL(session) + '/wave/' + track.id)
      .then(r => { if (!done) setPeaks(r) }).catch(e => { if (!done) fail(e.message) })
    return () => { done = true }
  }, [session, track.id, fail])
  const wave = useMemo(() => {
    if (!peaks.length) return ''
    const max = Math.max(...peaks, 1e-7)
    const outline = peaks.map((v, i) => i + ',' + (24 * Math.pow(v / max, .63)).toFixed(2))
    return 'M0,0L' + outline.join(' ') + 'L' + (peaks.length - 1) + ',0Z'
  }, [peaks])
  const marks = useMemo(() => {
    // Prune only the display. Dense source automation remains sample-addressable.
    const gap = duration / (38 * zoom)
    let last = -Infinity
    return track.keys.filter(k => {
      if (k[0] - last < gap) return false
      last = k[0]
      return true
    })
  }, [track.keys, duration, zoom])
  return <div className="wave">
    <svg preserveAspectRatio="none" viewBox={'0 -26 ' + Math.max(1, peaks.length) + ' 52'}
      style={{ left: (100 * track.at / duration) + '%', width: (100 * track.frames / 48000 / duration) + '%' }}>
      <path d={wave}/><path d={wave} transform="scale(1,-1)"/>
      <line x1="0" x2="100%" y1="0" y2="0" stroke="currentColor" strokeWidth=".7"/>
    </svg>
    {active && marks.map(k => <button key={k[0]} className="key-marker"
      style={{ left: clamp(k[0] / duration, .005 / zoom, 1 - .005 / zoom) * 100 + '%' }}
      onPointerDown={e => e.stopPropagation()} title={'Go to ' + k[0].toFixed(3) + ' s'}
      aria-label={'Keyframe at ' + k[0] + ' seconds'} onClick={() => jump(k[0])}/>)}
  </div>
})

export function Timeline({ session, doc, time, select, selected, seek, zoom, fail, listening, levels }: {
  listening: boolean, levels?: number[],
  session: string, doc: Project, time: number, selected: number, select: (i: number) => void,
  seek: (t: number) => void, zoom: number, fail: (s: string) => void
}) {
  const [left, setLeft] = useState(0)
  const main = useRef<HTMLDivElement>(null)
  const rows = useRef<HTMLDivElement>(null)
  const duration = doc.duration, span = duration / zoom
  const solo = doc.tracks.some(track => track.solo)
  const offset = clamp(left, 0, duration - span)
  const x = (time - offset) / span
  useEffect(() => {
    if (x < 0 || x > 1) setLeft(clamp(time - span * .25, 0, duration - span))
  }, [x, time, span, duration])
  useEffect(() => {
    const box = rows.current, item = box?.children[selected] as HTMLElement | undefined
    if (!item || !box) return
    if (item.offsetTop < box.scrollTop) box.scrollTop = item.offsetTop
    else if (item.offsetTop + item.offsetHeight > box.scrollTop + box.clientHeight)
      box.scrollTop = item.offsetTop + item.offsetHeight - box.clientHeight
  }, [selected, listening])
  const step = [.001,.002,.005,.01,.02,.05,.1,.2,.25,.5,1,2,3,5,10,15,20,30].find(v => span / v <= 10) ?? 30
  const ticks = []
  for (let i = Math.ceil(offset / step - 1e-6); i * step <= offset + span + 1e-6; i++)
    ticks.push({ label: +(i * step).toFixed(3) + 's', at: (i * step - offset) / span * 100 })
  const scrubbing = useRef(false)
  function scrub(e: PointerEvent) {
    if (!main.current) return
    const rect = main.current.getBoundingClientRect()
    const f = clamp((e.clientX - rect.left) / rect.width)
    seek(clamp(Math.round((offset + f * span) * doc.fps) / doc.fps, 0, duration))
  }
  function down(e: PointerEvent) {
    scrubbing.current = true
    e.currentTarget.setPointerCapture(e.pointerId)
    scrub(e)
  }
  const events = { onPointerDown: down, onPointerMove: (e: PointerEvent) => { if (scrubbing.current) scrub(e) },
    onLostPointerCapture: () => { scrubbing.current = false } }
  const styles = { '--offset': -100 * offset / span + '%', '--zoom': zoom, '--tick': 100 * step / (span * 8) + '%' } as CSSProperties
  return <section className="timeline" style={styles} aria-label="Timeline">
    <div className="ruler" ref={main} {...events} role="slider" aria-label="Playhead"
      tabIndex={0} aria-valuemin={0} aria-valuemax={duration} aria-valuenow={+time.toFixed(4)} aria-valuetext={elapsed(time, true)}>
      {ticks.map(t => <span key={t.label} style={{ left: t.at + '%' }}>{t.label}</span>)}
    </div>
    <div className="rows" ref={rows}>
      {doc.tracks.map((t, i) => {
        const muted = t.mute || solo && !t.solo
        return <div className={'lane' + (selected === i ? ' chosen' : '') + (muted ? ' silenced' : '')} key={t.id} style={tint(i)}>
          <button className="lane-name" title={t.name + (muted ? ' · Muted' : '')} onClick={() => select(i)}
            aria-pressed={listening ? selected === i : undefined}>
            {listening ? <span className="lane-symbol" style={{ '--energy': levels?.[i] ?? 0 } as CSSProperties}>
              {muted ? <VolumeX aria-label="Muted"/> : <TrackSymbol track={t} index={i}/>}
            </span> : <><i/><b>{number(i)}</b></>}
            <strong>{t.name}</strong>
          </button>
          <div className="lane-audio" {...events}
            onPointerDown={e => {
              // Wait for a tap on touch screens. A vertical pan cancels the
              // pointer instead of seeking as the user scrolls through tracks.
              if (listening && e.pointerType === 'touch') return
              select(i)
              down(e)
            }}
            onPointerUp={e => {
              if (listening && e.pointerType === 'touch') { select(i); scrub(e) }
            }}>
            <Wave session={session} zoom={zoom} track={t} duration={duration} active={!listening && selected === i} jump={seek} fail={fail}/>
          </div>
        </div>
      })}
    </div>
    <div className="cursor-area"><div className="cursor" style={{ left: (clamp(x) * 100) + '%' }}/></div>
  </section>
}
