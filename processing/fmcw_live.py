#!/usr/bin/env python3
"""
fmcw_live.py  —  Real-time FMCW target-position visualizer.
===========================================================
Subscribes to the flowgraph's ZMQ PUB *raw RX* stream (or tails BEAT_FILE),
assembles N_SWEEP-sample sweeps, de-chirps each one against the reference chirp
aligned to the measured TX->RX loopback lag (see processing/fmcw_estimator.py),
and shows a live GUI:

  * range profile (current beat spectrum) with the tracked target marked,
  * scrolling range-time waterfall,
  * target position vs time (the "watch it move" trace),
  * live range + SNR + phase-displacement readout,
  * background subtraction to isolate the *moving* target from static clutter
    (e.g. a wall) -- press "Set BG" with the scene static, then move the target.

Why de-chirp here and not in the flowgraph: the RX is delayed from the
transmitted chirp by a large, session-dependent hardware loopback latency, so a
hardware mixer against the free-running chirp file produces an incoherent, flat
spectrum.  We instead cross-correlate each RX sweep against the reference to find
the lag, then de-chirp with the reference rolled to align -- which locks the
strongest scatterer (direct-path leakage) to range 0 and puts the target at its
true range.  This is done every frame, so it is immune to occasional stream gaps.

Run (flowgraph must be publishing raw RX on ZMQ_ADDR):
    python3 processing/fmcw_live.py                     # ZMQ source (default)
    python3 processing/fmcw_live.py --file beat.cfile   # tail a raw-RX file
    python3 processing/fmcw_live.py --target 5.0        # label your target range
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

ROWS = 100                         # waterfall history depth
TRACE = 300                        # position-trace history (frames)
BG = "#0d1117"


# ---------------------------------------------------------------------------
# Raw-RX sources -> yield the most recent complete N_SWEEP sweep
# ---------------------------------------------------------------------------
class ZmqSource:
    """SUB to the flowgraph's raw-RX PUB.  The flowgraph publishes one complete
    sweep per message (a vlen=N_SWEEP vector), decimated to ~PRF/ZMQ_SWEEP_DECIM.
    ZMQ_CONFLATE keeps only the newest message, so the display always shows the
    freshest sweep with no growing backlog and no partial/torn sweeps."""
    def __init__(self, addr):
        import zmq
        self.ctx = zmq.Context()
        self.sock = self.ctx.socket(zmq.SUB)
        self.sock.setsockopt(zmq.CONFLATE, 1)      # keep only the latest sweep
        self.sock.setsockopt(zmq.SUBSCRIBE, b"")
        self.sock.setsockopt(zmq.RCVTIMEO, 2000)
        self.sock.connect(addr)
        self._zmq = zmq

    def next_sweep(self):
        try:
            data = self.sock.recv()                # exactly one N_SWEEP-sample sweep
        except self._zmq.error.Again:
            return None
        return np.frombuffer(data, np.complex64)


class FileSource:
    """Tail a growing complex64 raw-RX file, one sweep at a time."""
    def __init__(self, path):
        self.f = open(path, "rb")

    def next_sweep(self):
        need = rp.N_SWEEP * 8   # complex64 = 8 bytes
        data = self.f.read(need)
        if len(data) < need:
            self.f.seek(-len(data), os.SEEK_CUR)   # rewind partial read
            return None
        return np.frombuffer(data, np.complex64)


def _lock_lag(src, n_probe=30):
    """Skip start-up, then take the modal loopback lag over a few sweeps."""
    print("calibrating loopback lag (skip start-up) ...")
    for _ in range(200):                       # drop early underflow-heavy sweeps
        src.next_sweep()
    lags = []
    while len(lags) < n_probe:
        s = src.next_sweep()
        if s is None:
            continue
        lag, q = est.estimate_lag(s)
        lags.append(lag)
    vals, cnts = np.unique(lags, return_counts=True)
    lag = int(vals[np.argmax(cnts)])
    print(f"  locked lag = {lag} samples ({lag/rp.FS*1e6:.1f} us), "
          f"stable in {cnts.max()}/{len(lags)} probes")
    return lag


def main() -> None:
    ap = argparse.ArgumentParser(description="Real-time FMCW target-position GUI.")
    ap.add_argument("--file", help="tail this complex64 RAW-RX file instead of ZMQ")
    ap.add_argument("--addr", default=rp.ZMQ_ADDR)
    ap.add_argument("--target", type=float, default=None,
                    help="known target range [m], drawn as a reference line")
    ap.add_argument("--fixed-lag", action="store_true",
                    help="lock the lag once instead of re-measuring it every frame")
    args = ap.parse_args()

    src = FileSource(args.file) if args.file else ZmqSource(args.addr)

    lag0 = _lock_lag(src)

    def get_estimate(relock_state):
        """Fetch a fresh sweep, de-chirp with the (locked or re-measured) lag."""
        s = src.next_sweep()
        if s is None:
            return None
        lag = est.estimate_lag(s)[0] if relock_state["on"] else relock_state["lag"]
        relock_state["lag"] = lag
        return est.estimate_range(est.dechirp(s, lag))

    state = {"on": not args.fixed_lag, "lag": lag0, "bg": None, "phi0": None,
             "r0": None, "trace": []}

    # prime the display axes from one estimate
    print("waiting for first sweep ...")
    e0 = None
    while e0 is None:
        e0 = get_estimate(state)
    r_axis = e0.range_axis
    mask = (r_axis >= rp.R_SEARCH_MIN) & (r_axis <= min(60.0, r_axis.max()))
    r_view = r_axis[mask]
    state["phi0"] = e0.phi

    # ---- figure layout -----------------------------------------------------
    fig = plt.figure(figsize=(12, 9), facecolor=BG)
    gs = fig.add_gridspec(3, 1, height_ratios=[1.1, 1.0, 1.2],
                          hspace=0.42, left=0.09, right=0.97, top=0.86, bottom=0.08)
    ax_prof = fig.add_subplot(gs[0])
    ax_wf = fig.add_subplot(gs[1])
    ax_trace = fig.add_subplot(gs[2])

    # range profile
    ln, = ax_prof.plot(r_view, e0.spectrum_db[mask], color="#7fff7f", lw=1.1)
    pk_mark, = ax_prof.plot([], [], "v", color="#ff4444", ms=11)
    ax_prof.set_xlim(r_view[0], r_view[-1]); ax_prof.set_ylim(-55, 3)
    ax_prof.set_xlabel("range (m)", color="#aaa")
    ax_prof.set_ylabel("magnitude (dB)", color="#aaa")
    ax_prof.set_title("Range profile (de-chirped, aligned)", color="white", fontsize=10)
    if args.target is not None:
        ax_prof.axvline(args.target, color="#00d4ff", ls=":", lw=1.3,
                        label=f"target {args.target:.1f} m")
        ax_prof.legend(facecolor="#1a1a2e", labelcolor="white", loc="upper right")

    # waterfall
    wf = np.full((ROWS, mask.sum()), -55.0)
    im = ax_wf.imshow(wf, aspect="auto", origin="lower", vmin=-45, vmax=0,
                      extent=[r_view[0], r_view[-1], 0, ROWS], cmap="viridis")
    ax_wf.set_xlabel("range (m)", color="#aaa")
    ax_wf.set_ylabel("time (sweeps ago)", color="#aaa")
    ax_wf.set_title("Range-time waterfall", color="white", fontsize=10)

    # position trace
    tr_ln, = ax_trace.plot([], [], color="#c084fc", lw=1.6)
    ax_trace.set_xlim(-TRACE, 0); ax_trace.set_ylim(r_view[0], r_view[-1])
    ax_trace.set_xlabel("frame (relative)", color="#aaa")
    ax_trace.set_ylabel("target range (m)", color="#aaa")
    ax_trace.set_title("Target position vs time", color="white", fontsize=10)
    ax_trace.grid(alpha=0.15)

    ttl = fig.suptitle("starting ...", color="white", fontsize=13, fontweight="bold")

    for a in (ax_prof, ax_wf, ax_trace):
        a.set_facecolor(BG); a.tick_params(colors="#aaa")
        for s in a.spines.values():
            s.set_edgecolor("#333")

    # ---- buttons -----------------------------------------------------------
    def _btn(x, label):
        b = Button(fig.add_axes([x, 0.92, 0.13, 0.05]), label,
                   color="#1a1a2e", hovercolor="#33334e")
        b.label.set_color("white")
        return b

    def set_bg(_):
        e = get_estimate(state)
        if e is not None:
            state["bg"] = e.spectrum_db[mask]

    def clr_bg(_):
        state["bg"] = None

    def set_zero(_):
        e = get_estimate(state)
        if e is not None:
            state["phi0"] = e.phi
            state["r0"] = e.r_interp

    b_bg = _btn(0.09, "Set BG"); b_bg.on_clicked(set_bg)
    b_clr = _btn(0.24, "Clear BG"); b_clr.on_clicked(clr_bg)
    b_zero = _btn(0.39, "Set Zero"); b_zero.on_clicked(set_zero)

    # ---- animation ---------------------------------------------------------
    def upd(_):
        e = get_estimate(state)
        if e is None:
            return ln, im, tr_ln, pk_mark
        prof = e.spectrum_db[mask]
        disp_prof = prof - state["bg"] if state["bg"] is not None else prof

        # track the peak of the *displayed* profile (BG-subtracted isolates movers)
        kloc = int(np.argmax(disp_prof))
        r_peak = r_view[kloc]

        ln.set_ydata(disp_prof)
        pk_mark.set_data([r_peak], [disp_prof[kloc]])
        wf[:-1] = wf[1:]; wf[-1] = disp_prof
        im.set_data(wf); im.set_clim(vmin=np.percentile(wf, 5), vmax=disp_prof.max())

        state["trace"].append(r_peak)
        state["trace"] = state["trace"][-TRACE:]
        y = np.array(state["trace"]); x = np.arange(-len(y) + 1, 1)
        tr_ln.set_data(x, y)

        # fine phase displacement relative to the zero datum
        phi0 = state["phi0"]
        disp_mm = -(rp.LAMBDA / (4 * np.pi)) * np.angle(
            np.exp(1j * (e.phi - phi0))) * 1000.0
        rel = f"  |  Δ {r_peak - state['r0']:+.2f} m" if state["r0"] is not None else ""
        ttl.set_text(
            f"target {r_peak:5.2f} m{rel}   |   SNR {e.snr_db:4.1f} dB   |   "
            f"fine Δphase {disp_mm:+6.2f} mm   |   "
            f"BG {'ON' if state['bg'] is not None else 'off'}   |   "
            f"lag {state['lag']}")
        return ln, im, tr_ln, pk_mark

    anim = FuncAnimation(fig, upd, interval=80, blit=False, cache_frame_data=False)
    fig._anim = anim   # keep a reference so it isn't garbage-collected
    plt.show()


if __name__ == "__main__":
    main()
