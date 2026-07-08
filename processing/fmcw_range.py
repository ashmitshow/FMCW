#!/usr/bin/env python3
"""
fmcw_range.py  —  Offline FMCW range analysis (batch).
======================================================
Loads a captured beat stream (BEAT_FILE = RX * conj(TX_ref) from the flowgraph),
segments it into sweeps, and reports:

  * range profile (averaged beat spectrum) with the detected peak,
  * coarse and parabolic-interpolated range,
  * phase-derived relative displacement vs. time (sub-mm, ambiguous mod lambda/2).

Adapted from ../Rotating_Radar/signals/tof_fmcw(2).py (same FFT/beat/range idea,
extended with the shared coarse+fine estimator).

Run:
    python3 processing/fmcw_range.py [beat.cfile] [--max-sweeps 2000]
"""
import os
import sys
import argparse
import numpy as np
import matplotlib.pyplot as plt

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO, "config"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import radar_params as rp          # noqa: E402
import fmcw_estimator as est       # noqa: E402

BG = "#0d1117"


def _style(ax):
    ax.set_facecolor(BG)
    ax.tick_params(colors="#aaa")
    for s in ax.spines.values():
        s.set_edgecolor("#333")


def main() -> None:
    ap = argparse.ArgumentParser(description="Offline FMCW range analysis.")
    ap.add_argument("beat", nargs="?", default=os.path.join(_REPO, rp.BEAT_FILE),
                    help="complex64 beat stream file")
    ap.add_argument("--max-sweeps", type=int, default=2000)
    ap.add_argument("--skip-sec", type=float, default=0.5,
                    help="drop this many seconds of start-up (underflow-heavy) samples")
    ap.add_argument("--guard", type=int, default=0,
                    help="zero N samples at each sweep edge (reset-transient guard)")
    ap.add_argument("--out", default=os.path.join(_REPO, "range_result.png"))
    args = ap.parse_args()

    if not os.path.exists(args.beat):
        sys.exit(f"[ERROR] beat file not found: {args.beat}\n"
                 f"        run the flowgraph first to capture {rp.BEAT_FILE}.")

    print(rp.summary())
    print("=" * 55)
    raw = np.fromfile(args.beat, dtype=np.complex64)
    skip = int(args.skip_sec * rp.FS)              # drop underflow-heavy start-up
    raw = raw[skip:] if raw.size > skip + rp.N_SWEEP else raw
    sweeps = est.segment_sweeps(raw, n_sweeps=args.max_sweeps, guard=args.guard)
    n = sweeps.shape[0]
    print(f"  raw RX samples : {raw.size:,}  ->  {n} sweeps "
          f"(after {args.skip_sec:.1f}s skip)")

    # --- calibration: TX->RX loopback lag is constant post-warmup; take the
    # mode over several sweeps so an occasional drop-corrupted sweep can't skew it.
    lags = np.array([est.estimate_lag(sweeps[i])[0] for i in range(min(n, 50))])
    vals, cnts = np.unique(lags, return_counts=True)
    lag = int(vals[np.argmax(cnts)])
    _, q = est.estimate_lag(sweeps[0])
    print(f"  loopback lag   : {lag} samples ({lag/rp.FS*1e6:.1f} us)  "
          f"[locked in {cnts.max()}/{len(lags)} sweeps, corr {q:.0f}x]")

    # Per-sweep estimates (de-chirp each raw sweep with the aligned reference)
    ests = [est.estimate_range(est.dechirp(s, lag)) for s in sweeps]
    r_interp = np.array([e.r_interp for e in ests])
    phi = np.array([e.phi for e in ests])
    snr = np.array([e.snr_db for e in ests])

    # Averaged range profile (mean magnitude spectrum, in dB)
    spec_lin = np.mean([10 ** (e.spectrum_db / 20.0) for e in ests], axis=0)
    spec_db = 20 * np.log10(spec_lin / (spec_lin.max() + 1e-12) + 1e-12)
    r_axis = ests[0].range_axis

    disp_cm = est.displacement_from_phase(phi) * 100.0
    t_s = np.arange(n) * rp.T_SWEEP

    r_med = float(np.median(r_interp))
    print("-" * 55)
    print(f"  Range (median, interp) : {r_med:.3f} m")
    print(f"  Range (coarse bin)     : {np.median([e.r_coarse for e in ests]):.3f} m")
    print(f"  Peak SNR (median)      : {np.median(snr):.1f} dB")
    print(f"  Displacement span      : {disp_cm.max()-disp_cm.min():.3f} cm "
          f"(phase, relative)")
    print("-" * 55)

    # ---- plots -------------------------------------------------------------
    fig, ax = plt.subplots(3, 1, figsize=(13, 11), facecolor=BG, tight_layout=True)

    # 1. Range profile
    mask = (r_axis >= rp.R_SEARCH_MIN) & (r_axis <= min(rp.R_SEARCH_MAX, r_axis.max()))
    ax[0].plot(r_axis[mask], spec_db[mask], color="#7fff7f", lw=0.9)
    ax[0].axvline(r_med, color="#ff4444", ls="--", lw=1.6, label=f"peak = {r_med:.2f} m")
    ax[0].set_title("Range profile (averaged beat spectrum)", color="white")
    ax[0].set_xlabel("range (m)", color="#aaa")
    ax[0].set_ylabel("magnitude (dB)", color="#aaa")
    ax[0].legend(facecolor="#1a1a2e", labelcolor="white")

    # 2. Interpolated range vs time
    ax[1].plot(t_s, r_interp, color="#00d4ff", lw=0.8)
    ax[1].set_title("Range (parabolic-interpolated) vs time", color="white")
    ax[1].set_xlabel("time (s)", color="#aaa")
    ax[1].set_ylabel("range (m)", color="#aaa")

    # 3. Phase-derived relative displacement (fine)
    ax[2].plot(t_s, disp_cm, color="#c084fc", lw=0.9)
    ax[2].set_title("Relative displacement from phase (sub-mm; wraps every "
                    f"{rp.LAMBDA_HALF*100:.2f} cm)", color="white")
    ax[2].set_xlabel("time (s)", color="#aaa")
    ax[2].set_ylabel("displacement (cm)", color="#aaa")

    for a in ax:
        _style(a)

    fig.suptitle(f"FMCW range = {r_med:.2f} m  |  SNR {np.median(snr):.1f} dB  |  "
                 f"dR = {rp.RANGE_RES:.2f} m  |  fc {rp.FC/1e9:.2f} GHz",
                 color="white", fontsize=13, fontweight="bold")
    plt.savefig(args.out, dpi=150, bbox_inches="tight", facecolor=BG)
    print(f"  plot saved -> {args.out}")
    plt.show()


if __name__ == "__main__":
    main()
