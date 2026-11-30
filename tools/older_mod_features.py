#!/usr/bin/env python3
"""What each older-format mod is for, tried: tools/older_mod_smoke.py plays the game with a mod
compiled in, and this does the thing the mod exists to do and looks at what came of it.

What to do comes from each mod's own description and source (its keys, its commands, where its
button is), not from a guess: a test that presses the wrong thing says nothing about the mod.

Two kinds of look. Where the mod changes the game itself, the result is measured through the
control socket (a block that is gone, where the player stands, what the chat answered, how far a
walk went). Where it draws, pictures are taken of the scene before and after (`screenshot`), their
difference is measured against the difference of two pictures of the same scene (the game's own
restlessness), and the pictures are kept for a person to look at: a number says that something
changed, not that it is right. A mod's own screen (`mod`) is not in a screenshot: the game says
that it opened, and no more.

Each check gives {"feature", "ok", "detail"}: ok True or False where it measured, None where only
pictures were taken. Nothing here fails the run by itself: the caller decides.
"""
import math
import time
from pathlib import Path

try:
    from PIL import Image, ImageChops, ImageStat
except ImportError:  # the pictures are still taken
    Image = None


class Probe:
    def __init__(self, game, out, mod):
        self.game = game
        self.out = Path(out)
        self.out.mkdir(parents=True, exist_ok=True)
        self.mod = mod
        self.results = []
        self.count = 0

    # --- the game ---------------------------------------------------------------------------
    def say(self, line):
        return self.game(line, check=False)

    def command(self, text):
        return self.say(f'command {text}')

    def position(self):
        return self.game('status')['player']['position']

    def screen(self):
        return self.say('screen').get('screen')

    def chat(self, n=12):
        return self.say(f'chat-log {n}').get('chat') or []

    def block(self, x, y, z):
        return self.say(f'getblock {x} {y} {z}').get('block')

    def tap(self, key, wait=0.4):
        self.say(f'key {key} tap')
        time.sleep(wait)

    def close_screens(self):
        for _ in range(5):
            if self.screen() == 'playing':
                return True
            self.say('key esc tap')
            time.sleep(0.4)
        self.say('resume')
        time.sleep(0.4)
        return self.screen() == 'playing'

    def shot(self, name):
        """A picture of the screen as it is now; None when the game gave none."""
        self.count += 1
        path = self.out / f'{self.mod}-{self.count:02d}-{name}.png'
        path.unlink(missing_ok=True)
        answer = self.say(f'screenshot {path}')
        for _ in range(100):
            if path.is_file() and path.stat().st_size > 0:
                time.sleep(0.2)
                return path
            time.sleep(0.2)
        self.note('picture', None, f'no picture {name}: {answer}')
        return None

    # --- the pictures -----------------------------------------------------------------------
    @staticmethod
    def differ(a, b, box=None):
        """How much two pictures differ, 0 to 255 (the mean of the channels' differences), over
        `box` (left, top, right, bottom as fractions of the picture) or all of it."""
        if Image is None or a is None or b is None:
            return None
        one, two = Image.open(a).convert('RGB'), Image.open(b).convert('RGB')
        if one.size != two.size:
            return 255.0
        if box:
            w, h = one.size
            area = (int(box[0] * w), int(box[1] * h), int(box[2] * w), int(box[3] * h))
            one, two = one.crop(area), two.crop(area)
        return sum(ImageStat.Stat(ImageChops.difference(one, two)).mean) / 3

    @staticmethod
    def brightness(a):
        if Image is None or a is None:
            return None
        return sum(ImageStat.Stat(Image.open(a).convert('RGB')).mean) / 3

    def changed(self, feature, before, after, again=None, box=None):
        """Whether `after` differs from `before` by clearly more than the scene differs from
        itself (`again`: a second picture of the scene as it was before)."""
        d = self.differ(before, after, box)
        noise = self.differ(before, again, box) if again else 0.0
        if d is None or noise is None:
            return self.note(feature, None, 'pictures taken, not compared')
        ok = d > max(3 * noise, 0.6)
        return self.note(feature, ok, f'changed by {d:.2f}, the scene by itself by {noise:.2f}')

    def same(self, feature, before, after, most=2.5):
        d = self.differ(before, after)
        if d is None:
            return self.note(feature, None, 'pictures taken, not compared')
        return self.note(feature, d < most, f'differs from before by {d:.2f}')

    def note(self, feature, ok, detail):
        self.results.append({'feature': feature, 'ok': ok, 'detail': str(detail)[:400]})
        return ok

    # --- the scene --------------------------------------------------------------------------
    def stage(self):
        """Day, clear, the player on flat ground looking south at a small wall of things worth
        looking at: gold, ores, glass, a chest. Where it stands (block coordinates)."""
        self.close_screens()
        # No command's answer in the chat (it would be in every picture), and a world that holds
        # still: the game rules by the names this version gives them.
        for line in ('gamerule send_command_feedback false', 'gamerule advance_time false',
                     'gamerule advance_weather false', 'gamerule spawn_mobs false',
                     'time set 6000', 'weather clear', 'kill @e[type=!minecraft:player]'):
            self.command(line)
        time.sleep(0.5)
        x, y, z = (math.floor(v) for v in self.position())
        self.at = (x, y, z)
        self.command(f'fill {x - 6} {y} {z - 6} {x + 6} {y + 6} {z + 12} minecraft:air')
        self.command(f'fill {x - 6} {y - 1} {z - 6} {x + 6} {y - 1} {z + 12} minecraft:stone')
        wall = ['gold_block', 'diamond_ore', 'iron_ore', 'glass', 'glass', 'glass', 'oak_planks']
        for i, name in enumerate(wall):
            for up in range(3):
                self.command(f'setblock {x - 3 + i} {y + up} {z + 6} minecraft:{name}')
        self.home()
        return self.at

    def home(self, yaw=0, pitch=0):
        """Back on the spot, no key held, looking the given way: the teleport carries the view,
        or it would bring back the one before it."""
        x, y, z = self.at
        self.say('release')
        self.command(f'tp @s {x + 0.5} {y} {z + 0.5} {yaw} {pitch}')
        time.sleep(0.4)
        self.say(f'look {yaw} {pitch}')
        time.sleep(0.5)

    def walk(self, seconds=1.5):
        """How far a walk forward of `seconds` goes."""
        a = self.position()
        self.say('key w down')
        time.sleep(seconds)
        self.say('key w up')
        time.sleep(0.3)
        b = self.position()
        return math.dist((a[0], a[2]), (b[0], b[2]))

    def said_since(self, before):
        now = self.chat(20)
        return [line for line in now if line not in before]

    def ask(self, text, wait=1.2):
        """What the chat says to a command, with the game's own answers to commands shown."""
        self.command('gamerule send_command_feedback true')
        time.sleep(0.2)
        before = self.chat(20)
        answer = self.command(text)
        time.sleep(wait)
        said = self.said_since(before)
        self.command('gamerule send_command_feedback false')
        return said, answer

    def options(self, page=''):
        """A picture of a page of the Options, which mods add their buttons and rows to."""
        self.close_screens()
        self.say(f'options {page}'.strip())
        time.sleep(1.2)
        path = self.shot(f'options-{page or "main"}')
        self.close_screens()
        return path

    # --- the features -----------------------------------------------------------------------
    def key_changes_the_picture(self, feature, key, hold=False, settle=1.5, night=False, release=True):
        if night:
            self.command('time set 18000')
            time.sleep(1.5)
        self.home()
        before = self.shot(f'{feature}-before')
        again = self.shot(f'{feature}-before2')
        if hold:
            self.say(f'key {key} down')
        else:
            self.tap(key)
        time.sleep(settle)
        after = self.shot(f'{feature}-after')
        ok = self.changed(feature, before, after, again)
        if hold:
            self.say(f'key {key} up')
        elif release:
            self.tap(key)
        time.sleep(settle)
        self.close_screens()
        if night:
            self.command('time set 6000')
        return ok, before, after

    def key_opens_a_screen(self, feature, key):
        self.home()
        self.tap(key, 0.8)
        screen = self.screen()
        self.shot(f'{feature}-{key}')
        opened = screen not in (None, 'playing')
        self.note(feature, opened, f'the key {key} left the game on {screen}')
        self.close_screens()
        return opened

    def command_answers(self, feature, text):
        said, answer = self.ask(text)
        unknown = any('nknown' in line or 'ncorrect' in line for line in said) or 'error' in answer
        self.note(feature, bool(said) and not unknown if said or unknown else None,
                  f'/{text}: {said or answer}')
        return said

    def pictures_of(self, feature, *names):
        for name in names:
            self.shot(f'{feature}-{name}')
        self.note(feature, None, 'pictures taken for a person to look at')


