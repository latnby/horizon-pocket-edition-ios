#!/usr/bin/env python3
"""The functions the older-format mods patch, as a list for the staging pass (HORIZON_PE_SLOTS).

    older_mod_slots.py FUNCTIONS_JSON BUNDLES > slots.txt

FUNCTIONS_JSON is the function index a staging pass wrote (every function of the game by its
path). BUNDLES holds one folder a mod, each with a horizon-mixin.toml (tools/ios_native_mods.py
fetch). A mod made before the game was split into crates names a function by the module it was in
then, so a target is matched by its end: the type and the function's name, or the name alone for a
free function. A row that names an old hook instead (`hook = "frame"`) lists that hook's function
(`native_frame` in a module with `native` in its name). Nothing else is listed: a slot costs every
call of its function a check, so a function no mod patches gets none.
"""
import json
import re
import sys
import tomllib
from pathlib import Path


def plain(path):
    out, depth = [], 0
    for c in path:
        if c == '<':
            depth += 1
        elif c == '>':
            depth = max(0, depth - 1)
        elif depth == 0 and not c.isspace():
            out.append(c)
    return ''.join(out)


def main():
    index, bundles = Path(sys.argv[1]), Path(sys.argv[2])
    functions = sorted(json.loads(index.read_text(encoding='utf-8'))['functions'])
    ends = {}
    named = {}
    hooks = set()
    for manifest in sorted(bundles.glob('*/horizon-mixin.toml')):
        rows = tomllib.loads(manifest.read_text(encoding='utf-8')).get('injection', [])
        for row in rows:
            if 'target' not in row:
                # A row by a hook's name: the old hook of that name, `native_<name>`.
                named.setdefault(str({k: v for k, v in row.items() if k not in ('bindings', 'helper')}), manifest.parent.name)
                if 'hook' in row:
                    hooks.add('native_' + str(row['hook']))
                continue
            parts = plain(row['target']).split('::')
            # `Type::function`, or a free function's name with its module.
            end = '::'.join(parts[-2:])
            ends.setdefault(end, set()).add(manifest.parent.name)
    listed, matched = [], set()
    for function in functions:
        parts = plain(function).split('::')
        end = '::'.join(parts[-2:])
        # Only the hooks a mod uses: a slot costs every call of its function a check.
        hook = parts[-1] in hooks and any('native' in part for part in parts[:-1])
        if end in ends:
            matched.add(end)
        if hook or end in ends:
            listed.append(function)
    for function in listed:
        print(function)
    missing = sorted(set(ends) - matched)
    print(f'older_mod_slots: {len(listed)} of {len(functions)} functions listed; '
          f'{len(ends)} targets of {len(list(bundles.glob("*/horizon-mixin.toml")))} mods, '
          f'{len(missing)} not found by their end', file=sys.stderr)
    for end in missing:
        print(f'  not found: {end} ({", ".join(sorted(ends[end]))})', file=sys.stderr)
    print(f'  samples: {functions[:3]}', file=sys.stderr)
    print(f'  {len(named)} kinds of rows without a target:', file=sys.stderr)
    for row, mod in list(named.items())[:25]:
        print(f'    {mod}: {row}', file=sys.stderr)


if __name__ == '__main__':
    main()
