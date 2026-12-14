"""Shot planning and dialogue timing for the local presenter pipeline.
Pure planning helpers; no model downloads or rendering side effects.
"""
from dataclasses import dataclass
import math

@dataclass(frozen=True)
class Shot:
    speaker: str
    camera: str
    action: str
    keyframe: str

# Each setup needs a separately approved/generated reference frame.
SETUPS = (
    ("wide", "Sergey walks toward the Christmas tree; Valera waves", "studio_wide"),
    ("medium panda", "Valera walks toward the gift boxes and gestures", "panda_gifts"),
    ("tracking medium", "Sergey walks toward the zodiac display and points", "zodiac_display"),
    ("close panda", "Valera checks an empty wallet and reacts", "panda_wallet"),
    ("two shot", "Sergey opens a gift box; Valera leans closer", "gift_table"),
    ("close panda", "Valera looks excited and raises both paws", "panda_excited"),
    ("medium Sergey", "Sergey turns toward glowing zodiac decorations", "zodiac_side"),
    ("medium panda", "Valera picks up a jar and looks puzzled", "panda_jar"),
    ("wide tracking", "Sergey walks back toward the tree", "tree_side"),
    ("medium panda", "Valera struggles with a festive garland", "panda_garland"),
    ("two shot", "Both hosts stand near the tree; Sergey waves", "farewell"),
    ("wide pullback", "Valera reaches for a mandarin and waves goodbye", "final_wide"),
)

def horoscope_shots():
    return tuple(Shot("Sergey" if i % 2 == 0 else "Valera", *setup)
                 for i, setup in enumerate(SETUPS))

def render_seconds(audio_seconds: float, tail: float = 0.12) -> int:
    if not math.isfinite(audio_seconds) or audio_seconds <= 0 or tail < 0:
        raise ValueError("Invalid audio duration")
    return max(1, math.ceil(audio_seconds + tail))

def speech_bounds(samples, sample_rate: int, threshold: float = 0.003,
                  guard_ms: int = 100):
    """Return conservative edge trim bounds for mono normalized PCM.
    Never remove internal pauses; preserve all-silent clips unchanged.
    """
    if sample_rate <= 0 or threshold <= 0 or guard_ms < 0:
        raise ValueError("Invalid trim parameters")
    active = [i for i, value in enumerate(samples) if abs(value) >= threshold]
    if not active:
        return 0, len(samples)
    guard = round(sample_rate * guard_ms / 1000)
    return max(0, active[0] - guard), min(len(samples), active[-1] + 1 + guard)