def zoom(p, key='v'):
    p.home()
    p.say(f'key {key} up')
    time.sleep(0.6)
    before = p.shot('zoom-before')
    again = p.shot('zoom-before2')
    p.say(f'key {key} down')
    time.sleep(0.8)
    held = p.shot('zoom-held')
    p.changed('the view zooms while the key is held', before, held, again)
    p.say(f'key {key} up')
    time.sleep(0.8)
    # Back as it was: far nearer the view before than the zoomed one was (the hand and the clouds
    # move a little between any two pictures).
    released = p.shot('zoom-released')
    zoomed, back = p.differ(before, held), p.differ(before, released)
    if zoomed is not None and back is not None:
        p.note('the view returns when the key is let go', back < zoomed * 0.15,
               f'zoomed differs from before by {zoomed:.2f}, released by {back:.2f}')
    # A quick tap is not tried here: the control socket's `tap` tells an older mod of the press
    # and not of the release (control.rs), which no keyboard or touch button does.


def fullbright(p, key='g'):
    """The key switches the brightness: whichever way it stands first, a press changes the
    night's picture clearly and a second press puts it back."""
    p.command('time set 18000')
    time.sleep(1.5)
    p.home()
    first = p.shot('night')
    p.tap(key)
    time.sleep(2.5)
    second = p.shot('night-after-key')
    p.tap(key)
    time.sleep(2.5)
    third = p.shot('night-key-again')
    a, b, c = p.brightness(first), p.brightness(second), p.brightness(third)
    if None not in (a, b, c):
        low, high = min(a, b), max(a, b)
        p.note(f'{key} switches the night between dark and bright', high > low * 1.25 + 1,
               f'brightness {a:.1f}, after the key {b:.1f}')
        p.note(f'{key} again puts it back', abs(c - a) < max(3.0, a * 0.15), f'brightness {a:.1f}, then {c:.1f}')
    p.command('time set 6000')


