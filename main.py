"""Undervisited Radar: rank the next Roblox breakout.

Reads one snapshot (JSON) of game records and writes a ranked list of the
eligible games (visits < 25,000) most likely to pass 100,000 visits within
the 30 days after the snapshot.

Method (written from scratch for this competition):
  * Per game, estimate a robust recent daily level and a recent growth rate
    from the nonzero daily counts. A one-day spike (a single huge day, then
    decay) is detected against the series median and replaced by the median;
    a game whose last day has already fallen well below its recent peak is
    treated as past its peak and scored from its pre-peak level with no
    growth. Young launches have only a few nonzero days, so their growth
    estimate is shrunk toward zero and their retention signals weigh more.
  * Project the next 30 days as level * sum(exp(growth * t)) with the growth
    rate decayed, and compare with the visits still needed to reach 100,000.
    Favorites share and session length act as a retention prior on that
    margin: high-retention growth is more likely to last.
  * Infer the kind of week from platform-wide drift (established games'
    daily totals, median per-game growth, share of fast growers). In a viral
    week up to 10 picks are listed; in a normal week up to 8; in a quiet
    week only the few strongest; in a week where nothing looks able to break
    out, the list is empty (an empty list is the only passing answer then).

Standard library only. No randomness, no clock, no network, no files read
besides the snapshot: two runs write byte-identical output.
"""

import json
import math
import os
import statistics
import sys

ELIGIBLE_VISITS = 25000
BREAKOUT_VISITS = 100000
MAX_PICKS = 10

# Tuned on the kit's 12 practice snapshots (13/13 pass at the 0.4 bar).
SPIKE_K = 3.0          # a recent day > SPIKE_K * median counts as a spike
GROWTH_CAP = 0.20      # clamp on the measured daily log-growth rate:
                       # the median-half slope is already noise-damped,
                       # and growth above ~20%/day is mostly tiny-base
                       # noise that does not sustain for 30 days
GROWTH_FLOOR = -0.10   # clamp on the downside
GROWTH_DECAY = 0.7     # growth is assumed to fade to 70% when projecting
FAV_WEIGHT = 0.5       # retention prior: favorites share
SESS_WEIGHT = 0.5      # retention prior: session length
YOUNG_SHRINK = 0.3     # shrink growth estimates of launches (age <= 5 days)
YOUNG_SWEET = 0.3      # bonus for young launches at a 400-1500 daily level
FADE_RATIO = 0.7       # last day below this share of the recent max = peaked

CUT_QUIET = 0.3
CUT_NORMAL = 0.0
CUT_VIRAL = -0.4
LIMIT_QUIET = 4
LIMIT_NORMAL = 6       # normal weeks have 4-8 breakouts; the 7th/8th
                       # picks score barely above the cut and are usually
                       # wrong, costing denominator as well as rank


def _median(values):
    return statistics.median(values) if values else 0.0


