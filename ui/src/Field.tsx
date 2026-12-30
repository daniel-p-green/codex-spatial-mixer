import { Headphones, Speaker } from 'lucide-react'
import { useEffect, useRef, useState, type PointerEvent } from 'react'
import { clamp, color, number, position, putKey, round, type Key, type Track, type XYZ } from './model'

type View = 'Room' | 'Top' | 'Front'
type Props = {
  hidden?: boolean, tracks: Track[], selected: number, time: number, select: (i: number) => void,
  change: (i: number, keys: Key[], group?: string) => void, stop: () => void,
  seek: (time: number) => void
}

function project(view: View, [x, y, z]: XYZ) {
  if (view === 'Top') return [360 + x * 296, 214 - y * 174]
  if (view === 'Front') return [360 + x * 296, 388 - z * 345]
  const depth = (1 - y) / 2
  return [360 + x * (207 + 134 * depth), 156 + depth * 241 - z * (141 + 100 * depth)]
}

function coords(view: View, u: number, v: number, original: XYZ): XYZ {
  const [,,z] = original
  if (view === 'Front') return [round(clamp((u - 360) / 296, -1)), original[1], round(clamp((388 - v) / 345))]
  if (view === 'Top') return [round(clamp((u - 360) / 296, -1)), round(clamp((214 - v) / 174, -1)), z]
  const d = clamp((v - 156 + z * 141) / (241 - z * 100))
  return [round(clamp((u - 360) / (207 + 134 * d), -1)), round(1 - 2 * d), z]
}

function Grid({ view }: { view: View }) {
  const point = (a: XYZ) => project(view, a).join(',')
  const grid = Array.from({ length: 17 }, (_, i) => i / 8 - 1)
  const room = view === 'Room'
  const bound = (x: number, y: number): XYZ => view === 'Front' ? [x, 1, (y + 1) / 2] : [x, y, 0]
  const line = (a: XYZ, b: XYZ) => 'M' + point(a) + 'L' + point(b)
  const plane = (z: number) => 'M' + [[-1,1],[1,1],[1,-1],[-1,-1]]
    .map(([x,y]) => point([x,y,z])).join('L') + 'Z'
  const ear = project(view, [0, 0, 0])
  return <g pointerEvents="none" className="geometry" fill="none">
    <g stroke="#393f42" strokeWidth=".78">
      {grid.map(x => <path key={x} d={line(bound(x,-1),bound(x,1))} />)}
      {grid.filter((_, i) => i % 2 === 0 || room).map(y =>
        <path key={y} d={line(bound(-1,y),bound(1,y))} />)}
      {room && [-1,1].map(x => <g key={x}>
        {[-.6, -.2, .2, .6].map(y => <path key={y} d={line([x,y,0],[x,y,1])}/>)}
        <path d={line([x,-1,.5],[x,1,.5])}/>
      </g>)}
      {room && <path d={line([-1,1,.5],[1,1,.5])}/>}
    </g>
    <g stroke="#737a7e" strokeWidth="1.1">
      {room ? <>
        <path d={plane(0)}/>
        <path d={'M' + [[-1,-1],[-1,1],[1,1],[1,-1]].map(([x,y]) => point([x,y,1])).join('L')}/>
        {[-1,1].map(x => [-1,1].map(y => <path key={x + ',' + y} d={line([x,y,0],[x,y,1])}/>))}
      </> : <rect x="64" y={view === 'Top' ? 40 : 43} width="592" height={view === 'Top' ? 348 : 345}/>}
    </g>
    <g textAnchor="middle" fontSize="14" fill="#d5d8da">
      <text x="360" y={room ? 40 : 25}>{view === 'Front' ? 'HEIGHT' : 'FRONT'}</text>
      {[-1, 1].map(x => <g key={x} transform={'translate(' + (360 + x * (room ? 183 : 270)) + ' ' + (room ? 76 : 80) + ')'}>
        <text y="-24">{x < 0 ? 'L' : 'R'}</text>
        <Speaker x="-15" y="-16" size="30" color="#d5d8da" strokeWidth="1.15"/>
      </g>)}
    </g>
    <g transform={'translate(' + ear.join(' ') + ')'}>
      <ellipse cy="1" rx={room ? 83 : 47} ry={room ? 36 : 44} stroke="#686f73" strokeWidth="1"
        fill="#15191c" fillOpacity=".5"/>
      <Headphones x="-19" y="-21" size="38" color="white" strokeWidth="1.55"/>
    </g>
  </g>
}