def freecam(p, key='f4'):
    p.home()
    stood = p.position()
    before = p.shot('freecam-before')
    again = p.shot('freecam-before2')
    p.tap(key, 0.8)
    p.say('key w down')
    time.sleep(1.5)
    p.say('key w up')
    time.sleep(0.4)
    after = p.shot('freecam-flown')
    now = p.position()
    p.note('the player stays where it is while the camera flies', math.dist(stood, now) < 0.3,
           f'stood at {stood}, now at {now}')
    p.changed('the camera moved', before, after, again)
    p.tap(key, 0.8)
    p.close_screens()


def toggle_sprint(p):
    """V switches sprinting on and off, C sneaking (the mod's own keys), and the corner says so."""
    p.command('gamemode survival')
    # Short walks: the wall of the scene is five blocks ahead.
    short = 0.8
    p.home()
    plain = p.walk(short)
    p.home()
    p.say('key ctrl down')
    held = p.walk(short)
    p.say('key ctrl up')
    p.home()
    p.tap('v', 0.6)
    p.shot('after-v')
    sprint = p.walk(short)
    p.tap('v', 0.6)
    p.home()
    p.tap('c', 0.8)
    p.shot('after-c')
    sneak = p.walk(short)
    p.tap('c', 0.6)
    p.home()
    after = p.walk(short)
    all_ = f'a walk goes {plain:.2f}, with the sprint key held {held:.2f}, after V {sprint:.2f}, after C {sneak:.2f}, with both off again {after:.2f}'
    p.note('V makes a walk a sprint', sprint > plain * 1.15, all_)
    p.note('C makes a walk a sneak', sneak < plain * 0.6, all_)
    p.note('with both switched off a walk is a walk again', abs(after - plain) < plain * 0.15, all_)
    p.command('gamemode creative')


def veinminer(p):
    x, y, z = p.at
    vein = [(x, y + up, z + 2) for up in range(3)] + [(x + 1, y + 1, z + 2)]

    def lay():
        for bx, by, bz in vein:
            p.command(f'setblock {bx} {by} {bz} minecraft:iron_ore')
        time.sleep(0.4)

    def left():
        return [b for b in vein if (p.block(*b) or '').endswith('iron_ore')]

    tries = {}
    for mode, sneak, hold in (('creative', False, 0.6), ('creative', True, 0.6), ('survival', False, 6.0), ('survival', True, 6.0)):
        p.command(f'gamemode {mode}')
        p.command('clear @s')
        p.command('give @s minecraft:diamond_pickaxe')
        p.say('hotbar 1')
        lay()
        p.home(0, 35)
        if sneak:
            p.say('key shift down')
        p.say('mouse left down')
        time.sleep(hold)
        p.say('mouse left up')
        if sneak:
            p.say('key shift up')
        time.sleep(1.0)
        tries[f'{mode}{" sneaking" if sneak else ""}'] = len(vein) - len(left())
        if not left():
            break
    p.command('gamemode creative')
    best = max(tries.values())
    p.note('breaking one ore takes the whole vein', best == len(vein), f'ores gone of {len(vein)}, by how it was mined: {tries}')
    p.command(f'fill {x - 1} {y} {z + 1} {x + 2} {y + 3} {z + 3} minecraft:air')


def replant(p):
    """Right Harvest: a right click on a grown crop harvests it and plants it again."""
    x, y, z = p.at
    p.command('gamemode survival')
    p.command('clear @s')
    # It sows from the inventory, with the hand empty: seeds above the hotbar.
    p.command('item replace entity @s inventory.0 with minecraft:wheat_seeds 4')
    p.say('hotbar 1')
    p.command(f'setblock {x} {y - 1} {z + 2} minecraft:farmland')
    p.command(f'setblock {x} {y} {z + 2} minecraft:wheat[age=7]')
    p.home(0, 45)
    p.say('mouse right click')
    time.sleep(1.2)
    said, _ = p.ask(f'execute if block {x} {y} {z + 2} minecraft:wheat[age=0]', 1.0)
    planted = any('passed' in line.lower() for line in said)
    p.note('a right click harvests a grown crop and plants it again', planted, f'the block afterwards: {said}')
    p.command(f'setblock {x} {y} {z + 2} minecraft:air')
    p.command(f'setblock {x} {y - 1} {z + 2} minecraft:stone')
    p.command('kill @e[type=minecraft:item]')
    p.command('gamemode creative')


