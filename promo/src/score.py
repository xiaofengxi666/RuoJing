from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.signal import butter, fftconvolve, sosfilt
from scipy.ndimage import maximum_filter1d

cache = Path(__file__).resolve().parents[2] / '.validation' / 'ruojing-film'
cache.mkdir(parents=True, exist_ok=True)
rate = 48000
beat = 60 / 128
length = 90 * rate
tau = 2 * np.pi
rng = np.random.default_rng(426813)
music, drums, effects, space = [np.zeros((length, 2), np.float32) for track in range(4)]


def timeline(duration):
    return np.arange(round(rate * duration)) / rate


def pitch(note):
    return 440 * 2 ** ((note - 69) / 12)


def filtered(wave, cutoff, style='lowpass', order=2):
    return sosfilt(butter(order, cutoff, btype=style, output='sos', fs=rate), wave)


def noise(time, low=80, high=17000):
    return filtered(rng.normal(size=len(time)), [low, high], 'bandpass')


def env(time, attack, decay, release=.016):
    return np.minimum(1, time / attack) * np.exp(-time / decay) * np.clip((time[-1] - time) / release, 0, 1)


def put(bus, start, wave, level=1, pan=0, send=0):
    offset = int(round(start * beat * rate))
    start_index = max(0, -offset)
    stop = min(len(wave), length - offset)
    if stop <= start_index:
        return
    samples = wave[start_index:stop] * level
    segment = slice(offset + start_index, offset + stop)
    for channel, balance in enumerate((1 - pan, 1 + pan)):
        scaled = samples * np.sqrt(balance)
        bus[segment, channel] += scaled
        if send:
            space[segment, channel] += scaled * send


def kick(start, power=1):
    time = timeline(.48)
    phase = tau * (47 * time + 124 * .047 * (1 - np.exp(-time / .047)) + .72 * (1 - np.exp(-time / .0022)))
    wave = np.tanh(1.78 * np.sin(phase) * env(time, .0007, .133, .12))
    wave += .23 * noise(time, 1200, 10000) * env(time, .0004, .007)
    put(drums, start, wave, .78 * power)


def clap(start, power=1):
    time = timeline(.33)
    body = np.sin(tau * (187 * time - .18 * np.exp(-time * 180))) * env(time, .0006, .047)
    put(drums, start, body, .3 * power)
    for side in [-.57, .57]:
        hiss = noise(time, 900, 11600) + .85 * noise(time, 1450, 3500)
        shape = sum(np.where(time >= hit, np.exp((hit - time) * 315), 0) for hit in [.001, .010, .018])
        shape += np.where(time >= .027, .84 * np.exp((.027 - time) * 18), 0)
        put(drums, start - .045 + side * .004, np.tanh(hiss * shape * 1.8), .245 * power, side, .16)


def hat(start, power=1, loose=False, pan=.2):
    time = timeline(.26 if loose else .085)
    fizz = sum(np.sign(np.sin(tau * time * freq)) for freq in [3271, 4560, 5421, 7103, 9151]) * .11
    wave = filtered(fizz + .52 * noise(time), 7750, 'highpass')
    put(drums, start, wave * env(time, .0015, .069 if loose else .018), power * .23, pan, .08)


def click(start, level=1, pan=0, key=False):
    time = timeline(.089)
    freq = rng.uniform(520, 990) if key else 1420
    wood = np.sin(tau * time * freq) * .46 + np.sin(tau * time * freq * 2.16) * .2
    wave = (noise(time, 390, 7700) + wood) * env(time, .0004, .008)
    put(effects, start, wave, .42 * level, pan, .15)
    put(effects, start + .068, wave[::2], .19 * level, pan)


def glide(start, low, high, seconds, level, pan=0, tail=.32):
    time = timeline(seconds)
    phase = tau * np.cumsum(np.geomspace(low, high, len(time))) / rate
    wave = (np.sin(phase) + .18 * np.sin(phase * 2)) * env(time, .005, seconds * .65, seconds * .37)
    put(effects, start, wave, level, pan, tail)


