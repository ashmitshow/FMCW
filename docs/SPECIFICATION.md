# FMCW Radar — System Specification

**Platform:** USRP B210 (single unit) · GNU Radio 3.10.9.2 · Ubuntu 24.04
**Mode:** FMCW, over-the-air, range-only (coarse FFT + phase-based fine ranging)
**Architecture:** Hybrid — GNU Radio flowgraph transmits the chirp and captures the
de-chirped beat stream; Python does the FFT, range extraction, and visualization.

---

## 1. Requirements

| # | Requirement |
|---|---|
| R1 | Transmit a repeating linear-FM (sawtooth) chirp in the 2.4 GHz ISM band from the B210 TX/RX antenna. |
| R2 | Receive echoes on the B210 RX2 antenna and de-chirp them (`RX × conj(TX_ref)`) into a beat stream. |
| R3 | Estimate target range from the beat frequency (coarse, unambiguous). |
| R4 | Refine range / measure displacement from the beat phase (fine, sub-cm relative). |
| R5 | Provide offline (batch) analysis with saved plots and a near-real-time live display. |
| R6 | Keep all waveform/RF numbers in one config file shared by TX and analysis. |
| R7 | Operate safely: never exceed −15 dBm into any B210 RF input; keep emissions within ISM limits. |

## 2. RF & waveform parameters

See [`config/radar_params.py`](../config/radar_params.py) — the single source of truth.

| Symbol | Meaning | Value |
|---|---|---|
| `fc` | center frequency | 2.44 GHz (sweep 2.42–2.46 GHz, inside 2.4–2.4835 GHz ISM) |
| `B` | sweep bandwidth | 40 MHz |
| `fs` | sample rate | 50 MHz (> B, < B210's 56 MHz USB3 limit) |
| `T` | sweep period | 1 ms (PRF = 1 kHz) |
| `N` | samples/sweep | 50 000 (= FFT length) |
| `α` | chirp rate B/T | 4 × 10¹⁰ Hz/s |
| `λ` | wavelength | 12.29 cm (λ/2 = 6.147 cm) |
| **ΔR** | **range resolution c/2B** | **3.75 m** |
| — | beat↔range | 266.7 Hz per metre |
| — | FFT bin | 3.75 m (1 kHz) |

**Range resolution** is set only by bandwidth `B`. Increasing `T`/`fs` lengthens the FFT
(more integration, better SNR and finer *frequency* estimation) but does **not** improve
the 3.75 m two-target separation limit.

## 3. Block diagram

```
                         chirp.bin (repeating LFM)
                                  │
              ┌───────────────────┴───────────────────┐
              ▼ (TX waveform)                          ▼ (de-chirp reference)
        [UHD Sink TX/RX] ──~air~──► target ──~air~──► [UHD Source RX2] ──► in0
                                                                           │
                                          reference ──────────────────► in1 (conj)
                                                                           ▼
                                                        [Multiply-Conjugate]  RX·conj(ref)
                                                                           │
                                            ┌──────────────────────────────┼───────────────┐
                                            ▼                              ▼               ▼
                                     [File Sink beat.cfile]        [ZMQ PUB]         (analysis)
                                            │                              │
                                  fmcw_range.py (batch)          fmcw_live.py (live)
```

## 4. Antenna & front-end

- **TX/RX port** → transmit antenna; **RX2 port** → receive antenna. Two physically
  separated (ideally cross-polarized) 2.4 GHz antennas to limit direct coupling.
- Direct-path leakage between the antennas defines **zero range** and is the phase
  reference; targets within ~one range bin (3.75 m) of the antennas are masked by it.
- TX gain ~50 dB, RX gain ~40 dB — **tune on the bench**; reduce RX gain if the direct
  coupling saturates the receiver (watch for `O` overflow flags).

## 5. Safety & regulatory

- **Never** apply more than **−15 dBm** to any B210 RF input. For any cable-loopback
  bring-up, insert **≥ 30 dB** attenuation between TX/RX and RX2.
- 2.4 GHz ISM transmission is the operator's responsibility: keep power low and within
  the 2.400–2.4835 GHz band, or operate under appropriate authorization / in a shielded
  environment.

## 6. Performance summary

| Metric | Value / note |
|---|---|
| Range resolution | 3.75 m (two-target separation) |
| Coarse range accuracy | ≈ one FFT bin, improved by parabolic interpolation (SNR-dependent) |
| Fine displacement accuracy | sub-mm relative, ambiguous every λ/2 = 6.147 cm |
| Max range | SNR/antenna-limited (not sampling-limited); ~tens–hundreds of m for a strong reflector |
| Update rate | 1000 sweeps/s captured; live display ~5–10 Hz |

## 7. Related documents

- [`WAVEFORM_MATH.md`](WAVEFORM_MATH.md) — derivations (beat frequency, resolution, phase).
- [`SETUP.md`](SETUP.md) — install, bring-up, calibration, troubleshooting.
