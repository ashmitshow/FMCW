#!/usr/bin/env python3
"""
fmcw_estimator.py  —  Shared coarse + fine range estimator.
===========================================================
Imported by both the offline (`fmcw_range.py`) and live (`fmcw_live.py`) tools
so the two paths always agree.

Input to `estimate_range()` is ONE de-chirped beat sweep (complex, length
N_SWEEP).  The flowgraph already computes  beat = RX * conj(TX_ref), so a target
at range R shows up as a complex tone at

        f_beat = 2 * B * R / (c * T)          (BEAT_PER_M Hz per metre)

Three-tier estimate
-------------------
1. R_coarse  : nearest FFT bin of the beat peak.  Unambiguous, quantised to
               RANGE_RES = 3.75 m.
2. R_interp  : parabolic (log-magnitude) sub-bin peak interpolation.  Still
               unambiguous, accuracy improves with SNR (typically << one bin).
3. phi       : phase of the complex FFT at the peak bin.  d(phi)/dR = -4*pi/lambda,
               so it wraps every lambda/2 = 6.147 cm.  Use it for *relative*
               range / displacement (sub-mm), referenced to a phase datum
               (the direct-path leakage sweep or a static loopback capture).

The honest division of labour: the FFT (tiers 1-2) gives the *absolute* range;
the phase (tier 3) gives *fine relative displacement*.  Phase cannot by itself
resolve the ~60 half-wavelengths inside one coarse bin, so it refines rather
than replaces the FFT range.
"""
import os
import sys
from dataclasses import dataclass

import numpy as np

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO, "config"))
import radar_params as rp  # noqa: E402


@dataclass
class RangeEstimate:
    r_coarse: float      # metres, nearest bin
    r_interp: float      # metres, parabolic sub-bin
    phi: float           # rad, phase at peak bin (for displacement tracking)
    beat_hz: float       # interpolated beat frequency [Hz]
    peak_bin: int        # integer peak bin index (within search band, absolute)
    snr_db: float        # peak / median-noise ratio in the search band [dB]
    spectrum_db: np.ndarray  # full positive-half magnitude spectrum [dB], for plots
    range_axis: np.ndarray   # metres, x-axis matching spectrum_db


# Precompute a Hann window once (N_SWEEP is fixed).
_WIN = np.hanning(rp.N_SWEEP).astype(np.float32)
# Positive-frequency range axis for the full spectrum.
_POS_BINS = np.arange(rp.N_SWEEP // 2)
_RANGE_AXIS = (_POS_BINS * rp.FREQ_RES) / rp.BEAT_PER_M   # metres per bin


def _parabolic(mag_db: np.ndarray, k: int) -> float:
    """Sub-bin offset of a peak at index k via 3-point log-parabola fit."""
    if k <= 0 or k >= len(mag_db) - 1:
        return 0.0
    a, b, c = mag_db[k - 1], mag_db[k], mag_db[k + 1]
    denom = (a - 2.0 * b + c)
    if denom == 0.0:
        return 0.0
    delta = 0.5 * (a - c) / denom
    return float(np.clip(delta, -0.5, 0.5))


def estimate_range(beat_sweep: np.ndarray,
                   r_min: float = rp.R_SEARCH_MIN,
                   r_max: float = rp.R_SEARCH_MAX) -> RangeEstimate:
    """Estimate range from one de-chirped beat sweep (complex, len N_SWEEP)."""
    x = np.asarray(beat_sweep, dtype=np.complex64)
    if x.size < rp.N_SWEEP:
        x = np.concatenate([x, np.zeros(rp.N_SWEEP - x.size, np.complex64)])
    elif x.size > rp.N_SWEEP:
        x = x[:rp.N_SWEEP]

    spec = np.fft.fft(x * _WIN)
    pos = spec[:rp.N_SWEEP // 2]                     # positive beat freqs = positive range
    mag = np.abs(pos)
    mag_db = 20.0 * np.log10(mag / (mag.max() + 1e-12) + 1e-12)

    # Search only the requested range band (exclude leakage-dominated low bins).
    lo = max(1, int(np.ceil(r_min / rp.RANGE_BIN)))
    hi = min(len(pos) - 1, int(np.floor(r_max / rp.RANGE_BIN)))
    if hi <= lo:
        lo, hi = 1, len(pos) - 1

    band = mag[lo:hi + 1]
    k_rel = int(np.argmax(band))
    k = lo + k_rel                                  # absolute peak bin

    # Tier 1: coarse
    r_coarse = k * rp.RANGE_BIN

    # Tier 2: parabolic sub-bin interpolation
    delta = _parabolic(mag_db, k)
    beat_hz = (k + delta) * rp.FREQ_RES
    r_interp = beat_hz / rp.BEAT_PER_M

    # Tier 3: phase at the peak bin (relative displacement)
    phi = float(np.angle(pos[k]))

    # SNR: peak vs. median of the search band
    noise = np.median(band) + 1e-12
    snr_db = float(20.0 * np.log10(mag[k] / noise))

    return RangeEstimate(
        r_coarse=r_coarse, r_interp=r_interp, phi=phi, beat_hz=beat_hz,
        peak_bin=k, snr_db=snr_db, spectrum_db=mag_db, range_axis=_RANGE_AXIS,
    )


def displacement_from_phase(phi_series: np.ndarray) -> np.ndarray:
    """
    Convert a time series of peak-bin phases (one per sweep) into relative
    displacement in metres.  Unwraps to remove lambda/2 jumps, so it is valid
    for continuous motion slower than lambda/4 per sweep.

        dR = -(lambda / (4*pi)) * unwrap(phi - phi[0])

    Sign convention: increasing range -> decreasing phase (phi = -4*pi*R/lambda),
    so a positive returned dR means the target moved AWAY from the radar.
    """
    phi = np.unwrap(np.asarray(phi_series, dtype=np.float64))
    return -(rp.LAMBDA / (4.0 * np.pi)) * (phi - phi[0])


def segment_sweeps(beat_stream: np.ndarray, n_sweeps: int | None = None,
                   guard: int = 0) -> np.ndarray:
    """
    Reshape a continuous beat stream into (n_sweeps, N_SWEEP).  `guard` optionally
    zeroes the first/last few samples of each sweep to suppress the sawtooth-reset
    transient before the FFT window is applied.
    """
    N = rp.N_SWEEP
    total = (len(beat_stream) // N)
    if n_sweeps is not None:
        total = min(total, n_sweeps)
    if total == 0:
        raise ValueError(f"stream too short: need >= {N} samples, got {len(beat_stream)}")
    block = np.asarray(beat_stream[:total * N], dtype=np.complex64).reshape(total, N)
    if guard > 0:
        block = block.copy()
        block[:, :guard] = 0
        block[:, -guard:] = 0
    return block
