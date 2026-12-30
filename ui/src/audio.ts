import { clamp, gain, projectURL, request, type Project, type Target, type Track } from './model'

type Voice = {
  signature: string, buffer?: AudioBuffer, source?: AudioBufferSourceNode, volume?: GainNode,
  abort?: AbortController, timeout?: number, envelope?: Float32Array, firstBlock?: number
}

export type Analysis = { levels: number[], attacks: number[], spectrum: number[][] }

const rate = 60 // envelope samples per second, independent of the display clock
const block = 48000 / rate
const bands = 38

// The monitor PCM already contains clip offsets, gain keys and spatial filters.
// Measure power in both ears before scheduling the buffer, even for anti-phase audio.
function unpack(pcm: Float32Array) {
  const buffer = new AudioBuffer({ length: pcm.length / 2, numberOfChannels: 2, sampleRate: 48000 })
  const l = buffer.getChannelData(0), r = buffer.getChannelData(1)
  const envelope = new Float32Array(Math.ceil(l.length / block))
  for (let k = 0; k < envelope.length; k++) {
    const start = k * block, end = Math.min(l.length, start + block)
    let power = 0
    for (let j = start; j < end; j++) {
      l[j] = pcm[2 * j]
      r[j] = pcm[2 * j + 1]
      power += l[j] * l[j] + r[j] * r[j]
    }
    envelope[k] = Math.sqrt(power / (2 * (end - start)))
  }
  return { buffer, envelope }
}

// Each track is rendered with the exact same filters as the offline print.
// AudioContext schedules all voices against one clock. No DOM timer drives sound.
export class Monitor {
  private voices = new Map<string, Voice>()
  private audio?: AudioContext
  private master?: GainNode
  private phones?: GainNode
  private meters: AnalyserNode[] = []
  private samples = new Float32Array(2048)
  private frequencies = new Float32Array(this.samples.length / 2)
  private zero = 0
  private offset = 0
  private project?: Project
  private active = false
  private waiting = false
  volume = .8

  constructor(public status: (count: number) => void, public fail: (message: string) => void) {}

  get playing() { return this.active || this.waiting }
  get time() {
    return this.active && this.audio ? Math.max(this.offset, this.audio.currentTime - this.zero) : this.offset
  }

  private prepareContext() {
    if (!this.audio) {
      const ctx = new AudioContext({ latencyHint: 'interactive' })
      this.audio = ctx
      this.master = ctx.createGain()
      this.master.channelCount = 2
      this.master.channelCountMode = 'explicit'
      this.phones = ctx.createGain()
      this.phones.gain.value = this.volume
      this.master.connect(this.phones).connect(ctx.destination)
      const split = ctx.createChannelSplitter(2)
      this.master.connect(split)
      for (const ear of [0, 1]) {
        const meter = ctx.createAnalyser()
        meter.fftSize = this.samples.length
        split.connect(meter, ear)
        this.meters.push(meter)
      }
      this.levels()
    }
    void this.audio.resume().catch(e => this.fail(String(e)))
  }

  peaks() {
    return this.meters.map(meter => {
      meter.getFloatTimeDomainData(this.samples)
      let peak = 0
      for (const x of this.samples) peak = Math.max(peak, Math.abs(x))
      return 20 * Math.log10(Math.max(peak, 1e-5))
    })
  }

  // Read at the same absolute transport time used to draw the object positions.
  // The two existing pre-volume analysers use the device's actual sample rate.
  analyse(time: number): Analysis | undefined {
    if (!this.active || !this.audio || !this.project || this.audio.currentTime < this.zero + this.offset) return
    const sample = Math.floor(time * rate)
    const levels: number[] = [], attacks: number[] = []
    for (const track of this.project.tracks) {
      const voice = this.voices.get(track.id)
      const data = voice?.source && voice.envelope
      const level = this.level(track) * gain(this.project.master)
      // Include only complete blocks played by this source since a seek or replacement.
      const first = voice?.firstBlock ?? 0
      const power = (k: number) => clamp((20 * Math.log10((data?.[k] ?? 0) * level) + 57) / 39)
      let peak = 0, attack = -1
      if (data && sample < data.length && level) {
        for (let i = 0; i < 30 && sample - i >= first; i++) {
          const value = power(sample - i)
          peak = Math.max(peak, value - i / 16)
          if (attack < 0 && sample - i >= first + 2 && value > .32 && value - power(sample - i - 2) > .28) attack = i / 30
        }
      }
      levels.push(peak)
      attacks.push(attack)
    }
    const nyquist = this.audio.sampleRate / 2
    const spectrum = this.meters.map(meter => {
      meter.getFloatFrequencyData(this.frequencies)
      const bin = (i: number) => Math.round(45 * Math.pow(Math.min(15000, nyquist) / 45, i / bands)
        * meter.frequencyBinCount / nyquist)
      return Array.from({ length: bands }, (_, i) => {
        const start = bin(i), end = Math.max(start + 1, bin(i + 1))
        let peak = -100
        for (let j = start; j < end; j++) peak = Math.max(peak, this.frequencies[j])
        return clamp((peak + 80) / 52)
      })
    })
    return { levels, attacks, spectrum }
  }

