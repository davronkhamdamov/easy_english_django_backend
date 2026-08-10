"""
Shared utility functions for scoring, calculations, and common logic across features.
"""

def academic_reading_raw_to_band(raw_score: int) -> float:
    score = max(0, min(40, raw_score))
    if score >= 39: return 9.0
    if score >= 37: return 8.5
    if score >= 35: return 8.0
    if score >= 33: return 7.5
    if score >= 30: return 7.0
    if score >= 27: return 6.5
    if score >= 23: return 6.0
    if score >= 19: return 5.5
    if score >= 15: return 5.0
    if score >= 13: return 4.5
    if score >= 10: return 4.0
    if score >= 8: return 3.5
    if score >= 6: return 3.0
    if score >= 4: return 2.5
    if score >= 2: return 2.0
    return 1.0


def general_reading_raw_to_band(raw_score: int) -> float:
    score = max(0, min(40, raw_score))
    if score >= 40: return 9.0
    if score >= 39: return 8.5
    if score >= 37: return 8.0
    if score >= 36: return 7.5
    if score >= 34: return 7.0
    if score >= 32: return 6.5
    if score >= 30: return 6.0
    if score >= 27: return 5.5
    if score >= 23: return 5.0
    if score >= 19: return 4.5
    if score >= 15: return 4.0
    if score >= 12: return 3.5
    if score >= 9: return 3.0
    if score >= 6: return 2.5
    if score >= 3: return 2.0
    return 1.0


def listening_raw_to_band(raw_score: int) -> float:
    score = max(0, min(40, raw_score))
    if score >= 39: return 9.0
    if score >= 37: return 8.5
    if score >= 35: return 8.0
    if score >= 32: return 7.5
    if score >= 30: return 7.0
    if score >= 26: return 6.5
    if score >= 23: return 6.0
    if score >= 18: return 5.5
    if score >= 16: return 5.0
    if score >= 13: return 4.5
    if score >= 10: return 4.0
    if score >= 8: return 3.5
    if score >= 6: return 3.0
    if score >= 4: return 2.5
    if score >= 2: return 2.0
    return 1.0


def calculate_overall_band(scores: list[float]) -> float:
    if not scores: return 0.0
    avg = sum(scores) / len(scores)
    floor_val = int(avg)
    rem = avg - floor_val
    if rem < 0.25:
        return float(floor_val)
    elif rem < 0.75:
        return float(floor_val) + 0.5
    else:
        return float(floor_val) + 1.0
