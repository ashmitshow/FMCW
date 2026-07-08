# FMCW Waveform & Range Math

All symbols match [`config/radar_params.py`](../config/radar_params.py).
Numbers below use `fc = 2.44 GHz`, `B = 40 MHz`, `fs = 50 MHz`, `T = 1 ms`.

---

## 1. The transmitted chirp

A linear-FM (sawtooth) chirp, one period, sampled at `fs`:

```
t         = n / fs,                 n = 0 … N-1,   N = fs·T = 50 000
f_inst(t) = α (t − T/2)             α = B/T = 4×10¹⁰ Hz/s   (ramps −B/2 → +B/2)
s(t)      = A · exp( j·π·α·(t − T/2)² )
```

Centering the baseband sweep at 0 makes the RF sweep `fc − B/2 … fc + B/2`
(2.42–2.46 GHz). This is exactly the form used in the existing
`../Rotating_Radar/radar_gui.py` (`exp(jπ(B/τ)(t−τ/2)²)`).

## 2. Beat (de-chirp / stretch processing)

A target at range `R` returns a copy delayed by the round-trip time
`τ_d = 2R/c`. Mixing RX with the conjugate of the reference chirp
(**done in the flowgraph**, `RX·conj(TX_ref)`) yields a **beat tone**:

```
f_beat = α · τ_d = α · 2R/c = 2·B·R / (c·T)
```

Numerically `f_beat / R = 2B/(cT) = 266.7 Hz per metre` (`BEAT_PER_M`). Inverting:

```
R = f_beat · c·T / (2B) = f_beat / 266.7      [metres]
```

## 3. Range resolution

Two beat tones are resolvable when they differ by at least one FFT bin,
`Δf = 1/T`:

```
ΔR = (1/T) · c·T/(2B) = c/(2B) = 3.75 m
```

Note `T` cancels: **resolution depends only on `B`**. A single-sweep FFT of `N =
fs·T = 50 000` samples has bin width `fs/N = 1/T = 1 kHz = 3.75 m`.

## 4. Maximum range

- **Sampling limit:** the beat must stay below Nyquist, `f_beat < fs/2`, giving
  `R < (fs/2)/266.7 ≈ 94 km` — never the binding constraint here.
- **Real limit:** SNR (radar equation) and antenna gain. For a modest OTA setup
  expect tens to a few hundred metres for a strong reflector.
- **Set `R_SEARCH_MAX`** in the config to bound the useful search band and reject
  far-out noise.

## 5. Phase-based fine ranging

The complex beat sample at the peak bin carries a phase dominated by the carrier
term over the round trip:

```
φ ≈ −2π·fc·τ_d = −4π·fc·R/c = −4π·R/λ
```

Differentiating, `dφ/dR = −4π/λ`, so:

```
ΔR = −(λ / 4π) · Δφ          (λ = 12.29 cm)
```

**Key property:** φ wraps every `λ/2 = 6.147 cm`. Therefore phase provides

1. **Fine relative displacement / range change** — sub-mm, by tracking (and
   unwrapping) the peak-bin phase across sweeps. This is the reliable phase
   product (the cm/ns regime the existing `tof_fmcw` measured on a cable).
2. **Sub-bin refinement** — but **not** unambiguous absolute range: one 3.75 m
   coarse bin holds ≈ 61 half-wavelengths, which phase alone cannot count.

So the estimator fuses tiers that each do what they're good at
([`processing/fmcw_estimator.py`](../processing/fmcw_estimator.py)):

| Tier | Method | Product | Ambiguity |
|---|---|---|---|
| 1 | FFT peak bin | coarse `R` | none (quantised 3.75 m) |
| 2 | parabolic (log-mag) sub-bin interp | better absolute `R` | none (SNR-limited) |
| 3 | peak-bin phase, unwrapped over sweeps | fine displacement | every λ/2 = 6.147 cm |

**Displacement formula** (`displacement_from_phase`):
`dR = −(λ/4π)·unwrap(φ − φ₀)`; positive ⇒ target moved *away*. Valid for motion
slower than λ/4 ≈ 3.07 cm per sweep (1 ms), i.e. < ~30 m/s.

## 6. Windowing, leakage, and the reset transient

- Apply a **Hann window** before the FFT to suppress spectral leakage so a strong
  return doesn't bury weaker ones (`fmcw_estimator._WIN`).
- The sawtooth **reset** (chirp jumps −B/2 once per period) injects a brief
  transient at each sweep boundary. Segmenting on `N`-sample boundaries confines
  it to the window edges, where Hann already attenuates it; an optional `guard`
  zeroes a few edge samples for extra cleanliness.

## 7. DC / LO leakage & direct path

- **DC (zero beat)** and **LO self-leakage** pile up at/near range 0. Combined
  with the antenna-to-antenna **direct path**, they dominate the lowest bins.
- Analysis excludes them by starting the search band at `R_SEARCH_MIN` (~2 bins,
  7.5 m), and uses the direct-path peak as the zero-range / phase datum — the
  same `argmax` zero-range lock as `../Rotating_Radar/radar_gui.py`.

## 8. Accuracy limits

- **Coarse/interp range** error scales with `1/(SNR·√N)` for the frequency
  estimate; parabolic interpolation typically reaches a small fraction of a bin.
- **Phase/displacement** error ≈ `λ/(4π) · σ_φ`, with `σ_φ ≈ 1/√(2·SNR_linear)`.
  At 20 dB SNR, `σ_φ ≈ 0.07 rad ⇒ ~0.07 mm` — dominated in practice by AD9361
  TX/RX LO drift, mitigated by referencing φ to the **same-sweep** direct-path
  phase (common-mode cancellation).
