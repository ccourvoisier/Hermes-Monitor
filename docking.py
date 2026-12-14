"""Stable top-edge anchoring in Qt logical coordinates, without native window inspection."""
from dataclasses import dataclass
import math

@dataclass(frozen=True)
class Rect:
    x:int
    y:int
    w:int
    h:int

def normalized_fraction(value):
    try:
        fraction=float(value)
        if not math.isfinite(fraction):return .75
        return min(1.,max(0.,fraction))
    except (TypeError,ValueError):return .75

def horizontal_fraction(area, center):
    return normalized_fraction((center-area.x)/max(1,area.w))

def top_position(area, width, fraction=.75):
    center=area.x+round(normalized_fraction(fraction)*area.w)
    x=max(area.x,min(area.x+area.w-width,center-width//2))
    return x,area.y
