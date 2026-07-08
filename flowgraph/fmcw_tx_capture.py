#!/usr/bin/env python3
"""
fmcw_tx_capture.py  —  GNU Radio FMCW TX + RAW RX capture (B210).
===================================================================
Runnable GNU Radio 3.10 flowgraph (no GRC needed):

    file_source(chirp.bin, repeat) --> UHD Sink   (TX/RX antenna)  ~~air~~>

    UHD Source (RX2 antenna) --+--> File Sink  (beat.cfile = raw RX)
                               +--> ZMQ PUB    (live raw RX stream)

IMPORTANT: this flowgraph does NOT de-chirp.  The RX is delayed from the
transmitted chirp by a large, session-dependent TX->RX loopback latency
(hundreds of microseconds).  A hardware mixer against the free-running chirp
file cannot compensate that delay, so it produces an incoherent, flat beat
spectrum (no target peak).  Instead we capture the RAW RX stream and de-chirp in
Python (processing/fmcw_estimator.py), where each RX sweep is cross-correlated
against the reference chirp to measure the lag and then de-chirped with the
reference aligned to it -- which recovers the target peak.  The captured file
and ZMQ stream therefore contain raw RX samples, not a beat signal.

Prereqs (on the Ubuntu 24 box):
    python3 scripts/gen_chirp.py          # writes chirp.bin
    uhd_find_devices                      # B210 present, images loaded

Run:
    python3 flowgraph/fmcw_tx_capture.py --duration 30
    python3 flowgraph/fmcw_tx_capture.py --duration 0     # run until Ctrl-C
"""
import os
import sys
import time
import glob
import signal
import argparse

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO, "config"))
import radar_params as rp  # noqa: E402


def _ensure_uhd_images() -> None:
    """Make the B210 firmware/FPGA images discoverable before UHD opens the device.

    Some UHD packagings install the images under a version-stamped directory
    (e.g. /usr/share/uhd/4.9.0/images) that a differently-versioned UHD runtime
    does not search by default, so `uhd_find_devices` reports 'No UHD Devices
    Found' even though the B210 is plugged in.  If UHD_IMAGES_DIR is unset and
    the default location is missing, point it at a discovered images dir that
    actually contains the B200 firmware.  UHD reads UHD_IMAGES_DIR when the
    device is created, so setting it here (before the flowgraph is built) works.
    """
    if os.environ.get("UHD_IMAGES_DIR"):
        return
    if glob.glob("/usr/share/uhd/images/usrp_b2*_fw.hex"):
        return  # default location already has the images
    for cand in sorted(glob.glob("/usr/share/uhd/*/images"), reverse=True):
        if glob.glob(os.path.join(cand, "usrp_b2*_fw.hex")):
            os.environ["UHD_IMAGES_DIR"] = cand
            print(f"[info] UHD_IMAGES_DIR -> {cand}")
            return


_ensure_uhd_images()

from gnuradio import gr, blocks, uhd  # noqa: E402