def f8_server_finder(p):
    """Serverify: its server finder is a page of its own served on this device (Horizon's hooks
    have no screens). `/serverify web` opens it and the chat says where; so does its key, F8, on
    any screen, the chat saying so while playing (its key.rs). The command first: it runs the same
    page code without the key, so a key that does nothing is told apart from a page that won't
    start."""
    p.home()
    before = p.chat(20)
    p.command('serverify web')
    time.sleep(1.5)
    said = p.said_since(before)
    p.note('/serverify web opens the server finder', any('Serverify' in line for line in said),
           f'the chat said: {said}')
    p.home()
    before = p.chat(20)
    p.tap('f8', 1.5)
    said = p.said_since(before)
    p.note('F8 opens the server finder', any('Serverify' in line for line in said), f'the chat said: {said}')
    p.close_screens()


def fell(p):
    """Treefall: a tree's bottom log broken brings the trunk down."""
    x, y, z = p.at
    p.command('gamemode survival')
    p.command('clear @s')
    p.command('give @s minecraft:diamond_axe')
    p.say('hotbar 1')
    p.command(f'setblock {x} {y - 1} {z + 2} minecraft:dirt')
    for up in range(5):
        p.command(f'setblock {x} {y + up} {z + 2} minecraft:oak_log')
    p.command(f'fill {x - 1} {y + 4} {z + 1} {x + 1} {y + 5} {z + 3} minecraft:oak_leaves keep')
    p.home(0, 20)
    p.say('mouse left down')
    time.sleep(4.0)
    p.say('mouse left up')
    time.sleep(2.0)
    left = [up for up in range(5) if (p.block(x, y + up, z + 2) or '').endswith('oak_log')]
    p.note('breaking the bottom log fells the whole trunk', not left, f'logs left at heights {left} of 0..4')
    p.command(f'fill {x - 1} {y} {z + 1} {x + 1} {y + 6} {z + 3} minecraft:air')
    p.command(f'setblock {x} {y - 1} {z + 2} minecraft:stone')
    p.command('kill @e[type=minecraft:item]')
    p.command('gamemode creative')


def held_light(p):
    """Dynamic Lights: a torch in the hand lights the dark around the player."""
    x, y, z = p.at
    p.command(f'fill {x - 4} {y} {z - 4} {x + 4} {y + 4} {z + 4} minecraft:stone hollow')
    p.command(f'fill {x - 3} {y} {z - 3} {x + 3} {y + 3} {z + 3} minecraft:air')
    p.command('clear @s')
    p.home(0, 20)
    time.sleep(1.5)
    dark = p.shot('in-the-dark')
    p.command('give @s minecraft:torch')
    p.say('hotbar 1')
    time.sleep(2.0)
    lit = p.shot('torch-in-hand')
    a, b = p.brightness(dark), p.brightness(lit)
    if a is not None and b is not None:
        p.note('a torch in the hand lights the dark', b > a * 1.3 + 2, f'brightness {a:.1f} without, {b:.1f} with')
    p.command('clear @s')
    p.command(f'fill {x - 4} {y} {z - 4} {x + 4} {y + 4} {z + 4} minecraft:air')
    p.command(f'fill {x - 6} {y - 1} {z - 6} {x + 6} {y - 1} {z + 12} minecraft:stone')


def hud_pictures(p, feature, *setup):
    """What a mod draws over the world, pictured: after `setup`'s commands."""
    p.command('gamemode survival')
    for line in setup:
        p.command(line)
    p.home()
    time.sleep(1.0)
    p.pictures_of(feature, 'world')
    p.command('effect clear @s')
    p.command('clear @s')
    p.command('gamemode creative')


def bridging(p):
    """Bridging Mod (a catalog mod): a right click in the air, looking into a gap past the edge
    the player stands on, lays the held block in the gap. The gap is deeper than a hand reaches,
    so the plain game has nothing to lay a block against."""
    x, y, z = p.at
    p.command('gamemode survival')
    p.command('clear @s')
    p.command(f'fill {x - 1} {y - 8} {z + 1} {x + 1} {y - 1} {z + 3} minecraft:air')
    p.command('give @s minecraft:cobblestone 16')
    p.say('hotbar 1')
    p.home(0, 50)
    before = p.shot('the-gap')
    p.say('mouse right click')
    time.sleep(1.0)
    p.shot('after-the-click')
    cells = {f'{dx},{dz}': p.block(x + dx, y - 1, z + dz) for dx in (-1, 0, 1) for dz in (1, 2)}
    laid = [where for where, block in cells.items() if block and not block.endswith('air')]
    p.note('a right click in the air lays a block in the gap', bool(laid), f'the cells of the gap after it: {cells}')
    p.command(f'fill {x - 1} {y - 1} {z + 1} {x + 1} {y - 1} {z + 3} minecraft:stone')
    p.command('clear @s')
    p.command('gamemode creative')


def stuck(p):
    """/escape and /stuck are the same way out; the mod makes a player wait between two uses
    (30 seconds as it comes), so each is tried with that wait behind it."""
    x, y, z = p.at
    for i, word in enumerate(('escape', 'stuck')):
        if i:
            time.sleep(32)
        p.command(f'fill {x - 1} {y} {z - 1} {x + 1} {y + 2} {z + 1} minecraft:stone')
        p.command(f'fill {x} {y} {z} {x} {y + 1} {z} minecraft:air')
        p.home()
        before = p.position()
        said, answer = p.ask(word, 1.5)
        now = p.position()
        p.note(f'/{word} moves the player out', math.dist(before, now) > 0.9, f'from {before} to {now}; said {said or answer}')
        p.command(f'fill {x - 1} {y} {z - 1} {x + 1} {y + 2} {z + 1} minecraft:air')
    p.home()


