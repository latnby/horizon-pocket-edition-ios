#!/usr/bin/env python3
"""Is one build of the game slower than another? The same play, timed, turn and turn about.

The mod builder may only compile the game's own crate another way (with the compiler's incremental
state) if the game it makes runs no slower. This plays each program the same way several times,
one after the other on the same machine, and prints what each took:

  - `load`: seconds from asking for a world (a fixed seed, real terrain) until every chunk in
    view is made and drawn at the given render distance: the world's making and meshing;
  - `fly`: the frame times of a straight flight over new land, and the world's tick time during
    it, as the game's own benchmark gives them (`fly` of the control socket);
  - `still`: the frame times standing still afterwards (`bench`).

A software GPU draws the picture in both, so the picture's own cost is the same and only the
game's work differs. A shared machine is noisy: the runs alternate, and the medians are compared.

    python3 tools/game_speed.py --resources R --xvfb --offscreen --rounds 4 name=PROGRAM name=PROGRAM
"""
import argparse
import json
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_friends as tf  # noqa: E402

SEED = 20261129
DISTANCE = 8


class Game:
    def __init__(self, client, resources, home, prefix, extra):
        home.mkdir(parents=True)
        (home / 'options.txt').write_text('tutorialStep:5\n', encoding='utf-8')
        self.endpoint = home / 'c.sock'
        self.log = (home / 'client.log').open('w+')
        self.process = subprocess.Popen(prefix + [
            str(client), '--resources', str(resources), '--render-distance', str(DISTANCE),
            '--control-socket', str(self.endpoint), '--timeout-seconds', '900',
        ] + extra, cwd=home,
            env={**tf.game_environment({**tf.os.environ}, home), 'HORIZON_HOME': str(home)},
            stdout=self.log, stderr=subprocess.STDOUT)
        tf.wait_for(self.endpoint, 'screen', lambda v: v['screen'] == 'title', 180, 'the title')

    def __call__(self, line, check=True):
        return tf.command(self.endpoint, line, check)

    def wait(self, line, predicate, timeout, what):
        return tf.wait_for(self.endpoint, line, predicate, timeout, what)

    def stop(self):
        try:
            self('quit', check=False)
            self.process.wait(timeout=30)
        except Exception:
            self.process.kill()
        self.log.seek(0)
        return self.log.read()


def numbers(reply):
    """The numbers of a benchmark's reply, by name, whatever shape it has."""
    found = {}

    def walk(value, name):
        if isinstance(value, bool):
            return
        if isinstance(value, (int, float)):
            found[name] = float(value)
        elif isinstance(value, dict):
            for key, inner in value.items():
                walk(inner, f'{name}.{key}' if name else key)

    walk(reply, '')
    return found


def play(client, resources, prefix, extra):
    with tempfile.TemporaryDirectory(prefix='gs-', dir='/tmp') as directory:
        game = Game(client, resources, Path(directory) / 'g', prefix, extra)
        try:
            began = time.monotonic()
            game(f'open speed {SEED} creative')
            status = game.wait('status', lambda v: v['player'] is not None and v['pending_chunks'] == 0, 600, 'the world')
            took = {'load': time.monotonic() - began}
            x, y, z = status['player']['position']
            game('command gamerule advance_time false', check=False)
            game('command time set 6000', check=False)
            time.sleep(2.0)
            flight = game(f'fly {x} {y + 40} {z} {x + 240} {y + 40} {z} 30 15')
            took.update({f'fly.{k}': v for k, v in numbers(flight).items()})
            game.wait('status', lambda v: v['pending_chunks'] == 0, 600, 'the land flown over')
            still = game('bench 10')
            took.update({f'still.{k}': v for k, v in numbers(still).items()})
            return took
        finally:
            log = game.stop()
            if 'panicked at' in log:
                print(log[-3000:])


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--resources', type=Path, required=True)
    parser.add_argument('--rounds', type=int, default=3)
    parser.add_argument('--offscreen', action='store_true')
    parser.add_argument('--xvfb', action='store_true')
    parser.add_argument('programs', nargs='+', help='name=PROGRAM')
    args = parser.parse_args()
    prefix = ['xvfb-run', '-a'] if args.xvfb else []
    extra = ['--offscreen'] if args.offscreen else []
    programs = [p.split('=', 1) for p in args.programs]
    runs = {name: [] for name, _ in programs}
    for turn in range(args.rounds):
        # Each round in another order: what warms up, or tires, is not always the same one's.
        order = programs if turn % 2 == 0 else programs[::-1]
        for name, program in order:
            took = play(Path(program).resolve(), args.resources.resolve(), prefix, extra)
            runs[name].append(took)
            print(f'round {turn + 1} {name}: ' + json.dumps({k: round(v, 3) for k, v in took.items()}), flush=True)
    names = sorted(set().union(*(run.keys() for all_ in runs.values() for run in all_)))
    first = programs[0][0]
    print(f'\nmedians of {args.rounds} rounds (and each against {first}):')
    for key in names:
        row = []
        base = None
        for name, _ in programs:
            values = [run[key] for run in runs[name] if key in run]
            if not values:
                continue
            median = statistics.median(values)
            spread = (max(values) - min(values))
            base = median if base is None else base
            against = f' ({(median / base - 1) * 100:+.1f}%)' if base and name != first else ''
            row.append(f'{name} {median:.3f} (spread {spread:.3f}){against}')
        print(f'  {key}: ' + '; '.join(row))


if __name__ == '__main__':
    main()
