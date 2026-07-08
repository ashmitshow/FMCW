# FMCW Radar — USRP B210 + GNU Radio 3.10

A hybrid FMCW (frequency-modulated continuous-wave) radar on a **single USRP B210**:
a **GNU Radio** flowgraph transmits a 2.44 GHz / 30 MHz chirp and captures the
de-chirped beat stream; **Python** does the range FFT, phase-based fine ranging, and
visualization.

- **Band:** 2.4 GHz ISM, 30 MHz sweep (40 MSPS) → **range resolution 5 m**
- **Output:** range (coarse FFT + parabolic interp) + phase displacement (sub-mm, relative)
- **Front-end:** over-the-air (TX/RX antenna → RX2 antenna)

```
scripts/gen_chirp.py ─► chirp.bin ─► flowgraph (TX + RAW-RX capture) ─► beat.cfile / ZMQ
                                                                            │  (raw RX)
                                        fmcw_range.py (batch) ◄─────────────┤
                                        fmcw_live.py  (live)  ◄─────────────┘
```

The de-chirp is done in **Python**, not the flowgraph: the RX is delayed from the
transmitted chirp by a large, session-dependent TX→RX loopback latency, so the
processing cross-correlates each RX sweep against the reference chirp to measure
that lag, then de-chirps with the reference aligned to it (this is the
calibration — it locks the direct-path leakage to range 0). See
[docs/WAVEFORM_MATH.md](docs/WAVEFORM_MATH.md).

## Quick start (on the Ubuntu 24 box with the B210 attached)

```bash
python3 scripts/gen_chirp.py                 # 1. build the chirp
python3 flowgraph/fmcw_tx_capture.py --duration 30   # 2. transmit + capture
python3 processing/fmcw_range.py             # 3a. offline analysis -> range_result.png
python3 processing/fmcw_live.py              # 3b. or live display (flowgraph running)
```

See **[docs/SETUP.md](docs/SETUP.md)** for install, wiring, calibration, and troubleshooting.

## Layout

| Path | Purpose |
|---|---|
| [`config/radar_params.py`](config/radar_params.py) | Single source of truth for all RF/waveform numbers |
| [`scripts/gen_chirp.py`](scripts/gen_chirp.py) | Generates `chirp.bin` (TX waveform = de-chirp reference) |
| [`flowgraph/fmcw_tx_capture.py`](flowgraph/fmcw_tx_capture.py) | GNU Radio flowgraph (reference impl) — TX + de-chirp + capture |
| [`flowgraph/fmcw_tx_capture.grc`](flowgraph/fmcw_tx_capture.grc) | Same flowgraph for GRC GUI editing |
| [`processing/fmcw_estimator.py`](processing/fmcw_estimator.py) | Shared coarse+fine range estimator |
| [`processing/fmcw_range.py`](processing/fmcw_range.py) | Offline batch analysis + plots |
| [`processing/fmcw_live.py`](processing/fmcw_live.py) | Near-real-time GUI (range profile + waterfall) |
| [`docs/SPECIFICATION.md`](docs/SPECIFICATION.md) | Requirements, parameters, block diagram, safety |
| [`docs/WAVEFORM_MATH.md`](docs/WAVEFORM_MATH.md) | Derivations (beat freq, resolution, phase ranging) |
| [`docs/SETUP.md`](docs/SETUP.md) | Install, bring-up, calibration, troubleshooting |

## Safety

Never apply more than **−15 dBm** to any B210 RF input; use **≥30 dB attenuation** for
any cable loopback. Keep 2.4 GHz emissions within ISM limits / appropriate authorization.

## Prior art reused

Adapted from the sibling `../Rotating_Radar/` project: the beat-FFT → range math from
`signals/tof_fmcw(2).py`, and the live matplotlib waterfall + zero-range `argmax` lock
from `radar_gui.py`.