def killc(p):
    p.command('gamemode survival')
    for word in ('killc', 'suicide'):
        p.home()
        before = p.chat(20)
        p.command(word)
        time.sleep(1.5)
        health = (p.say('status').get('player') or {}).get('health')
        screen = p.screen()
        died = screen == 'dead' or (health is not None and health <= 0)
        p.note(f'/{word} kills the player', died, f'screen {screen}, health {health}, said {p.said_since(before)}')
        p.say('respawn')
        time.sleep(2.0)
        p.close_screens()
    p.command('gamemode creative')


def motd(p):
    """The commands the mod's description gives: /motd alone is not one of them."""
    for text in ('motd create smoke Hello from the smoke test', 'motd reload', 'randommotd'):
        p.command_answers(f'/{text.split(" Hello")[0]} answers', text)


def fence_perch(p):
    """From a standstill before a fence: forward and jump, forward let go once over the fence.
    With the mod the player stands on it, a block up; without, the fence is too high to jump."""
    x, y, z = p.at
    p.command('gamemode survival')
    p.command(f'fill {x - 1} {y} {z + 1} {x + 1} {y} {z + 1} minecraft:oak_fence')
    p.home()
    time.sleep(0.5)
    p.say('key w down')
    p.say('key space down')
    top, over = y, False
    began = time.monotonic()
    while time.monotonic() - began < 2.5:
        at = p.position()
        top = max(top, at[1])
        if at[2] >= z + 1.15 and at[1] >= y + 0.9:
            over = True
            break
        time.sleep(0.02)
    p.say('key w up')
    p.say('key space up')
    time.sleep(1.2)
    now = p.position()
    p.shot('on-the-fence')
    on_it = abs(now[1] - (y + 1)) < 0.2 and z + 1.0 <= now[2] <= z + 2.0
    p.note('a jump from a standstill lands on the fence', on_it,
           f'feet at y {now[1]:.2f} z {now[2]:.2f} (the ground at y {y}, the fence at z {z + 1} to {z + 2}); highest {top:.2f}; got over it: {over}')
    p.command('gamemode creative')
    p.command(f'fill {x - 1} {y} {z + 1} {x + 1} {y} {z + 1} minecraft:air')
    p.home()


def frames(p):
    """Sneak and right-click a frame that holds something: the frame goes, the item stays. The
    mod reads the sneak from the world's own player, so the sneak is held a moment first."""
    x, y, z = p.at
    p.command(f'setblock {x} {y + 1} {z + 2} minecraft:stone')
    p.command(f'summon minecraft:item_frame {x} {y + 1} {z + 1} {{Facing:2b,Item:{{id:"minecraft:diamond",count:1}}}}')
    p.command('gamemode survival')
    p.command('clear @s')
    p.home()
    time.sleep(0.5)
    before = p.shot('frame')
    again = p.shot('frame2')

    def sneak_click():
        p.say('key shift down')
        time.sleep(1.0)
        p.say('mouse right click')
        time.sleep(0.5)
        p.say('key shift up')
        time.sleep(1.0)

    def marked():
        said, answer = p.ask('data get entity @e[type=minecraft:item_frame,limit=1,sort=nearest]', 1.0)
        text = ' '.join(said) or str(answer)
        return ('Invisible: 1b' in text, 'ItemRotation: 0b' in text or 'ItemRotation' not in text, text[-260:])

    sneak_click()
    after = p.shot('frame-hidden')
    p.changed('a sneak right click changes the frame in the picture', before, after, again, box=(0.3, 0.2, 0.7, 0.8))
    hidden, unturned, text = marked()
    p.note('a sneak right click hides the frame', hidden, f'the world says: {text}')
    p.note('and does not turn the item instead', unturned, f'the world says: {text}')
    sneak_click()
    hidden, _, text = marked()
    p.shot('frame-shown-again')
    p.note('a second one shows the frame again', not hidden, f'the world says: {text}')
    p.command('kill @e[type=minecraft:item_frame]')
    p.command('kill @e[type=minecraft:item]')
    p.command(f'setblock {x} {y + 1} {z + 2} minecraft:air')
    p.command('gamemode creative')


def sort_inventory(p, key='r'):
    """R with the inventory open sorts the rows above the hotbar (not the hotbar): things are
    laid in them out of order, with two part stacks of one kind to be made one."""
    p.command('gamemode survival')
    p.command('clear @s')
    laid = ((5, 'cobblestone 5'), (11, 'diamond 2'), (20, 'apple 3'), (2, 'stone 7'), (26, 'arrow 9'),
            (14, 'cobblestone 11'), (23, 'bread 1'))
    for slot, item in laid:
        p.command(f'item replace entity @s inventory.{slot} with minecraft:{item}')
    p.home()
    p.tap('e', 1.0)
    on = p.screen()
    before = p.shot('inventory')
    again = p.shot('inventory2')
    p.tap(key, 1.5)
    after = p.shot('inventory-sorted')
    p.changed(f'{key} in the inventory sorts it', before, after, again, box=(0.2, 0.2, 0.8, 0.95))
    p.note('the inventory was open for it', on == 'inventory', f'the screen was {on}')
    p.close_screens()
    p.command('clear @s')
    p.command('gamemode creative')


