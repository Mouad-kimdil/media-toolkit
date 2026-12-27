"""Fits subtitles that were made for another release of a film to the video you have."""

import subprocess
from dataclasses import dataclass

import numpy as np

from translate import Cue

RATE = 10  # measurements per second
FARTHEST = 180  # seconds
LONGEST_STEP = 10  # seconds between one part of a video and the next
SPEEDS = (1.0, 25 / 23.976, 23.976 / 25, 25 / 24, 24 / 25)  # films are often sped up for TV


def cue_signal(cues: list[Cue], length: int, speed: float = 1.0) -> np.ndarray:
    """1 while something is said, 0 otherwise."""
    signal = np.zeros(length)
    for start, end, _ in cues:
        signal[int(start * speed * RATE):int(min(end, start + 8) * speed * RATE)] = 1
    return signal


def speech_signal(video: str) -> np.ndarray | None:
    """How much the sound is like speech, over the whole video."""
    command = ["ffmpeg", "-v", "error", "-nostdin", "-i", video, "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "8000",
               "-af", "highpass=f=250,lowpass=f=3000", "-f", "s16le", "-"]
    levels, block = [], 8000 // RATE
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        while data := process.stdout.read(block * 2 * 600):
            samples = np.frombuffer(data[:len(data) // (block * 2) * block * 2], dtype=np.int16).astype(np.float32)
            levels.append(np.log1p(np.sqrt((samples.reshape(-1, block) ** 2).mean(axis=1))))
    if not levels or sum(map(len, levels)) < 60 * RATE:
        return None
    level = np.concatenate(levels)
    # Compared with the sound around it, so that loud scenes and music count less.
    window = 30 * RATE
    padded = np.pad(level, (window, window), mode="edge")
    total = np.cumsum(np.insert(padded, 0, 0.0))
    around = (total[2 * window:] - total[:-2 * window])[:len(level)] / (2 * window)
    return np.clip(level - around, -1.5, 1.5)


def _standard(signal: np.ndarray) -> np.ndarray:
    signal = signal - signal.mean()
    return signal / (np.linalg.norm(signal) or 1)


@dataclass
class Fit:
    """How cues have to be moved to be over a reference signal."""
    score: float    # 1 = perfect
    clarity: float  # how much this position stands out from all the others
    shift: float    # seconds
    speed: float

    @property
    def same_film(self) -> bool:
        """For another subtitle as the reference: the right film reaches 0.5 or more, others less than 0.2."""
        return self.score >= 0.3

    @property
    def heard(self) -> bool:
        """For the sound as the reference: subtitles of other films stay below 4.5."""
        return self.clarity >= 6

    @property
    def is_exact(self) -> bool:
        return self.speed == 1 and abs(self.shift) < 0.3

    def move(self, cues: list[Cue]) -> list[Cue]:
        moved = [(start * self.speed + self.shift, end * self.speed + self.shift, text) for start, end, text in cues]
        return [(max(0.0, start), end, text) for start, end, text in moved if end > 0]


def best_fit(cues: list[Cue], reference: np.ndarray) -> Fit:
    size = 2 ** int(np.ceil(np.log2(2 * max(len(reference), FARTHEST * RATE))))
    spectrum = np.conj(np.fft.rfft(_standard(reference), size))
    best = Fit(-1, 0, 0, 1)
    for speed in SPEEDS:
        match = np.fft.irfft(np.fft.rfft(_standard(cue_signal(cues, len(reference), speed)), size) * spectrum, size)
        near = np.concatenate([match[-FARTHEST * RATE:], match[:FARTHEST * RATE]])
        at = int(near.argmax())
        if near[at] > best.score + (0.02 if speed != 1 else 0):
            others = np.concatenate([near[:max(0, at - 5 * RATE)], near[at + 5 * RATE:]])
            clarity = (near[at] - others.mean()) / (others.std() or 1)
            best = Fit(float(near[at]), float(clarity), (FARTHEST * RATE - at) / RATE, speed)
    return best


@dataclass
class PartsFit:
    """For a video in several parts, where every part begins a little earlier or later than the subtitles expect."""
    starts: list[float]
    lengths: list[float]
    fits: list[Fit]
    is_exact = False

    @property
    def clarity(self) -> float:
        return sum(fit.clarity for fit in self.fits) / len(self.fits)

    @property
    def heard(self) -> bool:
        """At least half of the parts are clear, and no part is far away from its neighbours."""
        steps = [abs(one.shift - other.shift) for one, other in zip(self.fits, self.fits[1:])]
        return (sum(fit.heard for fit in self.fits) * 2 >= len(self.fits) and all(fit.speed == 1 for fit in self.fits)
                and max(steps, default=0) <= LONGEST_STEP)

    def move(self, cues: list[Cue]) -> list[Cue]:
        moved = []
        for start, length, fit in zip(self.starts, self.lengths, self.fits):
            moved += [(max(start, a + fit.shift), min(start + length, b + fit.shift), text) for a, b, text in cues
                      if b + fit.shift > start and a + fit.shift < start + length]
        return moved


def best_fit_of_parts(cues: list[Cue], parts: list[np.ndarray]) -> Fit | PartsFit:
    """The best position over parts that are played one after the other: one for all of them, or one for each."""
    whole = best_fit(cues, np.concatenate(parts))
    lengths = [len(part) / RATE for part in parts]
    starts = [sum(lengths[:i]) for i in range(len(parts))]
    each = PartsFit(starts, lengths, [
        best_fit([(a - start, b - start, text) for a, b, text in cues if a >= start], part) for start, part in zip(starts, parts)])
    shifts = [fit.shift for fit in each.fits]
    return each if each.heard and (not whole.heard or max(shifts) - min(shifts) > 0.5) else whole
