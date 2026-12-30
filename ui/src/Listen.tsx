import { memo, useMemo } from 'react'
import { AudioLines, BellRing, CloudRain, Footprints, Headphones, TrainFront, Wind } from 'lucide-react'
import { color, number, position, tint, type Key, type Track, type XYZ } from './model'
import type { Analysis } from './audio'

// Match recognisable sources to their lane. Any other object retains its mixer number.
function symbol(track: Track) {
  if (track.kind === 'bed') return AudioLines
  switch (track.name.toLowerCase()) {
    case 'express': case 'train': return TrainFront
    case 'air brakes': case 'wind': return Wind
    case 'footsteps': return Footprints
    case 'signal': case 'bell': return BellRing
    case 'rain': return CloudRain
  }
}

export function TrackSymbol({ track, index }: { track: Track, index: number }) {
  const Icon = symbol(track)
  return Icon ? <Icon aria-hidden="true"/> : <b>{number(index)}</b>
}

function direction(t: Track, time: number) {
  if (t.kind === 'bed') return '7.1.2 bed'
  const [x, y, z] = position(t.keys, time)
  const compass = ['Front', 'Front right', 'Right', 'Rear right', 'Rear', 'Rear left', 'Left', 'Front left']
  const side = compass[(Math.round(Math.atan2(x, y) * 4 / Math.PI) + 8) % 8]
  if (Math.hypot(x, y) < .12) return z > .25 ? 'Overhead' : 'Center'
  return side + (z >= .55 ? ' · Above' : '')
}

export function Focus({ track, index, time, silenced }: {
  track: Track, index: number, time: number, silenced: boolean
}) {
  return <div className="listening-focus" style={tint(index)}>
    <TrackSymbol track={track} index={index}/>
    <strong title={track.name}>{track.name}</strong>
    <span>{silenced ? 'Muted' : direction(track, time)}</span>
  </div>
}

const polar = (angle: number, x: number, y: number) => [x * Math.cos(angle), y * Math.sin(angle)]
const gridTicks = Array.from({ length: 120 }, (_, i) => {
  const angle = i * Math.PI / 60, major = i % 5 === 0
  return <path key={i} d={'M' + polar(angle, 425, 231) + 'L' + polar(angle, major ? 450 : 437, major ? 251 : 241)}
    strokeWidth={major ? 2.8 : 1.8} opacity={major ? .78 : .5}/>
})

const Room = memo(function Room() {
  return <>
    <defs>
      <radialGradient id="room">
        <stop offset="0" stopColor="#1c3037"/><stop offset=".65" stopColor="#122027"/>
        <stop offset="1" stopColor="#0b1014" stopOpacity="0"/>
      </radialGradient>
      <pattern id="dots" width="32" height="24" patternUnits="userSpaceOnUse">
        <circle r="1.6" fill="#abc0c8" cx="16" cy="12" opacity=".31"/>
      </pattern>
      <radialGradient id="seat" cx=".45" cy="0" r=".98">
        <stop offset="0" stopColor="#35434b"/><stop offset=".8" stopColor="#11191e"/>
      </radialGradient>
      <linearGradient id="rim" x2="0" y2="1">
        <stop stopColor="#e0e8ed"/><stop stopColor="#435660" offset="1"/>
      </linearGradient>
    </defs>
    <ellipse rx="540" ry="303" fill="url(#room)"/>
    <ellipse rx="433" ry="233" fill="url(#dots)"/>
    <g fill="none" stroke="#92aab6">
      <path d="M-456 0H456M0 -261V261" strokeWidth="1.7" strokeDasharray="6 9" opacity=".5"/>
      {[.25, .5, .75, 1].map(r => <ellipse key={r} rx={425*r} ry={231*r}
        strokeWidth={r === 1 ? 2.3 : 1.6} opacity={r === 1 ? .52 : .32}/>)}
      {gridTicks}
    </g>
    <g fontSize="25" fontWeight="600" textAnchor="middle" fill="#bac8ce" letterSpacing="4">
      <text y="-284">FRONT</text><text y="292">REAR</text>
      <text x="-488" y="11" fontSize="30">L</text><text x="492" y="11" fontSize="30">R</text>
    </g>
  </>
})