def swipe(land, duration=.55, level=.24, direction=1, bright=1):
    time = timeline(duration)
    pos = time / duration
    shape = np.sin(np.pi * pos) ** 2.5
    texture = noise(time, 180, 1480) + .26 * noise(time, 1950, 10800) * bright
    tone = np.sin(tau * (91 * time + 48 * time * pos ** 2)) * .15
    wave = (texture + tone) * shape
    for side in [-1, 1]:
        put(effects, land - duration * .71 / beat, wave * (1 + side * (pos * 2 - 1)), level, side * direction, .18)


def crystal(start, note, level=.16, pan=0, sustain=.37, bus=effects):
    time = timeline(sustain * 4.6)
    phase = tau * pitch(note) * time
    wave = np.sin(phase + .83 * np.exp(-18 * time) * np.sin(phase * 2))
    wave += np.exp(-6 * time) * (.34 * np.sin(phase * 3.013) + .13 * np.sin(phase * 5.06))
    put(bus, start, wave * env(time, .0035, sustain, .07), level, pan, .36)


def bass(start, note, duration, power=1, bite=1):
    time = timeline(beat * duration)
    phase = tau * pitch(note) * (time + .0008 * (1 - np.exp(-time * 77)))
    movement = 1.23 * np.exp(-time * 14) + .23
    core = np.sin(phase) + .41 * np.sin(phase * 2 + .2) + .21 * np.sin(phase * 3)
    growl = np.sin(phase * 2 + movement * np.sin(phase * 3))
    wave = np.tanh(1.52 * core + bite * (.19 + .35 * np.exp(-time * 24)) * growl)
    put(music, start, filtered(wave, 1170) * env(time, .006, .71, .042), .515 * power)


def keychord(start, notes, duration, level, wide=False):
    time = timeline(beat * duration)
    for index, note in enumerate(notes):
        phase = tau * time * pitch(note)
        if wide:
            wave = sum(np.sin(phase * (1 + shift) * harmonic) / harmonic for shift in [-.0045, .0035] for harmonic in range(1, 9)) / 2
            shape = env(time, .09, 2.3, .25)
        else:
            shift = .62 * np.exp(-time * 16) * np.sin(phase * 2.004)
            wave = np.sin(phase + shift) + .32 * np.sin(2.005 * phase) + .115 * np.sin(3.003 * phase)
            shape = env(time, .0045, .227, min(.075, duration * beat / 3))
        put(music, start + index * .003, wave * shape, level, [-.46,.4,-.2,.57,0][index], .24)


def lead(start, note, duration, level=.14, soft=False):
    time = timeline(beat * duration)
    phase = tau * pitch(note) * (time - .00064 * (1 - np.exp(-time * 83))) + .23 * np.sin(tau * 5.61 * time) * np.minimum(time * 5, 1)
    wave = np.tanh(1.47 * np.sin(phase) + .36 * np.sin(phase * 2.008) + .24 * np.sin(phase * 3.003))
    wave += .27 * np.sin(.5 * phase) + (.21 if not soft else .03) * np.sin(phase * 4) * np.exp(-time * 21)
    wave *= env(time, .011, .32 if soft else .61, min(.059, duration * beat / 2))
    put(music, start, wave, level, -.09, .26)
    put(music, start + .75, wave, level * .19, .64)
    put(music, start + 1.5, wave, level * .1, -.74)


