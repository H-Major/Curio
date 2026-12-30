"""Project icon colors. Keep the 0020 backfill reproducible for staged verification."""

from random import Random, SystemRandom

from chat_groups import GROUPS

Lab = tuple[float, float, float]
_RANDOM = SystemRandom()
_LINEAR = tuple(
    c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    for c in (i / 255 for i in range(256))
)


def _oklab(rgb: int) -> Lab:
    # Sample inside sRGB so even saturated candidates need no gamut clipping.
    r, g, b = _LINEAR[rgb >> 16], _LINEAR[rgb >> 8 & 255], _LINEAR[rgb & 255]
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (
        0.2104542553 * l_ + 0.7936177850 * m - 0.0040720468 * s,
        1.9779984951 * l_ - 2.4285922050 * m + 0.4505937099 * s,
        0.0259040371 * l_ + 0.7827717662 * m - 0.8086757660 * s,
    )


def _pick(used: list[Lab], rng: Random) -> tuple[str, Lab]:
    best = []
    accepted = 0
    while accepted < 64:
        rgb = rng.getrandbits(24)
        lab = _oklab(rgb)
        light, a, b = lab
        # Restrict OKLCH lightness and chroma, leaving hue unrestricted.
        if not (0.50 <= light <= 0.66 and 0.10**2 <= a * a + b * b <= 0.24**2):
            continue
        nearest = float("inf")
        for x, y, z in used:
            dl, da, db = light - x, a - y, b - z
            nearest = min(nearest, dl * dl + da * da + db * db)
            if nearest == 0 or (len(best) == 4 and nearest <= best[0][0]):
                break
        else:
            best.append((nearest, rgb, lab))
            best.sort()
            if len(best) > 4:
                best.pop(0)
        if nearest:
            accepted += 1
    _, rgb, lab = rng.choice(best)
    return f"#{rgb:06X}", lab


def random_color(d) -> str:
    # Include the current color on reroll, and archived projects on restore.
    used = [
        _oklab(int(color[1:], 16))
        for (color,) in d.execute(
            "SELECT icon_color FROM projects WHERE icon_color IS NOT NULL"
        )
    ]
    return _pick(used, _RANDOM)[0]


def colors_0020(project_ids) -> dict[str, str]:
    used: list[Lab] = []
    colors = {}
    for pid in project_ids:
        if pid not in GROUPS:
            color, lab = _pick(used, Random(pid))
            used.append(lab)
            colors[pid] = color
    return colors