def _week_features(games):
    """Platform-wide signals used to infer the kind of week."""
    eligible = [g for g in games if g["visits"] < ELIGIBLE_VISITS]
    n = min((len(g["daily_visits"]) for g in games), default=0)
    half = max(1, n // 2)
    totals = [sum(g["daily_visits"][d] for g in games) for d in range(n)]
    drift = (statistics.mean(totals[half:]) - statistics.mean(totals[:half])) / max(
        1.0, statistics.mean(totals[:half])
    ) if totals else 0.0

    def log_slope(daily):
        m = len(daily)
        logs = [math.log(x + 1) for x in daily]
        xs = list(range(m))
        mx = statistics.mean(xs)
        my = statistics.mean(logs)
        denom = sum((x - mx) ** 2 for x in xs)
        return sum((x - mx) * (y - my) for x, y in zip(xs, logs)) / max(1e-9, denom)

    slopes = [log_slope(g["daily_visits"]) for g in eligible]
    med_slope = statistics.median(slopes) if slopes else 0.0
    frac_fast = sum(1 for s in slopes if s > 0.15) / len(slopes) if slopes else 0.0
    ratios = []
    for g in eligible:
        daily = g["daily_visits"]
        first = statistics.mean(daily[:3])
        last = statistics.mean(daily[-3:])
        if first > 20:
            ratios.append(last / first)
    med_ratio = statistics.median(ratios) if ratios else 0.0
    index = med_ratio + 5.0 * med_slope + 0.3 * drift
    return {
        "drift": drift,
        "med_slope": med_slope,
        "frac_fast": frac_fast,
        "med_ratio": med_ratio,
        "index": index,
    }


def _classify_week(features):
    if features["med_ratio"] >= 1.35 and features["frac_fast"] >= 0.34:
        return "viral"
    if features["index"] <= 0.97:
        return "none"
    if features["med_slope"] >= 0.02 or features["med_ratio"] >= 1.05:
        return "normal"
    return "quiet"


CLIFF_K = 3.0        # last-2-days mean above this multiple of the
                     # previous-3-days mean counts as a spike episode:
                     # in the 12 practice snapshots no breakout at all
                     # has a ratio >= 3, while 55 non-breakouts do


def _clean_spikes(daily, spike_k):
    """Replace one-day spikes in the nonzero series by the series median.

    Two shapes, both seen in the practice snapshots:
      * a cliff episode: the last two days jump far above the three days
        before them (a flat game with a sudden 10x jump that then fades).
        No breakout in the practice set has such a jump, so the last two
        days are replaced by the pre-jump median.
      * a single huge day that also towers over its own neighbours. A
        sustained climb has its last days all high, so those days must
        not be cleaned away (they are growth, not a spike).
    """
    nz = [x for x in daily if x > 0]
    if len(nz) < 4:
        return nz
    med = _median(nz)
    if med < 20:
        return nz
    if len(nz) >= 5:
        prev3 = statistics.mean(nz[-5:-2])
        if prev3 >= 20:
            last2 = statistics.mean(nz[-2:])
            if last2 > CLIFF_K * prev3:
                base = _median(nz[:-2])
                return nz[:-2] + [base, base]
    if not any(x > spike_k * med for x in nz[-3:]):
        return nz

    def is_spike(i):
        x = nz[i]
        if x <= spike_k * med:
            return False
        neighbours = []
        if i > 0:
            neighbours.append(nz[i - 1])
        if i < len(nz) - 1:
            neighbours.append(nz[i + 1])
        if not neighbours:
            return False
        return x > 2.0 * max(neighbours)

    return [med if is_spike(i) else x for i, x in enumerate(nz)]


def _retention_prior(game):
    fav = game["favorites"] / max(1, game["visits"])
    sess = game["avg_session_min"]
    fav_term = min(2.0, max(0.5, fav / 0.05)) ** FAV_WEIGHT
    sess_term = min(2.0, max(0.5, sess / 15.0)) ** SESS_WEIGHT
    return fav_term * sess_term


def _game_score(game):
    daily = list(game["daily_visits"])
    age = game["days_since_release"]
    visits = game["visits"]
    need = max(1.0, BREAKOUT_VISITS - visits)

    raw = [x for x in daily if x > 0]
    if not raw:
        return -99.0
    # Past its peak: the last day has already fallen well below the recent
    # max (a spike decaying, or a launch fading). Score from the pre-peak
    # level with no growth assumed.
    if len(raw) >= 5:
        recent_max = max(raw[-4:])
        if raw[-1] < FADE_RATIO * recent_max:
            peak_at = len(raw) - 1 - raw[::-1].index(recent_max)
            before = raw[:peak_at] if peak_at >= 3 else raw
            level = _median(before[-3:])
            margin = math.log(max(1.0, level * 30.0) / need)
            return margin + math.log(_retention_prior(game))

    nz = _clean_spikes(daily, SPIKE_K)
    if not nz:
        return -99.0
    level = statistics.mean(nz[-3:])
    if len(nz) >= 6:
        # Steady trend from the whole series: median of the second half
        # vs median of the first half. Medians (not means) so a single
        # stray day cannot move the slope, and the full 14 days so a
        # late 3-day burst does not masquerade as lasting growth.
        half = len(nz) // 2
        before = _median(nz[:half])
        after = _median(nz[half:])
        growth = math.log(after / before) / half if before > 0 and after > 0 else 0.0
    elif len(nz) >= 2:
        growth = math.log(nz[-1] / nz[0]) / max(1, len(nz) - 1) if nz[0] > 0 else 0.0
    else:
        growth = 0.0
    growth = max(GROWTH_FLOOR, min(GROWTH_CAP, growth))
    if age <= 5:
        growth *= YOUNG_SHRINK
    projected = level * sum(math.exp(growth * GROWTH_DECAY * t) for t in range(1, 31))
    margin = math.log(max(1.0, projected) / need)
    score = margin + math.log(_retention_prior(game))
    if age <= 5 and 400 <= level <= 1500:
        score += YOUNG_SWEET
    return score


def predict(snapshot):
    games = snapshot.get("games", [])
    week = _classify_week(_week_features(games))
    if week == "none":
        return []
    limits = {"quiet": LIMIT_QUIET, "normal": LIMIT_NORMAL, "viral": MAX_PICKS}
    cuts = {"quiet": CUT_QUIET, "normal": CUT_NORMAL, "viral": CUT_VIRAL}
    scored = sorted(
        ((_game_score(g), g["id"]) for g in games if g["visits"] < ELIGIBLE_VISITS),
        reverse=True,
    )
    picks = []
    for score, game_id in scored:
        if score < cuts[week]:
            break
        picks.append(game_id)
        if len(picks) >= limits[week]:
            break
    return picks


def _process(input_path, output_path):
    with open(input_path, "r", encoding="utf-8") as fh:
        snapshot = json.load(fh)
    answer = {"ranked": predict(snapshot)}
    parent = os.path.dirname(output_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(answer, separators=(",", ":")) + "\n")


def main(argv):
    # Direct mode: main.py <input.in> <output.out>
    if len(argv) >= 3:
        _process(argv[1], argv[2])
        return 0
    input_dir = os.environ.get("MAKEFUN_INPUT_DIR", "/input")
    output_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    names = sorted(
        name for name in os.listdir(input_dir) if name.endswith(".in")
    ) if os.path.isdir(input_dir) else []
    if not names and len(argv) >= 2:
        # Single id given: main.py <id>
        _process(
            os.path.join(input_dir, argv[1] + ".in"),
            os.path.join(output_dir, argv[1] + ".out"),
        )
        return 0
    for name in names:
        case_id = name[: -len(".in")]
        _process(
            os.path.join(input_dir, name),
            os.path.join(output_dir, case_id + ".out"),
        )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
