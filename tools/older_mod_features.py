#!/usr/bin/env python3
"""What each older-format mod is for, tried: tools/older_mod_smoke.py plays the game with a mod
compiled in, and this does the thing the mod exists to do and looks at what came of it.

Two kinds of look. Where the mod changes the game itself, the result is measured through the
control socket (a block that is gone, where the player stands, what the chat answered, how far a
walk went). Where it draws, pictures are taken of the scene before and after (`screenshot`), their
difference is measured against the difference of two pictures of the same scene (the game's own
restlessness), and the pictures are kept for a person to look at: a number says that something
changed, not that it is right.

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
        for _ in range(4):
            if self.screen() == 'playing':
                return True
            self.say('key esc tap')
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
        x, y, z = self.at
        self.say('key w up')
        self.command(f'tp @s {x + 0.5} {y} {z + 0.5}')
        self.say(f'look {yaw} {pitch}')
        time.sleep(0.6)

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
        before = self.chat(20)
        answer = self.command(text)
        time.sleep(1.2)
        said = self.said_since(before)
        unknown = any('nknown' in line or 'ncorrect' in line for line in said) or 'error' in answer
        self.note(feature, bool(said) and not unknown if said or unknown else None,
                  f'/{text}: {said or answer}')
        return said

    def pictures_of(self, feature, *names):
        for name in names:
            self.shot(f'{feature}-{name}')
        self.note(feature, None, 'pictures taken for a person to look at')


def zoom(p, key='v'):
    ok, before, after = p.key_changes_the_picture('zoom while the key is held', key, hold=True, settle=0.8)
    back = p.shot('zoom-released')
    d = p.differ(before, back)
    if d is not None:
        p.note('the view returns when the key is let go', d < 2.5, f'differs from before by {d:.2f}')


def fullbright(p, key='g'):
    p.command('time set 18000')
    time.sleep(1.5)
    p.home()
    dark = p.shot('night')
    p.tap(key)
    time.sleep(2.5)
    lit = p.shot('night-after-key')
    a, b = p.brightness(dark), p.brightness(lit)
    if a is not None and b is not None:
        p.note(f'the night is brighter after {key}', b > a * 1.25 + 1, f'brightness {a:.1f} to {b:.1f}')
    p.tap(key)
    time.sleep(2.5)
    off = p.shot('night-key-again')
    c = p.brightness(off)
    if a is not None and c is not None:
        p.note(f'{key} again puts the night back', abs(c - a) < max(3.0, a * 0.15), f'brightness {a:.1f}, then {c:.1f}')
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
    p.home()
    plain = p.walk()
    found = {}
    for key in ('c', 'v'):
        p.home()
        p.tap(key)
        found[key] = p.walk()
        p.shot(f'toggled-{key}')
        p.tap(key)
    p.home()
    fast = [k for k, d in found.items() if d > plain * 1.2]
    slow = [k for k, d in found.items() if d < plain * 0.6]
    p.note('a toggle key makes a walk a sprint', bool(fast), f'a walk goes {plain:.2f}; after each key: {found}')
    p.note('a toggle key makes a walk a sneak', bool(slow), f'a walk goes {plain:.2f}; after each key: {found}')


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


def stuck(p):
    x, y, z = p.at
    p.command(f'fill {x - 1} {y} {z - 1} {x + 1} {y + 2} {z + 1} minecraft:stone')
    p.command(f'fill {x} {y} {z} {x} {y + 1} {z} minecraft:air')
    p.home()
    before = p.position()
    for word in ('stuck', 'escape'):
        p.command_answers(f'/{word} answers', word)
        time.sleep(1.5)
        now = p.position()
        p.note(f'/{word} moves the player out', math.dist(before, now) > 0.9, f'from {before} to {now}')
        p.home()
    p.command(f'fill {x - 1} {y} {z - 1} {x + 1} {y + 2} {z + 1} minecraft:air')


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


def fence_perch(p):
    x, y, z = p.at
    p.command('gamemode survival')
    p.command(f'setblock {x} {y} {z + 1} minecraft:oak_fence')
    p.home()
    p.say('key w down')
    p.say('key space down')
    time.sleep(1.2)
    p.say('key space up')
    p.say('key w up')
    time.sleep(0.8)
    now = p.position()
    p.shot('on-the-fence')
    p.note('a jump from a standstill lands on the fence', now[1] >= y + 1.4, f'feet at y {now[1]:.2f}, the ground at {y}')
    p.command('gamemode creative')
    p.command(f'setblock {x} {y} {z + 1} minecraft:air')


def frames(p):
    x, y, z = p.at
    p.command(f'setblock {x} {y + 1} {z + 2} minecraft:stone')
    p.command(f'summon minecraft:item_frame {x} {y + 1} {z + 1} {{Facing:2b,Item:{{id:"minecraft:diamond",count:1}}}}')
    p.home()
    before = p.shot('frame')
    again = p.shot('frame2')
    p.say('key shift down')
    p.say('mouse right click')
    p.say('key shift up')
    time.sleep(1.0)
    after = p.shot('frame-hidden')
    p.changed('a sneak right click hides the frame', before, after, again, box=(0.3, 0.2, 0.7, 0.8))
    p.command('kill @e[type=minecraft:item_frame]')
    p.command(f'setblock {x} {y + 1} {z + 2} minecraft:air')


def sort_inventory(p, key='r'):
    p.command('gamemode survival')
    p.command('clear @s')
    for item in ('cobblestone 5', 'diamond 2', 'apple 3', 'stone 7', 'arrow 9', 'bread 1', 'cobblestone 11'):
        p.command(f'give @s minecraft:{item}')
    p.home()
    p.tap('e', 0.8)
    before = p.shot('inventory')
    again = p.shot('inventory2')
    p.tap(key, 0.8)
    after = p.shot('inventory-sorted')
    p.changed(f'{key} in the inventory sorts it', before, after, again, box=(0.2, 0.2, 0.8, 0.95))
    p.close_screens()
    p.command('gamemode creative')


def maps(p, keys):
    p.home()
    p.pictures_of('the map in the corner of the world', 'world')
    for key in keys:
        p.key_opens_a_screen(f'the key {key} opens a screen', key)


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
    p.home(0, 0)
    p.say('look 0 -80')
    time.sleep(0.8)
    sky = p.shot('looking-at-the-sky')
    p.home(0, 5)
    block = p.shot('looking-at-gold')
    d = p.differ(sky, block, box=(0.3, 0.0, 0.7, 0.2))
    p.note('what is looked at is named at the top (pictures)', None, f'top of the screen differs by {d}')


def light_overlay(p):
    p.key_changes_the_picture('F7 draws the light overlay', 'f7', night=True, settle=1.2)


def elytra(p):
    x, y, z = p.at
    p.command('item replace entity @s armor.chest with minecraft:elytra')
    p.command('gamemode survival')
    p.command(f'tp @s {x + 0.5} {y + 60} {z + 0.5}')
    time.sleep(0.6)
    p.say('key space tap')
    time.sleep(0.3)
    p.say('key space tap')
    time.sleep(0.6)
    p.tap('f5', 0.5)
    p.pictures_of('trails behind the elytra', 'gliding')
    p.tap('f5', 0.3)
    p.tap('f5', 0.3)
    p.command('gamemode creative')
    p.home()


def eating(p):
    p.command('gamemode survival')
    p.command('clear @s')
    p.command('effect give @s minecraft:hunger 20 255 true')
    p.command('give @s minecraft:bread 8')
    p.say('hotbar 1')
    time.sleep(6.0)
    p.home()
    p.say('mouse right down')
    time.sleep(0.5)
    p.shot('eating-start')
    time.sleep(0.6)
    p.shot('eating-middle')
    time.sleep(0.6)
    p.say('mouse right up')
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
    p.command('summon minecraft:pig ~ ~ ~2 {NoAI:1b}')
    time.sleep(0.5)
    p.home(0, 20)
    p.shot('pig')
    p.command('kill @e[type=minecraft:pig]')
    time.sleep(0.4)
    p.pictures_of('a creature falls as a ragdoll', 'pig-killed')


def far_terrain(p):
    x, y, z = p.at
    p.command(f'tp @s {x + 0.5} {y + 70} {z + 0.5}')
    p.say('look 0 25')
    time.sleep(4.0)
    p.pictures_of('terrain past the render distance', 'from-above')
    p.command_answers('/dh answers', 'dh')
    p.home()


def chat_pictures(p):
    p.home()
    p.say('chat one line of chat')
    time.sleep(0.15)
    p.shot('chat-arriving')
    time.sleep(1.0)
    p.pictures_of('a chat line animates in', 'chat-arrived')
    p.close_screens()


def menus(p):
    p.home()
    p.tap('esc', 0.8)
    p.pictures_of('the pause menu', 'pause')
    p.close_screens()


def as_it_is(p):
    """The game without any mod, in the scenes the mods' pictures are taken in: what to hold a
    mod's pictures against."""
    p.pictures_of('the world', 'world')
    looked_at(p)
    inventory_pictures(p, 'the inventory', ['minecraft:enchanted_golden_apple', 'minecraft:diamond_sword', 'minecraft:shulker_box'])
    menus(p)
    p.command('time set 18000')
    time.sleep(1.5)
    p.home()
    p.pictures_of('the night', 'night')
    p.command('time set 6000')
    p.home(20, 0)
    p.pictures_of('the glass wall', 'glass-wall')
    plain = p.walk()
    p.note('how far a plain walk goes', None, f'{plain:.2f}')


