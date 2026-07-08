#!/usr/bin/env python3
"""
gen_chirp.py  —  Generate the exact complex LFM chirp used by the radar.
========================================================================
Writes one sweep period (N_SWEEP complex64 samples) to CHIRP_FILE.

The SAME file is:
  * loaded by the GNU Radio flowgraph's Vector Source (repeat=True) as the
    transmitted waveform, AND
  * used inside the flowgraph as the de-chirp reference (Multiply-Conjugate),
so the transmitted signal and the analysis reference are bit-for-bit identical.

Baseband model (centred so RF sweeps fc-B/2 .. fc+B/2):

    t          = n / FS,            n = 0 .. N_SWEEP-1
    f_inst(t)  = ALPHA * (t - T/2)          # ramps -B/2 -> +B/2 over one period
    s(t)       = A * exp( j * pi * ALPHA * (t - T/2)^2 )

Run:
    python3 scripts/gen_chirp.py [--plot]
"""
import os
import sys
import argparse
import numpy as np

# --- make config/radar_params.py importable regardless of CWD ----------------
_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO, "config"))
import radar_params as rp  # noqa: E402


def make_chirp() -> np.ndarray:
    """Return one period of the baseband LFM chirp as complex64."""
    n = np.arange(rp.N_SWEEP)
    t = n / rp.FS
    phase = np.pi * rp.ALPHA * (t - rp.T_SWEEP / 2.0) ** 2
    chirp = rp.TX_AMPLITUDE * np.exp(1j * phase)
    return chirp.astype(np.complex64)


def main() -> None:
    ap = argparse.ArgumentParser(description="Generate the FMCW LFM chirp.")
    ap.add_argument("--out", default=os.path.join(_REPO, rp.CHIRP_FILE),
                    help="output complex64 file (default: repo/chirp.bin)")
    ap.add_argument("--plot", action="store_true",
                    help="show instantaneous-frequency / IQ sanity plot")
    args = ap.parse_args()

    chirp = make_chirp()
    chirp.tofile(args.out)

    print(rp.summary())
    print("-" * 40)
    print(f"  wrote {chirp.size} complex64 samples -> {args.out}")
    print(f"  file size : {chirp.nbytes/1024:.1f} kiB")

    if args.plot:
        import matplotlib.pyplot as plt
        t = np.arange(rp.N_SWEEP) / rp.FS
        f_inst = rp.ALPHA * (t - rp.T_SWEEP / 2.0)      # analytic instantaneous freq
        fig, ax = plt.subplots(2, 1, figsize=(11, 7), facecolor="#0d1117",
                               tight_layout=True)
        ax[0].plot(t * 1e3, f_inst / 1e6, color="#00d4ff")
        ax[0].set_title("Instantaneous frequency (should ramp -B/2 -> +B/2)",
                        color="white")
        ax[0].set_xlabel("time (ms)", color="#aaa")
        ax[0].set_ylabel("f (MHz)", color="#aaa")
        view = min(rp.N_SWEEP, 2000)
        ax[1].plot(t[:view] * 1e6, chirp.real[:view], color="#00d4ff", lw=0.8, label="I")
        ax[1].plot(t[:view] * 1e6, chirp.imag[:view], color="#ff6b35", lw=0.8, label="Q")
        ax[1].set_title("Chirp IQ (first samples)", color="white")
        ax[1].set_xlabel("time (us)", color="#aaa")
        ax[1].legend(facecolor="#1a1a2e", labelcolor="white")
        for a in ax:
            a.set_facecolor("#0d1117")
            a.tick_params(colors="#aaa")
            for s in a.spines.values():
                s.set_edgecolor("#333")
        plt.show()


if __name__ == "__main__":
    main()
