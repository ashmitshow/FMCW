"""
radar_params.py  —  Single source of truth for the FMCW radar.
=================================================================
Every other script (chirp generator, GNU Radio flowgraph, offline and live
processing) imports these values so the transmitted waveform and the analysis
reference stay bit-for-bit consistent.

Band: 2.4 GHz ISM, 40 MHz sweep  ->  range resolution c/(2B) = 3.75 m.
Target hardware: single USRP B210, over-the-air (TX/RX antenna -> RX2 antenna).

    import config.radar_params as rp     # if run as a package
    -- or --
    from radar_params import *            # if config/ is on sys.path
"""

import numpy as np

# ----------------------------------------------------------------------------
# Physical constants
# ----------------------------------------------------------------------------
C = 299_792_458.0              # speed of light, m/s

# ----------------------------------------------------------------------------
# Waveform / RF parameters
# ----------------------------------------------------------------------------
FC        = 2.44e9             # center frequency [Hz]  (sweep 2.425-2.455 GHz, in ISM)
B         = 30e6              # sweep bandwidth [Hz]   -> dR = C/(2B) = 5.0 m
FS        = 40e6              # sample rate [Hz]  (FS > B; 40 MSPS full-duplex fits USB3)
T_SWEEP   = 1e-3              # sweep (chirp) period [s]  -> PRF = 1 kHz

# ----------------------------------------------------------------------------
# Derived quantities
# ----------------------------------------------------------------------------
N_SWEEP     = int(round(FS * T_SWEEP))     # samples per sweep = FFT length (50 000)
ALPHA       = B / T_SWEEP                   # chirp rate [Hz/s] = 4e10
LAMBDA      = C / FC                        # wavelength [m] = 0.1229 m
LAMBDA_HALF = LAMBDA / 2.0                  # phase ambiguity interval = 6.147 cm

# Range resolution and beat<->range conversion
RANGE_RES   = C / (2.0 * B)                 # 3.75 m
BEAT_PER_M  = 2.0 * B / (C * T_SWEEP)       # beat Hz per metre of range (266.7 Hz/m)
FREQ_RES    = FS / N_SWEEP                  # FFT bin width [Hz] = 1/T_SWEEP = 1 kHz
RANGE_BIN   = FREQ_RES / BEAT_PER_M         # metres per FFT bin (== RANGE_RES = 3.75 m)

# Unambiguous / SNR-limited maxima (informational; real limit is SNR + antenna gain)
R_MAX_SAMPLING = (FS / 2.0) / BEAT_PER_M    # range at Nyquist beat freq [m] (huge)

# ----------------------------------------------------------------------------
# Front-end / streaming parameters
# ----------------------------------------------------------------------------
TX_GAIN   = 50.0             # dB  (keep OTA power low; tune to your antennas)
RX_GAIN   = 40.0             # dB  (back off if the direct-path coupling saturates)
TX_ANT    = "TX/RX"          # B210 port used for transmit
RX_ANT    = "RX2"            # B210 port used for receive
DEVICE_ARGS = "type=b200,num_recv_frames=512,num_send_frames=512"

# ----------------------------------------------------------------------------
# Chirp waveform amplitude (0..1, headroom below full scale to avoid clipping)
# ----------------------------------------------------------------------------
TX_AMPLITUDE = 0.6

# ----------------------------------------------------------------------------
# File / transport paths
# ----------------------------------------------------------------------------
CHIRP_FILE = "chirp.bin"            # complex64 LFM chirp, one period (N_SWEEP samples)
BEAT_FILE  = "beat.cfile"          # complex64 RAW RX stream captured by the flowgraph
ZMQ_ADDR   = "tcp://127.0.0.1:5555"  # live raw-RX stream (flowgraph PUB -> python SUB)
# The live ZMQ path publishes ONE whole sweep (N_SWEEP-sample vector) every
# ZMQ_SWEEP_DECIM sweeps, so each message is a complete, internally-contiguous
# sweep and the display rate stays modest (PRF / decim).  The full-rate raw
# stream still goes to BEAT_FILE for offline analysis.
ZMQ_SWEEP_DECIM = 20               # publish 1 sweep in N -> ~50 Hz display @ 1 kHz PRF

# ----------------------------------------------------------------------------
# Analysis window: search band for the target beat (metres).
# Exclude the DC / direct-path leakage bin near zero range.
# ----------------------------------------------------------------------------
R_SEARCH_MIN = 2.0                 # metres: exclude only the DC/leakage bin 0;
                                   # a near target (e.g. 5 m = bin 1) stays searchable
R_SEARCH_MAX = 300.0               # practical OTA ceiling for a strong reflector


def summary() -> str:
    """Human-readable one-shot dump of the derived parameters."""
    return "\n".join([
        "FMCW radar parameters",
        "=====================",
        f"  fc            : {FC/1e9:.3f} GHz   (sweep {(FC-B/2)/1e9:.3f}-{(FC+B/2)/1e9:.3f} GHz)",
        f"  bandwidth B   : {B/1e6:.1f} MHz",
        f"  sample rate   : {FS/1e6:.1f} MHz",
        f"  sweep period T: {T_SWEEP*1e3:.3f} ms   (PRF {1/T_SWEEP:.0f} Hz)",
        f"  samples/sweep : {N_SWEEP}",
        f"  chirp rate a  : {ALPHA:.3e} Hz/s",
        f"  wavelength    : {LAMBDA*100:.3f} cm   (lambda/2 = {LAMBDA_HALF*100:.3f} cm)",
        "  ----",
        f"  range res dR  : {RANGE_RES:.3f} m",
        f"  beat<->range  : {BEAT_PER_M:.2f} Hz/m",
        f"  FFT bin       : {RANGE_BIN:.3f} m ({FREQ_RES:.0f} Hz)",
    ])


if __name__ == "__main__":
    print(summary())