FEATURES = {
    'none': [as_it_is],
    'classic_zoom': [zoom],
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
    'rmotd': [lambda p: p.command_answers('/motd answers', 'motd'),
              lambda p: p.command_answers('/randommotd answers', 'randommotd')],
    'fence_perch': [fence_perch],
    'invisible_frames': [frames],
    'inventory_profiles': [sort_inventory],
    'light_overlay': [light_overlay],
    'waypoints': [lambda p: maps(p, ['n', 'm'])],
    'waymap': [lambda p: maps(p, ['m', 'n', 'b'])],
    'atlas': [lambda p: maps(p, ['m', 'b', 'h']), lambda p: p.command_answers('/atlas answers', 'atlas')],
    'ayynoxs_map_pack': [lambda p: maps(p, ['m', 'b', 'i'])],
    'jei': [lambda p: inventory_pictures(p, 'the item list beside the inventory', ['minecraft:iron_ingot 3'])],
    'rarity_borders': [lambda p: inventory_pictures(
        p, 'borders by rarity', ['minecraft:enchanted_golden_apple', 'minecraft:nether_star', 'minecraft:golden_apple', 'minecraft:stone'])],
    'shulker_peek': [lambda p: inventory_pictures(p, 'a shulker box in the inventory (its tooltip needs a pointer)', ['minecraft:shulker_box'])],
    'held_item_info': [lambda p: inventory_pictures(p, 'the held item is described above the hotbar', ['minecraft:diamond_sword'])],
    'lookat': [looked_at],
    'mod_menu': [menus, lambda p: p.command_answers('/mods answers', 'mods')],
    'resourcify': [menus],
    'serverify': [lambda p: p.key_opens_a_screen('F8 opens the server finder', 'f8'), menus],
    'connected_textures': [lambda p: (p.home(20, 0), p.pictures_of('glass joins its neighbours', 'glass-wall'))],
    'distant_horizons': [far_terrain],
    'elytratrails': [elytra],
    'eatinganimation': [eating],
    'rider_hud': [riding],
    'horizon_physics': [physics],
    'chat_animation': [chat_pictures],
}


def run(game, out, mod):
    """Tries `mod`'s features in the open world of `game`; the checks, and the pictures in `out`."""
    probe = Probe(game, out, mod)
    try:
        probe.stage()
        probe.shot('scene')
        for check in FEATURES.get(mod, []):
            try:
                check(probe)
            except Exception as error:  # one check's trouble is not the next one's
                probe.note(getattr(check, '__name__', 'check'), False, f'{type(error).__name__}: {error}')
            probe.close_screens()
            probe.command('gamemode creative')
        probe.home()
    except Exception as error:
        probe.note('the scene', False, f'{type(error).__name__}: {error}')
    return probe.results