function Listener({ spectrum }: { spectrum?: number[][] }) {
  return <g className="listener">
    <circle r="66" cy="5" fill="#03090e" opacity=".65"/>
    <g className="reactive">{spectrum?.map((ear, i) => ear.map((power, k) => {
      const angle = (i ? 1 : -1) * Math.PI * (.09 + .82 * k / (ear.length - 1))
      const s = Math.sin(angle), c = -Math.cos(angle), end = 71 + 25 * power
      return <line key={i + '-' + k} x1={68*s} y1={68*c} x2={end*s} y2={end*c}
        stroke="#b0e4db" strokeWidth="3.3" strokeLinecap="round" opacity={.25 + .75 * power}/>
    }))}</g>
    <path d="M-10 -66L0 -81L10 -66Z" fill="#f7fafa" stroke="#121a1d" strokeWidth="2"/>
    <circle r="58" fill="url(#seat)" stroke="url(#rim)" strokeWidth="3.4"/>
    <Headphones size={64} x={-32} y={-33} color="white"/>
  </g>
}

// Project the real key positions, separating the badge from the anchor where
// necessary. The locator below an elevated sound remains on the floor.
function project([x, y, z]: XYZ) {
  const floor = -220 * y
  return { x: x * (394 - 21 * y), y: floor - z * (108 - 64 * y), floor }
}

function route(keys: Key[], time: number, start = 0) {
  const pair = (xyz: XYZ) => {
    const p = project(xyz)
    return Math.round(p.x * 10) / 10 + ',' + Math.round(p.y * 10) / 10
  }
  const pts = [pair(position(keys, start))]
  for (const [t, x, y, z] of keys) {
    if (t >= time) break
    if (t > start) pts.push(pair([x, y, z]))
  }
  pts.push(pair(position(keys, time)))
  return 'M' + pts.join('L')
}

function Trail({ track, time, ink }: { track: Track, time: number, ink: string }) {
  const keys = useMemo(() => {
    const n = track.keys.length, stride = Math.ceil(n / 320)
    return track.keys.filter((_, i) => i % stride === 0 || i === n - 1)
  }, [track.keys])
  // Bound SVG detail only. The moving pin and current end use all original keys.
  const full = useMemo(() => route(keys, keys[keys.length - 1][0]), [keys])
  const current = position(track.keys, time)
  const shown: Key[] = [...keys.filter(k => k[0] < time), [time, ...current]]
  const traveled = route(shown, time)
  return <g stroke={ink} strokeWidth="5" strokeLinecap="round" strokeLinejoin="round" fill="none" pointerEvents="none">
    <path d={full} stroke="#060b0f" strokeWidth="11" opacity=".55"/>
    <path d={full} strokeDasharray="6 12" opacity=".85"/>
    <path d={traveled}/>
    <path d={route(shown, time, Math.max(0, time - .55))} strokeWidth="18" opacity=".16"/>
    {keys.length <= 32 && keys.map(([t,x,y,z]) => {
      const p = project([x,y,z])
      return <circle key={t} cx={p.x} cy={p.y} r="5.6" strokeWidth="2.6" fill={t <= time ? '#fff4df' : '#0b1014'}/>
    })}
  </g>
}

type Point = { index: number, x: number, y: number, floor: number, label: number, extra: number[] }

function layout(tracks: Track[], selected: number, time: number) {
  const placed: Point[] = []
  const order = tracks.map((_, i) => i).sort((a,b) => Number(b === selected) - Number(a === selected))
  for (const index of order) {
    const track = tracks[index]
    if (track.kind !== 'object') continue
    const { x, y, floor } = project(position(track.keys, time))
    // Keep the chosen source on its route when it crosses the listener.
    // Lift secondary badges around the center and reserve the front label.
    const room = 115
    let label = Math.max(y, -273 + 52 * Math.exp(-((x / 105) ** 2)))
    if (index !== selected && Math.hypot(x, y) < room) {
      label = -Math.sqrt(room * room - x * x)
    }
    // Try both sides of a collision, including when two imports default to
    // front center. Stack the overflow on the nearest pin in a dense scene.
    const gap = (p: Point) => p.index === selected ? 83 : 70
    const clear = (at: number) => placed.every(p => Math.hypot(x - p.x, at - p.label) >= gap(p) - .001)
    if (!clear(label)) {
      const close = placed.filter(p => Math.abs(x - p.x) < gap(p))
        .sort((a,b) => Math.hypot(x - a.x, y - a.y) - Math.hypot(x - b.x, y - b.y))
      const free = close.flatMap(p => {
        const dy = Math.sqrt(gap(p) ** 2 - (x - p.x) ** 2)
        return [p.label - dy, p.label + dy]
      }).find(at => Math.abs(at) <= 244 && Math.abs(at - y) <= 115 && Math.hypot(x, at) >= room && clear(at))
      if (free === undefined) {
        close[0].extra.push(index)
        continue
      }
      label = free
    }
    placed.push({ index, x, y, floor, label, extra: [] })
  }
  return placed.reverse()
}

