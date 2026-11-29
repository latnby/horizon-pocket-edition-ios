#!/usr/bin/env python3
"""What each fetched older-format mod is worked with, read from its source as text: the keys it
binds, the commands it answers, its settings, the hook points it uses, its README's first words.
For the tests that try each mod's features (tools/older_mod_smoke.py). Nothing of a mod is run.

    python3 tools/older_mod_facts.py DIR > facts.json     # DIR holds native-<id>/ folders
"""
import json
import pathlib
import re
import sys
import tomllib

BIND = re.compile(r'native_mod_key\(\s*[^,]+,\s*"([^"]+)"\s*,\s*"([^"]+)"')
KEY = re.compile(r'"(key\.(?:keyboard|mouse)\.[a-z0-9_.]+)"')
SLASH = re.compile(r'"/([a-z][a-z_]{1,24})\b')
WORD = re.compile(r'"([a-z][a-z_]{2,24})"')
SETTING = re.compile(r'native_(?:set_)?setting\(\s*[^,]+,\s*"([^"]+)"')
SCREEN = re.compile(r'native_mod_screen_open|native_screen_[a-z_]+')
COMMAND_HOOKS = ("native_command", "native_commands", "native_client_command")


def facts_of(folder):
    sources = {p: p.read_text(encoding="utf-8", errors="replace") for p in folder.rglob("*.rs")}
    text = "\n".join(sources.values())
    command_files, hooks = [], []
    for path in folder.rglob("horizon-mixin.toml"):
        try:
            data = tomllib.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (tomllib.TOMLDecodeError, OSError):
            continue
        for injection in data.get("injection", []):
            target = str(injection.get("target", "")).rsplit("::", 1)[-1]
            hooks.append(target)
            if target in COMMAND_HOOKS:
                command_files.append(str(injection.get("helper", "")))
    named = set()
    for path, body in sources.items():
        if path.name in command_files or "command" in path.name:
            named.update(WORD.findall(body))
    readme = ""
    for path in sorted(folder.rglob("README*")):
        readme = re.sub(r"\s+", " ", path.read_text(encoding="utf-8", errors="replace"))[:700]
        break
    return {
        "binds": sorted(set(BIND.findall(text)))[:12],
        "keys": sorted(set(KEY.findall(text)))[:12],
        "slash": sorted(set(SLASH.findall(text)))[:12],
        "command_words": sorted(named)[:24],
        "settings": sorted(set(SETTING.findall(text)))[:16],
        "hooks": sorted(set(hooks))[:24],
        "screens": sorted(set(SCREEN.findall(text)))[:8],
        "readme": readme,
    }


def main():
    temp = pathlib.Path(sys.argv[1])
    facts = {}
    for folder in sorted(temp.glob("native-*")):
        facts[folder.name[len("native-"):]] = facts_of(folder)
    json.dump(facts, sys.stdout, indent=1)


if __name__ == "__main__":
    main()
