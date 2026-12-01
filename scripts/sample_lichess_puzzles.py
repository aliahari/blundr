"""Sample the Lichess puzzle database into a small CC0 test fixture.

The sample is the oracle for the tactic theme rules' precision (Phase 3).

Usage:
    uv run python -I scripts/sample_lichess_puzzles.py ~/Downloads/lichess_db_puzzle.csv.zst \
        --seed 1 --out tests/fixtures/lichess_puzzles_sample.csv

Never fetches anything: the user downloads lichess_db_puzzle.csv.zst from
https://database.lichess.org/#puzzles (CC0). It is decompressed by streaming through the
`zstd` CLI, so no Python dependency is needed.

Sampling: one seeded pass with a reservoir of PER_KEY rows per theme key. A puzzle carrying
several mapped themes is a candidate in each key's reservoir (counted toward each); the
output is the union, de-duplicated, in file order. A further reservoir of NEGATIVES rows
carries none of the mapped Lichess themes. Output columns: PuzzleId,FEN,Moves,Rating,Themes,
with Lichess's own values (Themes keeps Lichess's names).
"""

import argparse
import csv
import random
import shutil
import subprocess
import sys
from pathlib import Path

PER_KEY = 150
NEGATIVES = 300
ZSTD = shutil.which("zstd") or "zstd"  # the zstd CLI must be on PATH

# Lichess theme name -> Blundr tactic key.
THEME_MAP = {
    "hangingPiece": "hanging_piece",
    "fork": "fork",
    "pin": "pin",
    "skewer": "skewer",
    "discoveredAttack": "discovered_attack",
    "doubleCheck": "double_check",
    "backRankMate": "back_rank_mate",
    "mateIn1": "mate",
    "mateIn2": "mate",
    "mateIn3": "mate",
    "mateIn4": "mate",
    "mateIn5": "mate",
    "promotion": "promotion",
    "trappedPiece": "trapped_piece",
    "capturingDefender": "removing_defender",
    "deflection": "deflection",
    "attraction": "attraction",
    "clearance": "clearance",
    "interference": "interference",
    "intermezzo": "intermezzo",
    "xRayAttack": "x_ray_attack",
    "quietMove": "quiet_move",
}
KEYS = sorted(set(THEME_MAP.values()))
OUT_COLUMNS = ["PuzzleId", "FEN", "Moves", "Rating", "Themes"]


def _reservoir_add(res: list, seen: int, item, size: int, rng: random.Random) -> None:
    """Algorithm R; `seen` counts items offered before this one."""
    if len(res) < size:
        res.append(item)
    else:
        j = rng.randint(0, seen)
        if j < size:
            res[j] = item


def sample(lines, seed: int):
    rng = random.Random(seed)
    reservoirs: dict[str, list] = {k: [] for k in KEYS}
    seen = dict.fromkeys(KEYS, 0)
    negatives: list = []
    neg_seen = 0
    reader = csv.DictReader(lines)
    for n, row in enumerate(reader):
        themes = row["Themes"].split()
        keys = {THEME_MAP[t] for t in themes if t in THEME_MAP}
        item = (n, [row[c] for c in OUT_COLUMNS])
        if keys:
            for k in sorted(keys):
                _reservoir_add(reservoirs[k], seen[k], item, PER_KEY, rng)
                seen[k] += 1
        else:
            _reservoir_add(negatives, neg_seen, item, NEGATIVES, rng)
            neg_seen += 1
    return reservoirs, negatives


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("zst", type=Path, help="path to lichess_db_puzzle.csv.zst")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    proc = subprocess.Popen(
        [ZSTD, "-dc", str(args.zst)], stdout=subprocess.PIPE, text=True, encoding="utf-8"
    )
    assert proc.stdout is not None
    reservoirs, negatives = sample(proc.stdout, args.seed)
    proc.stdout.close()
    if proc.wait() != 0:
        print("zstd failed", file=sys.stderr)
        return 1

    rows: dict[int, list] = {}
    for res in (*reservoirs.values(), negatives):
        for n, row in res:
            rows[n] = row

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", newline="", encoding="utf-8") as f:
        f.write("# Source: database.lichess.org/#puzzles, licence CC0\n")
        f.write("# Sampled: 2026-11-30\n")
        f.write(f"# Seed: {args.seed}\n")
        f.write("# Script: scripts/sample_lichess_puzzles.py "
                f"(up to {PER_KEY} per theme key, {NEGATIVES} negatives)\n")
        w = csv.writer(f, lineterminator="\n")
        w.writerow(OUT_COLUMNS)
        for n in sorted(rows):
            w.writerow(rows[n])

    for k in KEYS:
        print(f"{k}: {len(reservoirs[k])}")
    print(f"negatives: {len(negatives)}")
    print(f"total rows: {len(rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
