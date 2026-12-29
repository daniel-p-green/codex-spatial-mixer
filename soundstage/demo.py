"""A rain-soaked platform, built from noise, impacts and mechanical resonances."""

import numpy as np
from scipy import signal


_RATE = 48000
_N = 16 * _RATE
_TAU = 2 * np.pi


def _time(seconds):
    return np.arange(round(seconds * _RATE)) / _RATE


def _band(x, low, high):
    sos = signal.butter(2, (low, high), btype="bandpass", fs=_RATE, output="sos")
    return signal.sosfilt(sos, x)


def _noise(rng, low, high, count=_N):
    x = _band(rng.standard_normal(count), low, high)
    return x / np.sqrt(np.mean(x * x))


def _put(dst, at, sound):
    start = round(at * _RATE)
    window = dst[start:start + len(sound)]
    window += sound[:len(window)]


def _curve(t, *points):
    return np.interp(t, *np.array(points).T)


def _hall(rng, src, wet):
    # Steel canopy, glass wall and platform edge, then a diffuse, darker decay.
    t = _time(1.35)
    ir = rng.standard_normal(len(t)) * np.exp(-5.6*t) * (t > .043)
    ir /= np.linalg.norm(ir)
    for ms, gain in ((12, .68), (23, -.42), (41, .49), (73, -.29), (114, .18)):
        ir[ms*48] += gain
    tail = signal.oaconvolve(_band(src, 90, 4300), ir)[:_N]
    return src + wet * tail


def _platform(rng, t):
    bed = np.zeros((_N, 10), np.float32)
    wind = _curve(t, (0, .45), (3, .72), (6, .41), (8.6, 1), (11, .70), (16, .39))
    # Distant street rumble, canopy wash and a transformer on the opposite wall.
    for ch in (0, 1, 2, 4, 5, 6, 7, 8, 9):
        bed[:, ch] = (.35 if ch >= 8 else 1) * wind * _noise(rng, 52, 335)
        bed[:, ch] += (.31 if ch >= 8 else .13) * _noise(rng, 930, 6800)
    bed[:, 2] += .41*np.sin(_TAU*99.94*t) + .11*np.sin(_TAU*199.88*t)
    vibration = _curve(t, (0, .25), (3.4, .40), (6, 1.2), (7.9, 3.7),
                       (9.6, 2.7), (11.1, 1.6), (13.4, .38), (16, .21))
    bed[:, 3] = vibration * _noise(rng, 24, 61)
    return bed


def _rain(rng, t):
    # Airborne mist and scattered drops hitting a corrugated roof. Rare large
    # drops trigger a short upward chirp from an air bubble in a puddle.
    hiss = .32*_noise(rng, 410, 1900) + .16*_noise(rng, 2900, 8900)
    rain = hiss * _curve(t, (0, .52), (2, .93), (6, .6), (9, .81), (13, 1), (16, .66))
    u = _time(.036)
    for at in rng.uniform(0, 16, 1900):
        f = rng.uniform(930, 5800)
        impact = rng.standard_normal(len(u)) + .65*np.sin(_TAU*f*u)
        if rng.random() < .025:
            f = rng.uniform(680, 1750)
            impact += 3.1*np.sin(_TAU*f*u*(1 + 19*u))
        _put(rain, at, impact * rng.uniform(.12, 1.7) * np.exp(-u*rng.uniform(140, 650)))
    return _band(rain, 300, 10300)


