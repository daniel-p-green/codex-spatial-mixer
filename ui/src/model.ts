import type { CSSProperties } from 'react'

export type XYZ = [number, number, number]
export type Key = [number, ...XYZ]
export type Mode = 'near' | 'mid' | 'far' | 'off'
export type Target = 'binaural' | 'stereo'
export type Track = {
  id: string, source: string, name: string, kind: 'bed' | 'object', frames: number,
  gain: number, mute: boolean, solo: boolean, at: number, keys: Key[], size: number,
  mode: Mode, levels: [number, number][]
}
export type Project = {
  version: number, title: string, revision: number, fps: number, duration: number,
  master: number, tracks: Track[], art?: string,
  video: { proxy: string, name: string, source: string, duration: number } | null
}
export type Catalog = {
  projects: { key: string, title: string, revision: number }[],
  first: string, apple: boolean, ffmpeg: boolean
}
export type Report = {
  file: string, duration: number, channels: number, bytes: number,
  trimDb: number, peakDb: number | null, revision: number
}
export type Edit = (doc: Project, group?: string) => void
export type Update = (props: Partial<Track>, group?: string) => void

export const colors = ['#55c7af', '#ff8000', '#a7a0ff', '#76bff8', '#ffdf61',
  '#f894b8', '#9ed96b', '#ed9565', '#74e4ed', '#cd85ff', '#e0bc89', '#dddddf']
export const color = (i: number) => colors[i % colors.length]
export const tint = (i: number) => ({ '--track': color(i) }) as CSSProperties
export const number = (i: number) => String(i + 1).padStart(2, '0')
export const clamp = (v: number, lo = 0, hi = 1) => Math.max(lo, Math.min(hi, v))
export const round = (v: number) => Math.round(v * 10000) / 10000
export const gain = (db: number) => Math.pow(10, db / 20)
export const formatDB = (db: number) => (db > 0 ? '+' : '') + db.toFixed(1) + ' dB'
export const projectURL = (key: string) => 'api/' + encodeURIComponent(key)

export function timecode(t: number, fps: number) {
  const base = Math.round(fps)
  const frames = Math.round(t * fps)
  return [Math.floor(frames / (base * 3600)), Math.floor(frames / (base * 60)) % 60,
    Math.floor(frames / base) % 60, frames % base].map(x => String(x).padStart(2, '0')).join(':')
}

export function position(keys: Key[], time: number): XYZ {
  if (!keys.length) return [0, 0, 0]
  let lo = 0, hi = keys.length - 1
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1
    if (keys[mid][0] < time) lo = mid
    else hi = mid
  }
  const a = keys[lo], b = keys[hi]
  const f = a === b ? 0 : clamp((time - a[0]) / (b[0] - a[0]))
  return [1, 2, 3].map(i => a[i] + f * (b[i] - a[i])) as XYZ
}

export function indexAt(keys: number[][], t: number) {
  return keys.findIndex(k => Math.abs(k[0] - t) < 0.5 / 48000)
}

export function putKey(keys: Key[], t: number, xyz: XYZ): Key[] {
  const out = [...keys], index = indexAt(keys, t)
  if (index >= 0) out[index] = [t, ...xyz]
  else out.push([t, ...xyz])
  return out.sort((a, b) => a[0] - b[0])
}

export async function request(path: string, method = 'GET', data?: object, signal?: AbortSignal) {
  const form = data instanceof FormData
  const response = await fetch(path, {
    method, signal,
    headers: { 'X-Soundstage': '1', ...(!form && data ? { 'Content-Type': 'application/json' } : {}) },
    body: form ? data : data ? JSON.stringify(data) : undefined,
  })
  if (!response.ok) {
    const problem = await response.json().catch(() => ({}))
    throw new Error(problem.error || 'Soundstage could not complete this request.')
  }
  return response
}

export async function api<T>(path: string, method = 'GET', data?: object): Promise<T> {
  return (await request(path, method, data)).json()
}