  private update() {
    const pending = [...this.voices.values()].filter(v => v.abort || v.timeout).length
    this.status(pending)
    if (!pending && this.waiting && this.voices.size) this.play()
  }

  private silence(v: Voice, fade = true) {
    if (!v.source || !this.audio) return
    const time = this.audio.currentTime
    if (fade) v.volume?.gain.setTargetAtTime(0, time, .004)
    v.source.stop(time + (fade ? .025 : 0))
    v.source = undefined
    v.volume = undefined
  }

  private cancel(v: Voice) {
    v.abort?.abort()
    window.clearTimeout(v.timeout)
    this.silence(v)
  }

  sync(key: string, doc: Project, target: Target) {
    this.project = doc
    for (const [id, v] of this.voices) {
      if (!doc.tracks.some(t => t.id === id)) {
        this.cancel(v)
        this.voices.delete(id)
      }
    }
    for (const t of doc.tracks) {
      const signature = JSON.stringify([key, target, doc.duration, t.at, t.keys, t.size, t.mode, t.levels])
      const voice = this.voices.get(t.id) ?? { signature: '' }
      if (voice.signature === signature) continue
      voice.signature = signature
      this.voices.set(t.id, voice)
      voice.abort?.abort()
      window.clearTimeout(voice.timeout)
      voice.timeout = window.setTimeout(async () => {
        voice.timeout = undefined
        const ctl = new AbortController()
        voice.abort = ctl
        try {
          const res = await request(projectURL(key) + '/monitor', 'POST',
            { track: t, target, duration: doc.duration }, ctl.signal)
          const pcm = new Float32Array(await res.arrayBuffer())
          if (ctl.signal.aborted || voice.signature !== signature) return
          Object.assign(voice, unpack(pcm))
          if (this.active) this.startVoice(voice, t.id)
        } catch (e) {
          if (!ctl.signal.aborted) {
            this.pause()
            voice.signature = ''
            voice.buffer = undefined
            voice.envelope = undefined
            this.fail(String(e))
          }
        } finally {
          if (voice.abort === ctl) voice.abort = undefined
          this.update()
        }
      }, voice.buffer ? 110 : 0)
    }
    this.levels()
    this.update()
  }

  private level(track: Track) {
    const solo = this.project?.tracks.some(t => t.solo)
    return track.mute || (solo && !track.solo) ? 0 : gain(track.gain)
  }

  levels() {
    if (!this.master || !this.audio || !this.project) return
    const now = this.audio.currentTime
    this.master.gain.setTargetAtTime(gain(this.project.master), now, .008)
    this.phones?.gain.setTargetAtTime(this.volume, now, .008)
    for (const track of this.project.tracks) {
      const node = this.voices.get(track.id)?.volume
      node?.gain.setTargetAtTime(this.level(track), now, .008)
    }
  }

  private startVoice(v: Voice, id: string) {
    const t = this.project?.tracks.find(t => t.id === id)
    if (!t || !v.buffer || !this.audio || !this.master) return
    const ctx = this.audio, replacing = !!v.source
    this.silence(v)
    const when = Math.max(ctx.currentTime, this.zero + this.offset)
    const at = Math.max(0, when - this.zero)
    if (at >= v.buffer.duration) return
    const src = ctx.createBufferSource(), vol = ctx.createGain()
    src.buffer = v.buffer
    src.connect(vol).connect(this.master)
    vol.gain.value = replacing ? 0 : this.level(t)
    vol.gain.setTargetAtTime(this.level(t), when, .004)
    src.start(when, at)
    v.firstBlock = Math.ceil(at * rate - 1e-7)
    v.source = src
    v.volume = vol
  }

  play() {
    if (!this.project?.tracks.length || this.active) return
    this.prepareContext()
    if ([...this.voices.values()].some(v => v.timeout || v.abort)) {
      this.waiting = true
      return
    }
    this.waiting = false
    if ([...this.voices.values()].some(v => !v.buffer)) {
      this.fail('A track could not be monitored. Reload the project and try again.')
      return
    }
    if (this.offset >= this.project.duration - .0001) this.offset = 0
    this.zero = this.audio!.currentTime + .018 - this.offset
    this.active = true
    this.voices.forEach((v, id) => this.startVoice(v, id))
  }

  pause() {
    this.offset = this.time
    this.active = false
    this.waiting = false
    this.voices.forEach(v => this.silence(v))
  }

  seek(time: number) {
    const was = this.playing
    this.pause()
    this.offset = time
    if (was) this.play()
  }

  clear() {
    this.pause()
    this.voices.forEach(v => this.cancel(v))
    this.voices.clear()
    this.offset = 0
  }

  dispose() {
    this.clear()
    void this.audio?.close()
  }
}