chords = [
    (30, [54, 57, 61, 64, 68]), (38, [54, 57, 61, 64, 69]),
    (33, [52, 57, 59, 61, 68]), (40, [52, 56, 59, 62, 66]),
]
phrases = [
    [(0,73,.65),(.77,76,.42),(1.5,78,.7),(2.5,81,.36),(2.97,80,.22),(3.5,76,.44)],
    [(.25,73,.52),(1,69,.4),(1.5,71,.4),(2,76,.78),(3.26,73,.37)],
    [(0,73,.8),(1,76,.37),(1.51,81,.85),(2.74,80,.36),(3.25,76,.45)],
    [(0,71,.4),(.51,73,.47),(1.26,76,.35),(1.75,71,.75),(3,68,.44),(3.5,69,.37)],
]
drops = {4, 5, 6, 7, 8, 9, 10, 14, 15, 17, 18, 19, 20, 21, 26, 27, 28, 29, 30, 31, 32, 34, 35, 36, 37, 38, 39, 40, 41}
fills = {6, 10, 13, 15, 19, 21, 25, 28, 32, 33, 37, 41, 43}
for bar in range(44):
    start = bar * 4
    section = (bar - (14 if 14 <= bar < 22 else 26 if 26 <= bar < 34 else 34 if bar >= 34 else 0)) % 4
    root, harmony = chords[section]
    full = bar in drops
    if bar in (0, 1):
        keychord(start, harmony, 4.3, .052, True)
        continue
    if bar in (2, 3, 11, 12, 13, 16, 22, 23, 24, 25, 33, 42, 43):
        keychord(start, harmony, 4.14, .055, True)
        for offset in (0, 1.5, 2.75):
            keychord(start + offset, harmony[1:], .78, .071)
        bass(start, root, 1.33, .68, .35)
        if bar not in (2, 22, 33, 42, 43):
            bass(start + 1.75, root, .59, .66)
            bass(start + 2.5, root + 7, .7, .62)
            kick(start, .75)
            kick(start + 2.5, .53)
            clap(start + 2, .67)
            for tick in range(4):
                hat(start + tick + .5, .47, tick == 3)
    if full:
        intense = 26 <= bar <= 32 or 34 <= bar <= 41
        groove = [0, 1, 2, 3] if intense or bar in (14, 15, 20, 21) else [0, 1.51, 2, 2.76]
        for offset in groove:
            if offset >= 2.5 and bar in (6, 10, 21, 32, 41):
                continue
            kick(start + offset, 1 if offset in [0, 2] else .89)
        for offset in [1, 3]:
            clap(start + offset, .96 if intense else .88)
        for tick in range(8):
            hat(start + tick * .5, (.8 if tick % 2 else .35) * rng.uniform(.87,1.09), tick in (3, 7) or (intense and tick % 2), (-1)**tick * .22)
            if (intense or tick % 4 == 1) and tick not in (2, 5):
                hat(start + tick * .5 + .28, rng.uniform(.17, .36), False, .56)
        for offset, trans, duration in [(0,0,.69),(.765,12,.2),(1.26,0,.64),(2,0,.42),(2.51,7,.33),(3.26,0,.48),(3.76,12,.22)]:
            if bar in fills and offset > 3 or bar in (10,21,32,41) and offset > 2.5:
                continue
            bass(start + offset, root + trans, duration, 1 if trans == 0 else .68)
        for offset in ([.48,1.5,2.5,3.5] if intense else [.25,1.51,2.26,3.5]):
            keychord(start + offset, harmony, .4 if intense else .59, .081)
        if bar in (14, 15, 20, 21, 26, 27, 30, 31, 34, 35, 38, 39, 40, 41):
            keychord(start, harmony, 3.96, .044, True)
        if bar in (4,5,7,8,9,14,15,20,21,26,27,28,29,30,31,34,35,36,37,38,39,40,41):
            for offset, note, duration in phrases[section]:
                if bar in (21,41) and offset > 2:
                    continue
                lead(start + offset, note - (12 if bar in (7,8,9,28,29) else 0), duration, .146 if intense else .123, not intense)
    if bar in fills:
        for index in range(4 if full else 8):
            offset = 4 - (4 if full else 8) * .25 + index * .25
            if index % 2 == 0:
                clap(start + offset, .26 + index * .05)
            hat(start + offset + .125, .4 + index * .066, False, -.65 + index * .16)
    if bar in (3, 10, 12, 13, 16, 17, 18, 19, 24, 25, 32, 33, 36, 37, 42):
        for step, degree in enumerate([0,1,2,4,3,1,2,3]):
            crystal(start + step / 2, harmony[degree] + 12, .061, (-1)**step*.48, .123, music)

for start, note, level in [(0,78,.17),(.48,85,.162),(1,88,.156),(2,90,.126),(4,81,.14),(4.5,85,.118),(5.75,88,.12),(7,90,.1),
                            (176,66,.18),(177,73,.16),(178,76,.17),(179,78,.15),(180,81,.18),(181,85,.12),
                            (182,78,.21),(182.5,85,.142),(183,88,.159),(184,90,.139),(186,85,.09),(186.5,88,.088),(187,90,.082)]:
    crystal(start,note,level, rng.uniform(-.3,.3), .64)