export function Field({ hidden, tracks, selected, time, select, change, stop, seek }: Props) {
  const [view, setView] = useState<View>('Room')
  const drag = useRef<{ i: number, offset: number[], origin: XYZ, group: string } | null>(null)
  const svg = useRef<SVGSVGElement>(null)
  // Switching views can detach the SVG before it receives lostpointercapture.
  useEffect(() => { if (hidden) drag.current = null }, [hidden])
  if (hidden) return null
  const pointer = (e: PointerEvent) => new DOMPoint(e.clientX, e.clientY)
    .matrixTransform(svg.current!.getScreenCTM()!.inverse())
  const current = tracks[selected]
  const keys = current?.keys ?? []
  const visible = keys.filter((_, i) => i % Math.max(1, Math.ceil(keys.length / 220)) === 0 || i === keys.length - 1)
  const cue = (k: Key) => project(view, [k[1], k[2], k[3]])
  const points = visible.map(k => cue(k).join(',')).join(' ')
  const ordered = tracks.map((t, i) => ({ t, i })).filter(o => o.t.kind === 'object')
    .sort((a, b) => Number(a.i === selected) - Number(b.i === selected))
  const solo = tracks.some(t => t.solo)
  // Reserve the speaker glyphs, object centers and earlier tags. Prefer a tag
  // above and to the right unless it would obscure another sound or label.
  const reserved = ordered.map(({ t }) => {
    const [x,y] = project(view, position(t.keys,time))
    return [x - 11,y - 11,x + 11,y + 11]
  })
  const speaker = view === 'Room' ? 183 : 270
  for (const x of [360 - speaker, 360 + speaker]) reserved.push([x-16,40,x+16,98])
  function place(x: number, y: number, w: number) {
    const candidates = [[12,-39],[-w-12,-39],[12,16],[-w-12,16],[21,-11],[-w-21,-11]]
    const pos = candidates.find(([a,b]) => x + a >= 4 && x + a + w < 716 && y + b >= 8 && y + b < 390
      && reserved.every(([l,t,r,d]) => x + a > r || x + a + w < l || y + b > d || y + b + 22 < t))
      ?? [x + w + 18 > 717 ? -w - 12 : 12, y < 45 ? 16 : -39]
    const [a,b] = pos
    reserved.push([x+a-3, y+b-3, x+a+w+3, y+b+25])
    return pos
  }
  const move = (e: PointerEvent) => {
    const d = drag.current
    if (!d || !e.buttons || !svg.current?.hasPointerCapture(e.pointerId)) return
    const p = pointer(e)
    const xyz = coords(view, p.x - d.offset[0], p.y - d.offset[1], d.origin)
    change(d.i, putKey(tracks[d.i].keys, time, xyz), d.group)
  }
  return <section className="field" aria-label="Spatial field">
    <div className="section-heading"><h2>Spatial field</h2>
      <div className="views">{(['Room', 'Top', 'Front'] as View[]).map(v =>
        <button key={v} aria-pressed={v === view} onClick={() => setView(v)}>{v}</button>)}</div>
    </div>
    <div className="stage">
      <svg ref={svg} viewBox="0 5 720 418" aria-label="Object positions. Drag in Room or Top to pan, or Front to set height."
        onPointerMove={move} onPointerUp={() => drag.current = null}
        onLostPointerCapture={() => drag.current = null} onPointerCancel={() => drag.current = null}>
        <defs><marker id="arrow" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto" markerUnits="strokeWidth">
          <path d="M0 0L6 3L0 6L1.6 3Z" fill={color(selected)}/></marker></defs>
        <Grid view={view}/>
        {visible.length > 1 && <g>
          <polyline points={points} fill="none" stroke={color(selected)} strokeWidth="2.5"
            strokeLinejoin="round" markerEnd="url(#arrow)" />
          {visible.slice(0, -1).map((k, i) => {
            if (i % Math.max(1, Math.ceil(visible.length / 16))) return null
            const [x,y] = cue(k)
            return <circle key={k[0]} cx={x} cy={y} r="3.6" stroke={color(selected)} strokeWidth="1.5"
              fill="#fff" style={{ cursor:'pointer' }} onClick={() => seek(k[0])}><title>{k[0].toFixed(3)} s</title></circle>
          })}
        </g>}
        {ordered.map(({ t, i }) => {
          const xyz = position(t.keys, time), [x,y] = project(view, xyz)
          const [, floor] = project(view, [xyz[0], xyz[1], 0])
          const active = i === selected
          const tag = number(i) + (active ? ' ' + (t.name.length > 18 ? t.name.slice(0, 17) + '…' : t.name) : '')
          const w = 15 + tag.length * 8.2, [dx,dy] = place(x, y, w)
          return <g key={t.id} transform={'translate(' + x + ' ' + y + ')'} className="object"
            opacity={t.mute || (solo && !t.solo) ? .42 : 1} color={color(i)}
            role="button" tabIndex={0} aria-label={'Select ' + t.name + ' in space'}
            onKeyDown={e => { if (e.key === 'Enter') select(i) }}
            onPointerDown={e => {
              e.preventDefault()
              select(i)
              stop()
              const p = pointer(e)
              svg.current!.setPointerCapture(e.pointerId)
              drag.current = { i, offset: [p.x - x, p.y - y], origin: xyz, group: 'pan' + e.timeStamp }
            }}>
            <title>{t.name} · Drag to place a position key</title>
            {view !== 'Top' && <g pointerEvents="none"><path d={'M0,0V' + (floor - y)} stroke="#e3e3e3"
              strokeDasharray="4 4" strokeWidth="1.3" opacity=".82"/>
              <circle cy={floor - y} r="2.3" fill="#92999e"/></g>}
            <circle r="19" fill="transparent"/>
            {active && <><circle r="23" fill="currentColor" opacity=".17"/><circle r="16"
              fill="#101315" stroke="currentColor" strokeWidth="2.4"/></>}
            <circle r={active ? 10 : 8.6} fill="currentColor" stroke="#101315" strokeWidth="1.1"/>
            <rect x={dx} y={dy} width={w} height="22" rx="3.7" stroke="currentColor" fill="#0a0c0f" strokeWidth="1.25"/>
            <text x={dx + w / 2} y={dy + 15.5} fontSize="14" fill="currentColor" textAnchor="middle" fontWeight="600">{tag}</text>
          </g>
        })}
      </svg>
      {!tracks.length && <p className="empty-field">Import audio to place your first sound.</p>}
    </div>
  </section>
}
