#!/usr/bin/env python3
"""
fmcw_live.py  —  Near-real-time FMCW range display.
===================================================
Subscribes to the flowgraph's ZMQ PUB beat stream (or tails BEAT_FILE), assembles
N_SWEEP-sample sweeps, runs the shared estimator, and shows a live GUI:

  * range profile (current sweep beat spectrum),
  * scrolling range-time waterfall,
  * live coarse/interp range + phase displacement readout,
  * "Set BG" / "Clear BG" buttons for background subtraction (moving-target view).

Adapted from ../Rotating_Radar/radar_gui.py (same live-plot + waterfall + zero-range
lock structure, driven by the beat stream instead of raw UHD pulses).

Run (flowgraph must be publishing on ZMQ_ADDR):
    python3 processing/fmcw_live.py            # ZMQ source (default)
    python3 processing/fmcw_live.py --file beat.cfile   # tail a growing file
"""
import os
import sys
import argparse
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.widgets import Button
from matplotlib.animation import FuncAnimation

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO, "config"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import radar_params as rp          # noqa: E402
import fmcw_estimator as est       # noqa: E402

ROWS = 80                          # waterfall history depth


# ---------------------------------------------------------------------------
# Beat-stream sources -> yield complete N_SWEEP sweeps
# ---------------------------------------------------------------------------
class ZmqSource:
    def __init__(self, addr):
        import zmq
        self.ctx = zmq.Context()
        self.sock = self.ctx.socket(zmq.SUB)
        self.sock.connect(addr)
        self.sock.setsockopt(zmq.SUBSCRIBE, b"")
        self.sock.setsockopt(zmq.RCVTIMEO, 2000)
        self.buf = np.zeros(0, np.complex64)
        self._zmq = zmq

    def next_sweep(self):
        while self.buf.size < rp.N_SWEEP:
            try:
                data = self.sock.recv()
            except self._zmq.error.Again:
                return None
            self.buf = np.concatenate([self.buf, np.frombuffer(data, np.complex64)])
        sweep = self.buf[:rp.N_SWEEP]
        self.buf = self.buf[rp.N_SWEEP:]
        return sweep


class FileSource:
    """Tail a growing complex64 file, one sweep at a time."""
    def __init__(self, path):
        self.f = open(path, "rb")

    def next_sweep(self):
        need = rp.N_SWEEP * 8   # complex64 = 8 bytes
        data = self.f.read(need)
        if len(data) < need:
            self.f.seek(-len(data), os.SEEK_CUR)   # rewind partial read
            return None
        return np.frombuffer(data, np.complex64)


def main() -> None:
    ap = argparse.ArgumentParser(description="Live FMCW range display.")
    ap.add_argument("--file", help="tail this complex64 beat file instead of ZMQ")
    ap.add_argument("--addr", default=rp.ZMQ_ADDR)
    args = ap.parse_args()

    src = FileSource(args.file) if args.file else ZmqSource(args.addr)

    # Prime the display range axis from one estimate (need one sweep first).
    print("waiting for first sweep ...")
    sweep = None
    while sweep is None:
        sweep = src.next_sweep()
    e0 = est.estimate_range(sweep)
    r_axis = e0.range_axis
    mask = (r_axis >= rp.R_SEARCH_MIN) & (r_axis <= min(rp.R_SEARCH_MAX, r_axis.max()))
    r_view = r_axis[mask]

    wf = np.full((ROWS, mask.sum()), -60.0)
    state = {"bg": None, "phi0": e0.phi}

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 8), facecolor="#0d1117")
    fig.subplots_adjust(top=0.88, hspace=0.35)
    ln, = ax1.plot(r_view, e0.spectrum_db[mask], color="#7fff7f", lw=0.9)
    ax1.set_xlim(r_view[0], r_view[-1]); ax1.set_ylim(-60, 2)
    ax1.set_xlabel("range (m)", color="#aaa"); ax1.set_ylabel("dB", color="#aaa")
    im = ax2.imshow(wf, aspect="auto", origin="lower", vmin=-50, vmax=0,
                    extent=[r_view[0], r_view[-1], 0, ROWS], cmap="viridis")
    ax2.set_xlabel("range (m)", color="#aaa"); ax2.set_ylabel("sweep", color="#aaa")
    ttl = fig.suptitle("starting ...", color="white")
    for a in (ax1, ax2):
        a.set_facecolor("#0d1117"); a.tick_params(colors="#aaa")
        for s in a.spines.values():
            s.set_edgecolor("#333")

    def set_bg(_):
        s = src.next_sweep()
        if s is not None:
            state["bg"] = est.estimate_range(s).spectrum_db[mask]

    def clr_bg(_):
        state["bg"] = None

    b1 = Button(fig.add_axes([0.66, 0.93, 0.14, 0.05]), "Set BG")
    b2 = Button(fig.add_axes([0.82, 0.93, 0.14, 0.05]), "Clear BG")
    b1.on_clicked(set_bg); b2.on_clicked(clr_bg)

    def upd(_):
        s = src.next_sweep()
        if s is None:
            return ln, im
        e = est.estimate_range(s)
        prof = e.spectrum_db[mask]
        if state["bg"] is not None:
            prof = prof - state["bg"]
        ln.set_ydata(prof)
        wf[:-1] = wf[1:]; wf[-1] = prof
        im.set_data(wf)
        disp_mm = -(rp.LAMBDA / (4 * np.pi)) * np.angle(
            np.exp(1j * (e.phi - state["phi0"]))) * 1000.0
        ttl.set_text(
            f"range {e.r_interp:6.2f} m (coarse {e.r_coarse:5.2f})  |  "
            f"SNR {e.snr_db:4.1f} dB  |  d(phase) {disp_mm:+6.2f} mm  |  "
            f"bg {'ON' if state['bg'] is not None else 'off'}")
        return ln, im

    FuncAnimation(fig, upd, interval=100, blit=False, cache_frame_data=False)
    plt.show()


if __name__ == "__main__":
    main()
