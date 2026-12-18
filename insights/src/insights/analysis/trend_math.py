from datetime import date
from math import isfinite


def slope(values):
    if len(values) < 2 or any(not isfinite(v) for v in values):
        return None
    n = len(values)
    center = (n - 1) / 2
    mean = sum(values) / n
    return sum((i - center) * (v - mean) for i, v in enumerate(values)) / sum(
        (i - center) ** 2 for i in range(n)
    )


def growth(previous, current):
    return None if previous <= 0 else (current - previous) / previous * 100


def summarize(dates, values):
    if len(dates) != len(values):
        raise ValueError("Dates and values must align")
    points = sorted(
        (date.fromisoformat(d[:10]), float(v)) for d, v in zip(dates, values, strict=True)
    )
    if not points:
        return {"slope_per_day": None, "yoy_percent": None, "observations": 0}
    if len({d for d, _ in points}) != len(points) or any(
        not isfinite(v) or v < 0 for _, v in points
    ):
        raise ValueError("Invalid numeric series")
    # Fit actual elapsed days; do not assume regularly spaced observations.
    xs = [(d - points[0][0]).days for d, _ in points]
    ys = [v for _, v in points]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    denominator = sum((x - mx) ** 2 for x in xs)
    fitted = (
        sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / denominator
        if denominator
        else None
    )
    last = points[-1][0]
    previous = next(
        (
            v
            for d, v in points
            if d.year == last.year - 1 and d.month == last.month and d.day == last.day
        ),
        None,
    )
    return {
        "slope_per_day": fitted,
        "yoy_percent": growth(previous, ys[-1]) if previous is not None else None,
        "observations": len(points),
        "first": str(points[0][0]),
        "last": str(last),
        "latest_index": ys[-1],
    }


def mention_growth(previous_count, current_count):
    return {
        "previous_count": previous_count,
        "current_count": current_count,
        "growth_percent": growth(previous_count, current_count),
        "limitation": "Collected sample only; coverage changes can affect counts.",
    }