for start in [2, 4, 8, 12, 28, 44, 56, 64, 68, 80, 88, 92, 104, 114, 118, 126, 132, 136, 144, 152, 160, 168, 176, 178, 182]:
    swipe(start, .42 if start % 8 else .72, .23 if start % 8 else .32, (-1)**(start//4))
    if start not in [56,80,104,136,144,152,160]:
        kick(start,.77)
    glide(start, 182, 37, .39, .19)
for start in [16, 28, 44, 56, 80, 104, 118, 136, 160, 182]:
    time = timeline(1.57)
    put(effects, start, noise(time, 5300, 14500) * env(time,.005,.364,.15), .117, .29, .18)
    put(effects, start-3, noise(time[:67500], 720, 8700)*np.linspace(0,1,67500)**3, .076,-.27,.19)
for start in [13.8, 15.8, 17.8, 27, 33.4, 36.4, 39.4, 42.4, 49, 50, 51, 54.5, 70, 74, 78.5, 97.8, 103.5, 115, 116, 117, 134.5, 171.5]:
    click(start, .94)
    glide(start+.035, 610, 915, .077, .093)
for start, count, span in [(18.3,25,6.24),(98.8,10,3.1)]:
    for index in range(count):
        click(start + span * index / count + rng.uniform(-.032,.032), rng.uniform(.5,.92), index/count*.53-.265,True)
for start in [32,34,36,38,48,49,50,51,52,53,54,132,133,134,135,172,173,174]:
    glide(start,220,535,.126,.125,(-1)**int(start)*.38)
for start in [30, 46, 66, 89.5, 96.7, 107, 120.7, 128, 138.4, 147, 155.5, 165, 174, 185]:
    swipe(start,.42,.21,-1)
for start in [89.3,95.45]:
    time = timeline(.78 if start == 89.3 else 1.13)
    grain = noise(time, 530, 5100) * (.36 + .24*np.sin(39*time) + .21*np.cos(51*time))
    put(effects, start, grain * np.sin(np.linspace(0,np.pi,len(time)))**.35, .21, -.23)
for start in [80, 83.95, 86.6, 104, 120.52, 162.3, 165.9]:
    time = timeline(1.18)
    put(effects, start, np.tanh(noise(time, 35, 235)*6)*env(time,.004,.244,.12), .31)
    put(effects, start, noise(time,220,7600)*env(time,.002,.12),.29,.08,.38)
    for index,lit in enumerate([81,85,88,90]):
        crystal(start + index * .12, lit, .089, -.43 + index*.24, .38)
for start in [144.6,145.8,147,148.1,149.6,150.7,151.3,154.1,156.4,158.7,172.2,172.5,172.8]:
    glide(start, 310, 850 if start < 152 else 1230, .125, .19, rng.uniform(-.37,.37))
for start in (176, 178, 180, 182):
    keychord(start, chords[{176:1,178:3,180:2,182:0}[start]][1], 2.2 if start != 182 else 7, .119, True)
    bass(start, 30 if start == 182 else 33, 1.42 if start != 182 else 4.3, .72)

clock = np.arange(length)/rate
phase = np.mod(clock / beat, 1)
duck = .39+.61*(1-np.exp(-phase*7))
duck = np.where((clock < 8*beat) | (clock > 182*beat), 1, duck)
mix = music * duck[:,None] + drums + effects
tail = timeline(1.48)
for side in range(2):
    impulse = noise(tail, 260, 7950)*env(tail,.029,.244,.14)
    impulse /= np.linalg.norm(impulse)
    mixed = fftconvolve(space[:,side],impulse,mode='full')[:length]
    mix[:,side] = filtered(mix[:,side] + mixed*.77, 29, 'highpass')
peaks = maximum_filter1d(np.abs(mix).max(axis=1), 1441)
gain = np.minimum(1,1.04/np.maximum(peaks,1e-4))
gain = sosfilt(butter(1,66,fs=rate,output='sos'), gain)
mix = np.tanh(mix * gain[:,None] * 1.25) * .94
mix *= np.minimum(1,np.maximum(0,(90-clock)/1.2))[:,None]
print('stereo RMS dBFS',20*np.log10(np.std(mix)), 'peak',np.max(np.abs(mix)))
wavfile.write(cache / 'score.wav', rate, np.float32(mix))