class FmcwTxCapture(gr.top_block):
    def __init__(self, chirp_file, beat_file, use_zmq=True):
        gr.top_block.__init__(self, "FMCW TX + Capture")

        # --- TX: repeating chirp file -> USRP sink (TX/RX antenna) ---
        # repeat=True; default begin_tag is already PMT_NIL, so no set_begin_tag needed.
        self.tx_src = blocks.file_source(gr.sizeof_gr_complex, chirp_file, True)

        # --- USRP TX (B210, TX/RX antenna) ---
        self.usrp_sink = uhd.usrp_sink(
            rp.DEVICE_ARGS,
            uhd.stream_args(cpu_format="fc32", args="", channels=[0]),
            "",
        )
        self.usrp_sink.set_samp_rate(rp.FS)
        self.usrp_sink.set_center_freq(rp.FC, 0)
        self.usrp_sink.set_gain(rp.TX_GAIN, 0)
        self.usrp_sink.set_antenna(rp.TX_ANT, 0)

        # --- USRP RX (B210, RX2 antenna) ---
        self.usrp_source = uhd.usrp_source(
            rp.DEVICE_ARGS,
            uhd.stream_args(cpu_format="fc32", args="", channels=[0]),
        )
        self.usrp_source.set_samp_rate(rp.FS)
        self.usrp_source.set_center_freq(rp.FC, 0)
        self.usrp_source.set_gain(rp.RX_GAIN, 0)
        self.usrp_source.set_antenna(rp.RX_ANT, 0)

        # --- sinks: capture the RAW RX stream (NOT de-chirped) ---------------
        # De-chirp is done in Python (processing/), not here.  The RX is delayed
        # from the transmitted chirp by a large, session-dependent TX->RX
        # loopback latency; a hardware mixer against the free-running chirp file
        # cannot compensate that delay, so it yields an incoherent (flat) beat
        # spectrum.  The Python side cross-correlates each RX sweep against the
        # reference chirp to measure the lag, then de-chirps with the reference
        # aligned to it -- which recovers the target peak.  So we stream raw RX.
        self.file_sink = blocks.file_sink(gr.sizeof_gr_complex, beat_file, False)
        self.file_sink.set_unbuffered(False)

        # --- wiring ---
        self.connect(self.tx_src, self.usrp_sink)             # transmit
        self.connect(self.usrp_source, self.file_sink)        # raw RX -> file

        self.zmq_sink = None
        if use_zmq:
            try:
                from gnuradio import zeromq
                # Publish ONE complete sweep (an N_SWEEP-sample vector) every
                # ZMQ_SWEEP_DECIM sweeps.  Grouping into vectors and sending them
                # as atomic vlen=N messages guarantees each ZMQ message the live
                # GUI receives is a single, internally-contiguous sweep (so the
                # per-sweep de-chirp cross-correlation locks reliably), while the
                # decimation keeps the live data rate modest.
                N = rp.N_SWEEP
                self.s2v = blocks.stream_to_vector(gr.sizeof_gr_complex, N)
                self.keep = blocks.keep_one_in_n(
                    gr.sizeof_gr_complex * N, int(rp.ZMQ_SWEEP_DECIM))
                # pub_sink(itemsize, vlen, address, timeout_ms, pass_tags, hwm, key)
                self.zmq_sink = zeromq.pub_sink(
                    gr.sizeof_gr_complex, N, rp.ZMQ_ADDR, 100, False, -1, "")
                self.connect(self.usrp_source, self.s2v, self.keep, self.zmq_sink)
            except Exception as exc:  # zeromq block optional
                print(f"[warn] ZMQ PUB disabled ({exc}); file capture still active.")


def main() -> None:
    ap = argparse.ArgumentParser(description="FMCW TX + de-chirp capture on B210.")
    ap.add_argument("--chirp", default=os.path.join(_REPO, rp.CHIRP_FILE))
    ap.add_argument("--beat", default=os.path.join(_REPO, rp.BEAT_FILE))
    ap.add_argument("--duration", type=float, default=30.0,
                    help="seconds to run; 0 = until Ctrl-C")
    ap.add_argument("--no-zmq", action="store_true", help="disable live ZMQ stream")
    args = ap.parse_args()

    if not os.path.exists(args.chirp):
        sys.exit(f"[ERROR] chirp file missing: {args.chirp}\n"
                 f"        run:  python3 scripts/gen_chirp.py")

    print(rp.summary())
    print("=" * 55)
    print(f"  chirp : {args.chirp}")
    print(f"  beat  : {args.beat}")
    print(f"  zmq   : {'off' if args.no_zmq else rp.ZMQ_ADDR}")

    tb = FmcwTxCapture(args.chirp, args.beat, use_zmq=not args.no_zmq)

    stop = {"flag": False}
    signal.signal(signal.SIGINT, lambda *_: stop.__setitem__("flag", True))

    tb.start()
    print("  running ...  (Ctrl-C to stop)")
    t0 = time.time()
    try:
        while not stop["flag"]:
            time.sleep(0.2)
            if args.duration > 0 and (time.time() - t0) >= args.duration:
                break
    finally:
        tb.stop()
        tb.wait()
        print(f"  captured {time.time()-t0:.1f} s -> {args.beat}")


if __name__ == "__main__":
    main()