def _steps(rng):
    steps = np.zeros(_N)
    u = _time(.27)
    # Heel and sole are separate contacts. The walker waits for the train.
    for i, (at, level) in enumerate((
        (.42, .41), (.94, .56), (1.45, .73), (1.99, .85), (2.46, 1),
        (2.99, .91), (3.54, .75), (4.14, .65), (4.82, .55),
        (12.74, .62), (13.35, .69), (13.89, .77), (14.43, .58), (15.01, .43),
    )):
        f = (118 if i % 2 else 102) * rng.uniform(.92, 1.08)
        heel = np.sin(_TAU*(f*u + .73*(1-np.exp(-u*105)))) * np.exp(-35*u)
        heel += .85*_noise(rng, 76, 390, len(u)) * np.exp(-41*u)
        heel += .63*_noise(rng, 760, 3250, len(u)) * np.exp(-106*u)
        _put(steps, at, level*heel)
        press = _noise(rng, 97, 460, len(u)) * np.exp(-u*38)
        spray = _noise(rng, 870, 6910, len(u)) * (1-np.exp(-90*u))*np.exp(-17*u)
        spray *= rng.uniform(.4, .92) * (1+.37*np.sin(_TAU*u*rng.uniform(26, 50)))
        _put(steps, at + rng.uniform(.053, .096), level*(.45*press + .55*spray))
    return _hall(rng, steps, .31)


def _signal(rng):
    bell = np.zeros(_N)
    t = _time(1.65)
    # A solenoid retracts before the hammer strikes a single split metal gong.
    ring = np.zeros_like(t)
    for hz, amp, decay in ((528, .66, .24), (532, .42, .22), (854, 1, .31),
                           (1445, .47, .12), (2270, .37, .09), (3462, .19, .043)):
        ring += amp * np.sin(_TAU*hz*t) * np.exp(-t/decay)
    for at in (1.61, 2.29, 2.96, 3.65, 4.31, 4.99, 5.67, 6.34):
        hit = _noise(rng, 320, 3900, len(t)) * np.exp(-t*156)
        _put(bell, at-.049, .47*hit)
        _put(bell, at, (ring + 1.2*hit)*rng.uniform(.79, 1.1))
    return _hall(rng, bell, .49)


def _express(rng, t):
    # Vary propagation delay with the cab's distance to get the Doppler shift.
    # The train travels at 31 m/s on a track 7 m from the listener.
    distance = np.hypot((t - 7.90)*31, 7)
    emitted = t - distance/343
    close = (7/distance)**.67
    rumble = _noise(rng, 39, 149) + .53*_noise(rng, 154, 437)
    shell = .47*_noise(rng, 481, 1230) + .22*_noise(rng, 1700, 5210)
    air = .73*_noise(rng, 80, 670) + .16*_noise(rng, 1120, 4500)
    # Pressure in a cluster of air horns drops as each blast tails off.
    valve = _curve(emitted, (0, 0), (3.81, 0), (3.88, .79), (4.02, 1),
                   (4.62, .92), (4.72, .43), (4.91, 0), (5.97, 0),
                   (6.02, 1.14), (6.33, 1.06), (6.48, .15), (6.56, 0))
    breath = _noise(rng, 4, 32)
    horn = np.zeros(_N)
    air_time = np.cumsum(np.gradient(emitted) * (1 - .035*(1-valve)**3 + .0016*breath))
    for pitch, depth in ((259, 1), (326, .88), (351, .42), (401, .59)):
        phase = _TAU*pitch*air_time + .076*breath
        horn += depth*np.tanh(2.6*np.sin(phase) + .78*np.sin(2*phase+.28))
    power = _curve(t, (0, .005), (3.1, .045), (5.1, .14), (6.8, .33),
                   (7.72, .74), (8.12, 1), (10.35, .82), (10.81, .58),
                   (11.44, .27), (13.42, .095), (16, .025))
    motor = np.sin(_TAU*181*emitted) + .38*np.sin(_TAU*723*emitted + .39*breath)
    car = .86 + .14*np.cos(_TAU*(t-7.9)/.672) + .042*breath
    train = power*car*(rumble + shell*power + .23*motor)
    train += 1.39*air*close**2 + .93*valve*(horn + .23*shell)
    # Each carriage has two bogies. Each bogie has two wheelsets. Staggering
    # the rail joints and varying the rebounds keeps the contacts distinct.
    u = _time(.23)
    for i in range(7):
        at = 6.64 + .678*i
        for axle in (0, .083, .498, .581):
            hit = at + axle + rng.uniform(-.004, .004)
            bell = np.sin(_TAU*u*rng.uniform(380, 418)) + .62*np.sin(_TAU*u*1370)
            knock = 1.19*_noise(rng, 95, 585, len(u))*np.exp(-u*49)
            knock += .84*_noise(rng, 1800, 7300, len(u))*np.exp(-u*135)
            knock += .8*bell*np.exp(-u*29) + 1.46*np.sin(_TAU*87*u)*np.exp(-u*27)
            level = rng.uniform(.94, 1.42)*np.exp(-.17*(hit-8.77)**2)
            _put(train, hit, level*knock)
            _put(train, hit+.027, -.31*level*knock)
        rush = _noise(rng, 250, 1840, len(u)) * np.exp(-260*(u-.077)**2)
        _put(train, at+.41, .68*rush*np.exp(-.19*(at-8.61)**2))
    return _hall(rng, train, .24)