function Marker({ point, track, selected, silenced, level, attack, choose }: {
  point: Point, track: Track, selected: boolean, silenced: boolean, level: number,
  attack: number, choose: () => void
}) {
  const { x, y, floor, index, label, extra } = point, ink = color(index)
  const Icon = symbol(track), r = selected ? 42 : 29, size = selected ? 50 : 35
  const opacity = silenced ? .32 : selected ? 1 : .59 + .41 * level
  return <g className="sound-pin" transform={'translate(' + x + ' ' + label + ')'} opacity={opacity}
    color={ink} onClick={choose} role="button" aria-label={'Follow ' + track.name} aria-pressed={selected}
    aria-description={extra.length ? extra.length + ' more sounds. Select again to cycle.' : undefined}
    tabIndex={0} onKeyDown={e => {
      if (e.key === 'Enter' || e.code === 'Space') { e.preventDefault(); choose() }
    }}>
    <title>{track.name}{extra.length ? ' · Select again to cycle overlapping sounds' : ''}</title>
    <g pointerEvents="none">
      {Math.abs(floor - label) > r + 4 && <>
        <path d={'M0 0V' + (floor - label)} stroke={ink} strokeWidth="2.2" strokeDasharray="4 5" opacity=".72"/>
        <ellipse cy={floor - label} rx="6" ry="4" fill={ink}/>
      </>}
      {Math.abs(y - label) > r && <circle cy={y - label} r="5" fill={ink}/>}
      <g className="reactive">
        <circle r={1.75*r + level*r} fill={'url(#halo-' + index + ')'} opacity={level}/>
        <circle r={r + 8 + 16*level} fill="none" stroke={ink} opacity={.18 + .5*level} strokeWidth={selected ? 3 : 2}/>
        {attack >= 0 && <circle r={r + 65 * attack} stroke={ink} fill="none" opacity={.72 * (1 - attack) ** 2} strokeWidth="3"/>}
      </g>
    </g>
    <circle r={r + 9} fill="transparent"/>
    <circle cy="3" r={r + 3} fill="#080d11"/>
    <circle className="badge" r={r} fill={selected ? ink : '#101a20'} stroke={selected ? '#ffffff96' : ink} strokeWidth="2.7"/>
    <g color={selected ? '#171411' : ink}>
      {Icon ? <Icon x={-size/2} y={-size/2} size={size}/>
        : <text textAnchor="middle" fill="currentColor" fontSize={size * .8} y={size * .29} fontWeight="640">{number(index)}</text>}
    </g>
    {extra.length > 0 && <g transform={'translate(' + (r + 10) + ' -' + r * .6 + ')'}>
      <rect x="-23" y="-16" width="46" height="32" rx="15" fill="#24333a" stroke={ink} strokeWidth="2"/>
      <text y="7" fontSize="20" fontWeight="600" textAnchor="middle" fill="white">+{extra.length}</text>
    </g>}
  </g>
}

export function ListeningRoom({ tracks, time, selected, select, analysis }: {
  tracks: Track[], time: number, selected: number, select: (index: number) => void, analysis?: Analysis
}) {
  const current = tracks[selected], bed = tracks.findIndex(t => t.kind === 'bed')
  const solo = tracks.some(t => t.solo)
  const level = analysis?.levels[bed] ?? 0
  return <section className="listening-room" aria-label="Listening room">
    <svg viewBox="-540 -331 1080 652" role="group" aria-label="Sound positions around the listener">
      <Room/>
      <defs>{tracks.map((t,i) => <radialGradient key={t.id} id={'halo-' + i}>
        <stop stopColor={color(i)} stopOpacity=".55"/><stop offset=".46" stopColor={color(i)} stopOpacity=".17"/>
        <stop offset="1" stopColor={color(i)} stopOpacity="0"/>
      </radialGradient>)}</defs>
      {bed >= 0 && <g fill="none" stroke={color(bed)}>
        <ellipse rx={425} ry={231} opacity={selected === bed ? .9 : .2} strokeWidth={selected === bed ? 5 : 2}/>
        <ellipse className="reactive" rx={425} ry={231} opacity={level * .09} strokeWidth={8 + level * 26}/>
      </g>}
      {current?.keys.length > 1 && <Trail track={current} time={time} ink={color(selected)}/>}
      <Listener spectrum={analysis?.spectrum}/>
      {layout(tracks, selected, time).map(point => {
        const i = point.index, t = tracks[i]
        const next = point.extra.find(j => j > i) ?? point.extra[0] ?? i
        return <Marker key={t.id} point={point} track={t} selected={i === selected}
          silenced={t.mute || solo && !t.solo} level={analysis?.levels[i] ?? 0}
          attack={analysis?.attacks[i] ?? -1} choose={() => select(i === selected ? next : i)}/>
      })}
    </svg>
  </section>
}
