# Setup, Bring-up, Calibration & Troubleshooting

Target: **Ubuntu 24.04** · **GNU Radio 3.10.9.2** · **USRP B210** (USB 3.0).

---

## 1. Install

```bash
sudo apt update
sudo apt install -y gnuradio gnuradio-dev \
                    uhd-host libuhd-dev python3-uhd \
                    python3-numpy python3-matplotlib python3-zmq
```

Verify GNU Radio version (expect `3.10.9.x`):

```bash
gnuradio-config-info --version
```

Download the B210 FPGA/firmware images (once):

```bash
sudo uhd_images_downloader
```

Install the udev rules so you can talk to the B210 without root, then re-plug it:

```bash
sudo cp /usr/lib/uhd/utils/uhd-usrp.rules /etc/udev/rules.d/   # path may vary
sudo udevadm control --reload-rules && sudo udevadm trigger
```

## 2. Bring up the B210

```bash
uhd_find_devices           # should list a B210 (type=b200)
uhd_usrp_probe             # dumps daughterboard/rates; confirms USB3 ("Super Speed")
```

If `uhd_usrp_probe` warns about USB 2.0, use a USB 3.0 port/cable — at USB 2.0 the
50 MHz rate will overflow.

## 3. Wiring

**Over-the-air (target setup):**
- `TX/RX` port → transmit antenna.
- `RX2` port → receive antenna.
- Separate the two antennas (and cross-polarize if possible) to limit direct coupling.

**Cable-loopback (bring-up / calibration — do this first):**
- `TX/RX` → **≥30 dB attenuator** → `RX2`. This protects the RX input (never exceed
  −15 dBm in) and gives a clean, known-delay ground truth.

## 4. Run

```bash
# 1) generate the exact chirp used for both TX and the de-chirp reference
python3 scripts/gen_chirp.py --plot          # (drop --plot to skip the sanity figure)

# 2) transmit + capture the de-chirped beat stream (30 s)
python3 flowgraph/fmcw_tx_capture.py --duration 30
#    (or open flowgraph/fmcw_tx_capture.grc in gnuradio-companion and run it)

# 3a) offline analysis -> range_result.png
python3 processing/fmcw_range.py

# 3b) OR live display (run the flowgraph in one terminal, this in another)
python3 processing/fmcw_live.py              # ZMQ stream from the flowgraph
python3 processing/fmcw_live.py --file beat.cfile   # or tail the growing file
```

> The `.grc` is provided for GUI editing; **`fmcw_tx_capture.py` is the reference
> implementation**. If a block fails to load in your exact GRC build, rebuild the
> flowgraph from the block list in [`SPECIFICATION.md`](SPECIFICATION.md) §3 — the
> `.py` shows every block, parameter, and connection.

## 5. Calibration procedure

1. **Zero-range lock.** With antennas connected (or loopback), the strongest low-range
   peak is the direct path / leakage. The analysis takes it as range 0 and as the phase
   datum `φ_ref` (mirrors the `argmax` `p0` lock in `../Rotating_Radar/radar_gui.py`).
2. **Loopback delay check.** In cable loopback, the beat peak should sit at ≈0 m (cable
   delay only) and shift predictably if you add a known cable length
   (`ΔR = 0.66·c·Δτ/2` for coax velocity factor 0.66).
3. **Gain tuning.** Raise `RX_GAIN` until the target peak is well above noise but stop
   before overflow (`O`) flags appear. Lower it if the direct coupling saturates RX.

## 6. Verification checklist

| Check | Expected |
|---|---|
| Chain sanity (loopback +30 dB) | beat peak ≈ 0 m; moves with cable length |
| Resolution | two reflectors > 3.75 m apart → two peaks; closer → merge |
| OTA range | corner reflector at measured distance → range within ~1 bin (±3.75 m) |
| Phase fine-ranging | slide reflector a few cm on a stage → phase displacement matches to a few mm, no unexpected 6.147 cm wraps |
| Live | walk reflector in/out → peak + waterfall + displacement track it |
| Hardware health | no `O`/`U`/`L` flags over a 30 s capture |

## 7. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `O` (overflow) / `U` (underflow) on console | 50 MSPS full-duplex exceeds USB3; the shipped default is `B=30e6`/`FS=40e6` (5 m res) which fits. If flags persist, drop to `B=20e6`/`FS=25e6` (7.5 m res). Keep `FS > B` — lowering `FS` below the sweep bandwidth aliases the chirp. Use USB 3.0, close other apps. |
| `L` (late) | TX timing starved. Increase `num_send_frames` in `DEVICE_ARGS`; reduce `FS`/`B` together. |
| Big spike only at range 0 | Direct-path/DC/LO leakage — expected. Ensure `R_SEARCH_MIN` excludes it; increase antenna isolation. |
| Range peak drifts slowly | AD9361 TX/RX LO drift. Affects **phase/fine** ranging only; keep φ referenced to same-sweep direct path. Coarse FFT range is unaffected. |
| No target peak | Increase `TX_GAIN`/`RX_GAIN`; point antennas at a strong reflector; confirm target is beyond `R_SEARCH_MIN` (~7.5 m). |
| `Can't find B210` | `uhd_find_devices` empty → check USB3 cable, udev rules, `sudo uhd_images_downloader`. |
| ZMQ live shows nothing | Flowgraph not running or built without the zeromq block; use `--file beat.cfile` instead. |

## 8. Notes on the `gr-radar` toolbox (optional reference, not used here)

The kit-cel `gr-radar` OOT module has FMCW example flowgraphs and an *Echotimer* block
for synchronized TX/RX. Its reference platform is UHD 3.15 / Ubuntu 22.04 and its FMCW
path is only simulation-tested upstream, so it is **deliberately not on the critical
path** for this project. It remains a useful reference if you later want its estimator
blocks or the Echotimer synchronization approach.
