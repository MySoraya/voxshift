"""VoxShift — transformation vocale en temps réel pour Linux (PipeWire / PulseAudio)."""

__version__ = "0.1.0"
APP_NAME = "VoxShift"
APP_ID = "voxshift"

import warnings as _warnings

# Avertissement de dépréciation sans conséquence émis par le code RVC/OpenVoice vendu (weight_norm).
_warnings.filterwarnings("ignore", message=r".*torch\.nn\.utils\.weight_norm.*", category=FutureWarning)