def _brakes(rng, t):
    # Short flange squeal on the curve and two pneumatic relief valves.
    pressure = _curve(t, (0, 0), (8.7, 0), (9.72, .57), (10.23, .16),
                      (10.87, .93), (11.27, .66), (11.74, 0))
    pitch = 1655 - 335*pressure + 35*_noise(rng, 3, 14)
    phase = _TAU*np.cumsum(pitch)/_RATE
    squeal = .41*np.sin(phase) + .18*np.sin(phase*2.073)
    brakes = pressure*(squeal+.52*_noise(rng, 1320, 2060)+.61*_noise(rng, 560, 4100))
    u = _time(2.24)
    for at, level in ((11.22, 1), (12.06, .48)):
        jet = _noise(rng, 215, 1240, len(u)) + .62*_noise(rng, 1900, 8600, len(u))
        hiss = (1-np.exp(-u*89))*np.exp(-u*2.55)
        release = _noise(rng, 210, 2600, len(u))*np.exp(-u*61)
        _put(brakes, at, level*(jet*hiss + 1.3*release))
    return _hall(rng, brakes, .30)


def stems():
    """Return a fresh, repeatable 16-second session at 48 kHz."""
    rng = np.random.default_rng(5091)
    t = _time(16)
    fade = _curve(t, (0, 0), (.16, 1), (15.26, 1), (15.999, 0))

    def stem(name, pcm, gain, keys, size, mode):
        pcm *= fade[:, None] if pcm.ndim == 2 else fade
        pcm *= .86 / np.max(np.abs(pcm))
        return name, pcm.astype(np.float32, copy=False), gain, keys, size, mode

    return [
        stem("Station", _platform(rng, t), -8, [], 0, "mid"),
        stem("Express", _express(rng, t), -.5, [
            [0, -.99, .91, .16], [4.32, -.93, .73, .28], [6.5, -.80, .6, .4],
            [7.61, -.58, .49, .26], [8.23, -.16, .54, .12], [8.67, .47, .46, .16],
            [9.46, .86, .11, .22], [10.61, .88, -.33, .24],
            [11.83, .78, -.72, .19], [16, .89, -.97, .09],
        ], .18, "mid"),
        stem("Air brakes", _brakes(rng, t), -7.5, [
            [0, -.83, .77, .13], [8.73, -.49, .66, .08], [10.32, .57, .64, .11],
            [11.45, .93, .06, .06], [13.2, .69, -.81, .09], [16, .53, -.92, .06],
        ], .23, "far"),
        stem("Footsteps", _steps(rng), -5, [
            [0, .62, -.94, .01], [2.39, -.28, -.38, .02], [4.78, -.66, .13, .01],
            [12.72, -.63, .16, .02], [15.55, -.31, .95, .01],
        ], .06, "near"),
        stem("Signal", _signal(rng), -12, [[0, .67, .86, .56]], .10, "far"),
        stem("Rain", _rain(rng, t), -10, [
            [0, -.61, -.34, .86], [4, -.32, .23, .99], [8, .31, -.32, .88],
            [11.3, .56, -.58, .79], [16, .11, -.21, .97],
        ], .61, "near"),
    ]