def maps(p, keys, wait=3.0):
    p.home()
    time.sleep(wait)
    p.pictures_of('the map in the corner of the world', 'world')
    for key in keys:
        p.key_opens_a_screen(f'the key {key} opens a screen', key)


def waypoints(p):
    """N makes a waypoint where the player stands (Enter saves it), M lists them, and in the world
    it shows its name and distance."""
    x, y, z = p.at
    p.home()
    before = p.shot('no-waypoint-yet')
    p.tap('n', 1.0)
    on = p.screen()
    p.note('N opens the new waypoint', on not in (None, 'playing'), f'the screen was {on}')
    p.tap('enter', 1.0)
    p.close_screens()
    # From six blocks back, the waypoint is ahead.
    p.command(f'tp @s {x + 0.5} {y} {z - 5.5} 0 0')
    time.sleep(1.0)
    p.say('look 0 0')
    time.sleep(0.8)
    there = p.shot('waypoint-ahead')
    p.note('the waypoint shows in the world (pictures)', None, f'against the place without one: differs by {p.differ(before, there)}')
    p.key_opens_a_screen('M opens the list', 'm')
    p.home()


def inventory_pictures(p, feature, give=()):
    p.command('gamemode survival')
    p.command('clear @s')
    for item in give:
        p.command(f'give @s {item}')
    p.home()
    p.shot(f'{feature}-world')
    p.tap('e', 0.8)
    p.shot(f'{feature}-inventory')
    p.note(feature, None, 'pictures taken for a person to look at')
    p.close_screens()
    p.command('gamemode creative')


def looked_at(p):
    """The box at the top names what the crosshair is on: the gold block, then a pig, and
    nothing while the sky is looked at."""
    x, y, z = p.at
    p.home(0, -80)
    sky = p.shot('looking-at-the-sky')
    p.command(f'tp @s {x + 0.5} {y} {z + 3.5} 0 0')
    time.sleep(0.6)
    p.say('look 0 0')
    time.sleep(0.8)
    block = p.shot('looking-at-gold')
    d = p.differ(sky, block, box=(0.3, 0.0, 0.7, 0.14))
    p.home()
    p.command(f'summon minecraft:pig {x + 0.5} {y} {z + 2.5} {{NoAI:1b}}')
    time.sleep(1.0)
    p.home(0, 30)
    pig = p.shot('looking-at-a-pig')
    e = p.differ(sky, pig, box=(0.3, 0.0, 0.7, 0.14))
    p.command('kill @e[type=minecraft:pig]')
    p.note('what is looked at is named at the top (pictures)', None,
           f'the top of the screen differs from the sky\'s by {d} on a block, {e} on a pig')


def light_overlay(p):
    p.key_changes_the_picture('F7 draws the light overlay', 'f7', night=True, settle=1.2)


def elytra(p):
    """A glide from high up, seen from behind. Nothing can hurt the player in it."""
    x, y, z = p.at
    p.command('gamemode survival')
    p.command('effect give @s minecraft:resistance 300 4 true')
    p.command('item replace entity @s armor.chest with minecraft:elytra')
    p.command(f'tp @s {x + 0.5} {y + 200} {z + 0.5} 0 10')
    time.sleep(0.8)
    # The jump key pressed while falling opens the wings: held a moment, as a finger holds it.
    p.say('key space down')
    time.sleep(0.2)
    p.say('key space up')
    time.sleep(1.5)
    p.tap('f5', 0.6)
    first = (p.say('status').get('player') or {}).get('position', [0, 0, 0])
    p.shot('gliding')
    p.shot('gliding-later')
    state = p.say('status').get('player') or {}
    last = state.get('position', [0, 0, 0])
    forward = math.dist((first[0], first[2]), (last[0], last[2]))
    p.note('the player glides for the pictures', forward > 3 and last[1] > y + 20,
           f'from {[round(v) for v in first]} to {[round(v) for v in last]} between the pictures, health {state.get("health")}; {sorted(state)}')
    p.note('trails behind the elytra (pictures)', None, 'pictures taken for a person to look at')
    p.tap('f5', 0.3)
    p.tap('f5', 0.3)
    p.command('gamemode creative')
    p.home()
    p.command('effect clear @s')
    p.command('item replace entity @s armor.chest with minecraft:air')


def eating(p):
    p.command('gamemode survival')
    p.command('clear @s')
    p.command('effect give @s minecraft:hunger 20 255 true')
    p.command('give @s minecraft:bread 8')
    p.say('hotbar 1')
    time.sleep(6.0)
    p.home()
    p.shot('bread-in-the-hand')
    p.say('mouse right down')
    # One bread takes a second and a half: the pictures one after another, as fast as they come.
    began = time.monotonic()
    times = []
    for i in range(6):
        p.shot(f'eating-{i + 1}')
        times.append(round(time.monotonic() - began, 2))
    p.say('mouse right up')
    p.note('when the pictures were taken, seconds into the eating', None, times)
    p.note('the food in the hand shows bitten frames', None, 'pictures taken for a person to look at')
    p.command('effect clear @s')
    p.command('gamemode creative')


