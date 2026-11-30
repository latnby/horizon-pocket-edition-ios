#!/usr/bin/env python3
"""Does the game run with an older-format mod compiled into it?

`native-mods-check` says a mod applies to this source and compiles. This plays the game built with
it, for the desktop. First what the mod is for is tried (tools/older_mod_features.py): the thing
done, and what came of it measured or pictured; `--pictures DIR` keeps the pictures. Then a
player's first minutes: looking round, walking, jumping, hitting a block, the inventory, the chat,
the keys mods take for their own (each tapped, and whatever screen one opens closed again), the
pause menu, then leaving the world and opening it again from its save. The mod's hooks run on
every tick and frame of that.

It passes when the game answered throughout, never panicked, and the world opened both times;
with `--strict`, also only when no measured feature failed. What the pictures show is a person's
to judge, and how the mod is worked by touch is a phone's to show.

    python3 tools/older_mod_smoke.py --client target/fast/horizon-client --resources resources --mod zoom --xvfb --offscreen
"""
import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import older_mod_features  # noqa: E402
import test_friends as tf  # noqa: E402
import world_upgrade as wu  # noqa: E402

# The keys older mods bind by default, by the names the control socket takes.
MOD_KEYS = ['v', 'c', 'z', 'g', 'm', 'b', 'n', 'h', 'j', 'k', 'r', 'x', 'y', 'u', 'o', 'p', 'f6', 'f7', 'f8', 'f9']


def back_to_the_world(game):
    """Whatever screen a key opened is closed again: Escape, a few times at most."""
    for _ in range(4):
        screen = game('screen', check=False).get('screen')
        if screen == 'playing':
            return True
        game('key esc tap', check=False)
        time.sleep(0.4)
    return game('screen', check=False).get('screen') == 'playing'


def play(game, seconds):
    seen = []
    at = game('status')['player']['position']
    game('look 30 10')
    game('key w down')
    time.sleep(1.5)
    game('key space tap', check=False)
    time.sleep(1.0)
    game('key w up')
    game('look 0 80')
    game('mouse left down')
    time.sleep(0.8)
    game('mouse left up')
    game('mouse right down')
    time.sleep(0.3)
    # The click may have opened a screen (a container under the crosshair): the release is then
    # the screen's, and refused here.
    game('mouse right up', check=False)
    back_to_the_world(game)
    for key in ('e', 'esc'):
        game(f'key {key} tap', check=False)
        time.sleep(0.5)
    back_to_the_world(game)
    game('chat hello from the smoke test', check=False)
    time.sleep(0.5)
    back_to_the_world(game)
    for key in MOD_KEYS:
        answer = game(f'key {key} tap', check=False)
        time.sleep(0.3)
        screen = game('screen', check=False).get('screen')
        if screen not in (None, 'playing'):
            seen.append(f'{key}:{screen}')
        if not back_to_the_world(game):
            raise AssertionError(f'after the key {key} the game stayed on {screen}: {answer}')
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        status = game('status')
        assert status['player'] is not None, status
        time.sleep(1.0)
    moved = game('status')['player']['position']
    return {'from': at, 'to': moved, 'screens': seen}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--client', type=Path, required=True)
    parser.add_argument('--resources', type=Path, required=True)
    parser.add_argument('--mod', required=True)
    parser.add_argument('--seconds', type=int, default=15, help='how long the world is played after the keys')
    parser.add_argument('--pictures', type=Path, help='where the pictures of the features are kept')
    parser.add_argument('--strict', action='store_true', help='a measured feature that failed fails the run')
    parser.add_argument('--offscreen', action='store_true', help='run the game without a window')
    parser.add_argument('--xvfb', action='store_true', help='run the game under xvfb-run (headless Linux)')
    args = parser.parse_args()
    tf.Game.prefix = ['xvfb-run', '-a'] if args.xvfb else []
    tf.Game.extra = ['--offscreen'] if args.offscreen else []
    side = (args.client.resolve(), args.resources.resolve())
    report = {'mod': args.mod}
    # Short: Unix socket paths are limited to about 100 bytes.
    with tempfile.TemporaryDirectory(prefix='oms-', dir='/tmp') as directory:
        # A player past the tutorial: its hints would lie over the corner mods draw in.
        home = Path(directory) / 'g'
        home.mkdir(parents=True)
        (home / 'options.txt').write_text('tutorialStep:5\n', encoding='utf-8')
        game = wu.Game(side, home)
        log = ''
        try:
            pictures = (args.pictures or Path(directory) / 'pictures').resolve()
            older_mod_features.title(game, pictures, args.mod)
            wu.open_world(game)
            # What the mod is for first, in a game nothing has been pressed in: the keys tapped
            # in `play` switch things on that a feature's check would then find switched.
            report['features'] = older_mod_features.run(game, pictures, args.mod)
            back_to_the_world(game)
            report['first'] = play(game, args.seconds)
            wu.close_world(game)
            # The world as the game with the mod saved it opens again.
            wu.open_world(game)
            report['second'] = play(game, 3)
            wu.close_world(game)
            report['passed'] = True
        except BaseException as error:  # the log is wanted whatever stopped it
            report['passed'] = False
            report['error'] = f'{type(error).__name__}: {error}'[:600]
        finally:
            log = game.stop()
    lines = log.splitlines()
    panics = [line for line in lines if 'panicked at' in line or 'RUST_BACKTRACE' in line]
    report['panics'] = panics[:5]
    report['errors'] = [line[:240] for line in lines if '/ERROR]' in line or ' ERROR ' in line][:8]
    report['mentions'] = [line[:200] for line in lines if args.mod in line][:5]
    if panics:
        report['passed'] = False
    failed = [f for f in report.get('features', []) if f['ok'] is False]
    if args.strict and failed:
        report['passed'] = False
    print(json.dumps(report, indent=1))
    for feature in report.get('features', []):
        word = {True: 'works', False: 'DOES NOT', None: 'pictures'}[feature['ok']]
        print(f"{args.mod}: {word}: {feature['feature']} ({feature['detail']})")
    if not report['passed']:
        print('--- log tail ---')
        print('\n'.join(lines[-80:]))
        sys.exit(1)
    print(f'{args.mod}: the game ran with it: two worlds opened, played and saved, no panic')


if __name__ == '__main__':
    main()
