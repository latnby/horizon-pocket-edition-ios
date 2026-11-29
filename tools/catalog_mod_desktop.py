#!/usr/bin/env python3
"""The desktop game with catalog mods compiled into it, the way the iOS app has them.

On iOS a catalog mod is compiled into the program (tools/ios_native_sdk.py `add`) and handed to
the engine as a built-in entry. The desktop game takes built-in entries on the same call
(`horizon_mod_host::main_with`), so the mods `add` has just unpacked can be given to it too: the
same mod code, the same loading, on a machine where the game can be played by a test.

Run after `ios_native_sdk.py add`: it reads what that wrote for the iOS program and writes the
same for crates/horizon-game. For a test's checkout only: nothing here is for a build anyone gets.

    python3 tools/catalog_mod_desktop.py
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
IOS = ROOT / 'crates' / 'horizon-ios-game'
GAME = ROOT / 'crates' / 'horizon-game'
START = 'horizon_mod_host::main_with(Vec::new(), &[], &[], startup);'


def main():
    ios = (IOS / 'src' / 'built_mods.rs').read_text(encoding='utf-8')
    built = re.search(r'static BUILT: .*?\n\];\n', ios, re.S)
    entries = re.findall(r'hmod_\w+::horizon_pe_entry::entry\(\)', ios)
    deps = re.findall(r'^hmod-[^\n]+\n', (IOS / 'Cargo.toml').read_text(encoding='utf-8'), re.M)
    if not built or not entries or len(entries) != len(deps):
        sys.exit('catalog_mod_desktop: run tools/ios_native_sdk.py add first')

    cargo = (GAME / 'Cargo.toml').read_text(encoding='utf-8')
    head = '[dependencies]\n'
    lib = (GAME / 'src' / 'lib.rs').read_text(encoding='utf-8')
    if cargo.count(head) != 1 or lib.count(START) != 1 or 'hmod-' in cargo:
        sys.exit('catalog_mod_desktop: crates/horizon-game is not the repository\'s own')
    api = 'mod_platform = { package = "horizon-mod-api", path = "../horizon-mod-api" }\n'
    (GAME / 'Cargo.toml').write_text(cargo.replace(head, head + api + ''.join(deps), 1), encoding='utf-8')

    listed = ''.join(f'        {entry},\n' for entry in entries)
    (GAME / 'src' / 'built_mods.rs').write_text(
        '//! The catalog mods compiled into this test program (tools/catalog_mod_desktop.py).\n\n'
        + built.group(0).replace('static BUILT', 'pub static BUILT', 1)
        + '\npub fn entries() -> Vec<mod_platform::ModEntry> {\n    vec![\n' + listed + '    ]\n}\n',
        encoding='utf-8')
    lib = lib.replace(START, 'horizon_mod_host::main_with(built_mods::entries(), &[], built_mods::BUILT, startup);', 1)
    lib = lib.replace('#![forbid(unsafe_code)]\n', '#![forbid(unsafe_code)]\n\nmod built_mods;\n', 1)
    (GAME / 'src' / 'lib.rs').write_text(lib, encoding='utf-8')
    print(f'catalog_mod_desktop: {len(entries)} mod(s) compiled into the desktop game')


if __name__ == '__main__':
    main()
