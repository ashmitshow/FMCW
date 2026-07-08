#!/usr/bin/env python3
"""
fmcw_tx_capture.py  —  GNU Radio FMCW TX + de-chirp capture (B210).
===================================================================
Runnable GNU Radio 3.10 flowgraph (no GRC needed).  Mirrors fmcw_tx_capture.grc:

    file_source(chirp.bin, repeat) --+--> UHD Sink   (TX/RX antenna)  ~~air~~>
                                     |
   UHD Source (RX2 antenna) --> [in0]|
                    chirp ref ---[in1]+--> Multiply-Conjugate ( RX * conj(ref) )
                                            |
                                            +--> File Sink  (beat.cfile)
                                            +--> ZMQ PUB    (live stream)

The de-chirp is done in the flowgraph so the RX and reference streams stay
sample-aligned in GNU Radio's buffers; the constant TX->RX hardware latency
becomes a fixed range bias that the Python processing calibrates out against the
direct-path leakage peak (zero-range lock).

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
import signal
import argparse

_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO, "config"))
import radar_params as rp  # noqa: E402

from gnuradio import gr, blocks, uhd  # noqa: E402


class FmcwTxCapture(gr.top_block):
    def __init__(self, chirp_file, beat_file, use_zmq=True):
        gr.top_block.__init__(self, "FMCW TX + Capture")

        # --- source: repeating chirp file (TX waveform AND de-chirp reference) ---
        # repeat=True; default begin_tag is already PMT_NIL, so no set_begin_tag needed.
        self.chirp_src = blocks.file_source(gr.sizeof_gr_complex, chirp_file, True)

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

        # --- de-chirp mixer:  out = RX * conj(chirp_ref) ---
        self.mixer = blocks.multiply_conjugate_cc(1)

        # --- sinks ---
        self.file_sink = blocks.file_sink(gr.sizeof_gr_complex, beat_file, False)
        self.file_sink.set_unbuffered(False)

        # --- wiring ---
        self.connect(self.chirp_src, self.usrp_sink)          # transmit
        self.connect(self.usrp_source, (self.mixer, 0))       # RX  -> in0
        self.connect(self.chirp_src, (self.mixer, 1))         # ref -> in1 (conj)
        self.connect(self.mixer, self.file_sink)

        self.zmq_sink = None
        if use_zmq:
            try:
                from gnuradio import zeromq
                # pub_sink(itemsize, vlen, address, timeout_ms, pass_tags, hwm)
                self.zmq_sink = zeromq.pub_sink(
                    gr.sizeof_gr_complex, 1, rp.ZMQ_ADDR, 100, False, -1, "")
                self.connect(self.mixer, self.zmq_sink)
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