def riding(p):
    p.command('gamemode survival')
    p.command('summon minecraft:horse ~ ~ ~ {Tame:1b,NoAI:1b}')
    time.sleep(0.5)
    p.command('ride @s mount @e[type=minecraft:horse,limit=1,sort=nearest]')
    time.sleep(1.0)
    p.pictures_of('hunger, the mount and experience show while riding', 'riding')
    p.command('ride @s dismount')
    p.command('kill @e[type=minecraft:horse]')
    p.command('gamemode creative')


def physics(p):
    """A block broken, a thing dropped and a pig killed, each pictured as it happens and a moment
    after; and the Options, where the mod's own settings button is."""
    x, y, z = p.at
    p.options()
    p.command(f'setblock {x} {y} {z + 2} minecraft:oak_planks')
    p.home(0, 30)
    p.shot('block')
    p.say('mouse left click')
    time.sleep(0.15)
    p.shot('block-broken')
    time.sleep(0.6)
    p.shot('block-broken-later')
    p.command('give @s minecraft:diamond 5')
    p.say('hotbar 1')
    p.home(0, 20)
    p.tap('q', 1.2)
    p.shot('item-dropped')
    p.command('kill @e[type=minecraft:item]')
    p.command(f'summon minecraft:pig {x + 0.5} {y} {z + 2.5} {{NoAI:1b}}')
    time.sleep(0.6)
    p.home(0, 20)
    p.shot('pig')
    p.command('kill @e[type=minecraft:pig]')
    for i, wait in enumerate((0.25, 0.5, 0.8)):
        time.sleep(wait)
        p.shot(f'pig-killed-{i + 1}')
    p.note('blocks crumble, items lie flat, a creature falls as a ragdoll', None, 'pictures taken for a person to look at')
    p.command('kill @e[type=minecraft:item]')
    p.command('clear @s')


def far_terrain(p):
    x, y, z = p.at
    p.command(f'tp @s {x + 0.5} {y + 70} {z + 0.5}')
    p.say('look 0 25')
    time.sleep(4.0)
    p.pictures_of('terrain past the render distance', 'from-above')
    p.command_answers('/dh answers', 'dh')
    p.home()


def chat_pictures(p):
    """A line of chat pictured as it comes in and when it has settled; the chat as it opens; and
    the Options, where the mod's settings button is."""
    p.options()
    p.home()
    p.say('chat first line of chat')
    time.sleep(1.5)
    p.say('chat second line of chat')
    p.shot('chat-arriving')
    time.sleep(1.2)
    p.shot('chat-arrived')
    p.tap('t', 0.05)
    p.shot('chat-opening')
    time.sleep(0.8)
    p.shot('chat-open')
    p.note('a chat line slides in and the input field rises', None, 'pictures taken for a person to look at')
    p.close_screens()


def menus(p):
    p.home()
    p.tap('esc', 0.8)
    p.pictures_of('the pause menu', 'pause')
    p.close_screens()


def options_pictures(p, *pages):
    for page in pages:
        p.options(page)
    p.note(f'the Options ({", ".join(page or "main" for page in pages)})', None, 'pictures taken for a person to look at')


def as_it_is(p):
    """The game without any mod, in the scenes the mods' pictures are taken in: what to hold a
    mod's pictures against, and what the measured checks say when nothing is there to do them."""
    p.pictures_of('the world', 'world')
    looked_at(p)
    inventory_pictures(p, 'the inventory', ['minecraft:enchanted_golden_apple', 'minecraft:diamond_sword', 'minecraft:shulker_box'])
    menus(p)
    options_pictures(p, '', 'packs')
    p.command('time set 18000')
    time.sleep(1.5)
    p.home()
    p.pictures_of('the night', 'night')
    p.command('time set 6000')
    p.home(20, 0)
    p.pictures_of('the glass wall', 'glass-wall')
    p.home()
    plain = p.walk()
    p.note('how far a plain walk goes', None, f'{plain:.2f}')
    fence_perch(p)
    frames(p)
    sort_inventory(p)
    eating(p)
    physics(p)
    chat_pictures(p)
    elytra(p)


