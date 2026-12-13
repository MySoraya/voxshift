"""VoxShift — transformation vocale en temps réel (Linux PipeWire/PulseAudio, Windows WASAPI)."""

import warnings as _warnings

__version__ = "0.3.2"
APP_NAME = "VoxShift"
APP_ID = "voxshift"


# Avertissement de dépréciation sans conséquence émis par le code RVC/OpenVoice vendu (weight_norm).
_warnings.filterwarnings("ignore", message=r".*torch\.nn\.utils\.weight_norm.*", category=FutureWarning)
