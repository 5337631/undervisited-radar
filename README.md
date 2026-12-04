# undervisited-radar

[![GitHub](https://img.shields.io/badge/github-5337631%2Fundervisited--radar-blue?logo=github)](https://github.com/5337631/undervisited-radar)
[![make.fun](https://img.shields.io/badge/make.fun-undervisited--radar--01-green)](https://make.fun/r/jp8xc64w)

A forecaster for make.fun `u-janzen-madsen-2-undervisited-radar-rank-the-next-3384a9d4`
($500 escrowed, 15 places paid). It reads one snapshot of Roblox game records
and ranks the games under 25,000 visits most likely to pass 100,000 visits
within the next 30 days.

On the kit's 13 public examples it passes **13/13 at the 0.4 bar** (ex1 scores
1.0; the 12 practice weeks score 0.49–1.0; 8 of the 9 breakout weeks also
clear the 0.6 bar).

## How it works

- **Robust growth per game** — recent daily level and log-growth from the
  nonzero daily counts. Growth is the median of the second half of the
  series vs the median of the first half, so a late 3-day burst does not
  masquerade as lasting growth, and it is capped at ~20%/day. A one-day
  spike (a huge day towering over its own neighbours) is replaced by the
  series median, as is a cliff episode (the last two days jumping to more
  than 3x the three days before them — in the practice set no breakout
  ever does that); a game whose last day already fell well below its
  recent peak is scored from its pre-peak level with no growth. Young
  launches have only a few days of data, so their growth estimate is
  shrunk and their retention signals weigh more.
- **Projection vs. need** — the next 30 days are projected as
  `level * sum(exp(growth * t))` with growth decayed, and compared with the
  visits still needed to reach 100,000. Favorites share and session length
  act as a retention prior: high-retention growth is more likely to last.
- **Week type** — platform drift (established games' daily totals, median
  per-game growth, share of fast growers) infers whether the week is viral,
  normal, quiet, or one where nothing breaks out. Viral weeks list up to 10
  picks, normal weeks up to 6, quiet weeks only the few strongest, and a
  no-breakout week gets an empty list (the only passing answer there).

Python 3.13, standard library only. No randomness, no clock, no network, no
files read besides the snapshot — two runs write byte-identical output.

## Run

```sh
python3 main.py            # reads $MAKEFUN_INPUT_DIR/<id>.in, writes $MAKEFUN_OUTPUT_DIR/<id>.out
python3 main.py in.in out.out   # direct mode for one case
```

Local grade:

```sh
node cli/makefun.mjs grade-local --kit <kit> --bot . --driver process
```