FEATURES = {
    'none': [as_it_is],
    'classic_zoom': [zoom],
    # The Mods edition's Zoom: Z held.
    'zoom': [lambda p: zoom(p, 'z')],
    # The Mods edition's others.
    'rightharvest': [replant],
    'treefall': [fell],
    'dynamiclights': [held_light],
    'jade': [looked_at],
    'smartf3': [lambda p: p.key_changes_the_picture('F3 shows the debug screen', 'f3', settle=1.0)],
    'appleskin': [lambda p: hud_pictures(p, 'what food gives, beside the hunger bar',
                                         'effect give @s minecraft:hunger 10 255 true', 'give @s minecraft:cooked_beef 4')],
    'armor_status': [lambda p: hud_pictures(p, 'the armour worn, with its durability',
                                            'item replace entity @s armor.head with minecraft:diamond_helmet',
                                            'item replace entity @s armor.chest with minecraft:iron_chestplate')],
    'biomecompass': [lambda p: hud_pictures(p, 'the biome and the compass')],
    'coords_hud': [lambda p: hud_pictures(p, 'the coordinates')],
    'status_effect_hud': [lambda p: hud_pictures(p, 'the effects with their time',
                                                 'effect give @s minecraft:speed 60 1', 'effect give @s minecraft:night_vision 60 0')],
    'enchantmenthints': [lambda p: inventory_pictures(p, 'what an enchantment does',
                                                      ['minecraft:diamond_sword[enchantments={sharpness:3}]',
                                                       'minecraft:enchanted_book[stored_enchantments={mending:1}]'])],
    'fullbright_horizon': [fullbright],
    'fullbright_nofog': [fullbright,
                         lambda p: p.key_changes_the_picture('N takes the fog away', 'n', settle=1.5),
                         lambda p: p.command_answers('/fullbright answers', 'fullbright'),
                         lambda p: p.command_answers('/nofog answers', 'nofog')],
    'fair_freecam': [freecam],
    'toggle_sprint': [toggle_sprint],
    'veinminer': [veinminer],
    'stuck': [stuck],
    'killc': [killc],
    'rmotd': [motd],
    'fence_perch': [fence_perch],
    'invisible_frames': [frames],
    'inventory_profiles': [sort_inventory],
    'light_overlay': [light_overlay],
    'waypoints': [waypoints],
    'waymap': [lambda p: maps(p, ['m', 'n', 'b'])],
    'atlas': [lambda p: maps(p, ['m', 'u', 'y'], wait=6.0), lambda p: p.command_answers('/atlas help answers', 'atlas help')],
    # m: the world map; b: a new waypoint; i: the minimap zooms in (no screen).
    'ayynoxs_map_pack': [lambda p: maps(p, ['m', 'b']), lambda p: p.key_changes_the_picture('the key i zooms the minimap in', 'i')],
    'jei': [lambda p: inventory_pictures(p, 'the item list beside the inventory', ['minecraft:iron_ingot 3'])],
    'rarity_borders': [lambda p: inventory_pictures(
        p, 'borders by rarity', ['minecraft:enchanted_golden_apple', 'minecraft:nether_star', 'minecraft:golden_apple', 'minecraft:stone'])],
    'shulker_peek': [lambda p: inventory_pictures(p, 'a shulker box in the inventory (its tooltip needs a pointer)', ['minecraft:shulker_box'])],
    'held_item_info': [lambda p: inventory_pictures(p, 'the held item is described above the hotbar', ['minecraft:diamond_sword'])],
    'lookat': [looked_at],
    'mod_menu': [lambda p: options_pictures(p, '')],
    'resourcify': [lambda p: options_pictures(p, 'packs')],
    'serverify': [lambda p: f8_server_finder(p), menus],
    'connected_textures': [lambda p: (p.home(20, 0), p.pictures_of('glass joins its neighbours', 'glass-wall'))],
    'distant_horizons': [far_terrain],
    'elytratrails': [elytra],
    'eatinganimation': [eating],
    'rider_hud': [riding],
    'horizon_physics': [physics],
    'chat_animation': [chat_pictures],
    # Catalog mods (the newer format), compiled in as the app has them (catalog-mods-play.yml).
    'veinsweep': [veinminer],
    'bridgingmod': [bridging],
    'durability': [lambda p: inventory_pictures(p, 'durability shown', ['minecraft:diamond_sword', 'minecraft:iron_pickaxe{Damage:100}', 'minecraft:iron_pickaxe[damage=100]'])],
    'appleskin_hzn': [lambda p: (p.command('effect give @s minecraft:hunger 12 255 true'), time.sleep(8),
                                 inventory_pictures(p, 'what food gives, on the hunger bar', ['minecraft:cooked_beef 8']))],
    'itemtooltip': [lambda p: inventory_pictures(p, 'item tooltips', ['minecraft:diamond_sword', 'minecraft:shulker_box'])],
}


def title(game, out, mod):
    """A picture of the title screen, where some mods put a button or a first-start page."""
    probe = Probe(game, out, mod)
    time.sleep(2.0)
    return probe.shot('title')


def run(game, out, mod):
    """Tries `mod`'s features in the open world of `game`; the checks, and the pictures in `out`."""
    probe = Probe(game, out, mod)
    probe.count = 1  # after the title's picture
    try:
        probe.stage()
        probe.shot('scene')
        for check in FEATURES.get(mod, []):
            try:
                check(probe)
            except Exception as error:  # one check's trouble is not the next one's
                probe.note(getattr(check, '__name__', 'check'), False, f'{type(error).__name__}: {error}')
            probe.say('release')
            probe.close_screens()
            probe.command('gamemode creative')
        # Every mod is in the Options' list of mods, with its settings.
        probe.options('mods')
        probe.note('the mod is listed in Options > Mods (picture)', None, 'picture taken for a person to look at')
        probe.home()
    except Exception as error:
        probe.note('the scene', False, f'{type(error).__name__}: {error}')
    return probe.results
