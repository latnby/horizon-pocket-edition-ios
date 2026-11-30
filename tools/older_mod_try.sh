#!/usr/bin/env bash
# One older-format mod on the patch route, as a build with it does it, then played: its patched
# functions made (horizon-pe-patch, horizon-mixins), built into the kept game's program
# (older_mod_wire.py), and the game played with its features tried (older_mod_smoke.py). The kept
# game is left as it was found, for the next mod.
#
#   older_mod_try.sh MOD
#
# From the checkout's root, with RUNNER_TEMP, TOOLS, MIXINS, COMMIT and HORIZON_PE_SLOTS set as
# native-route-play.yml sets them. One line in $RUNNER_TEMP/results.txt says how it went.
set -uo pipefail
mod=$1
base=$RUNNER_TEMP/base
work=$RUNNER_TEMP/try/$mod
rm -rf "$work"
mkdir -p "$work"
said() { echo "$mod: $*" | tee -a "$RUNNER_TEMP/results.txt"; }

# The kept game as it was before this mod.
restore() {
  for file in Cargo.toml Cargo.lock crates/horizon-game/Cargo.toml crates/horizon-game/src/lib.rs; do
    cp -p "$RUNNER_TEMP/clean/$file" "$base/$file"
  done
  rm -rf "$base/native-patches" "$base/crates/horizon-game/src/pe_patches.rs" "$base/native-data"
}
restore

mkdir -p "$work/asked"
cp -R "$RUNNER_TEMP/all/$mod" "$work/asked/"
# The files a mod's code embeds (`native_data!("id", "file")`), where the macro reads them: the
# source's native-data/<id>/, as the older route lays them out.
python3 - "$work/asked/$mod" "$base/native-data" <<'PY'
import pathlib, re, shutil, sys
bundle, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
for code in bundle.rglob('*.rs'):
    for owner, name in re.findall(r'native_data!\(\s*"([^"]+)"\s*,\s*"([^"]+)"', code.read_text(encoding='utf-8', errors='replace')):
        found = [p for p in bundle.rglob(pathlib.Path(name).name) if p.is_file() and p.as_posix().endswith(name)]
        if not found:
            sys.exit(f'{bundle.name}: {name}, which its code embeds, is not in the bundle')
        target = out / owner / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(found[0], target)
PY
if ! "$TOOLS/horizon-pe-patch" "$RUNNER_TEMP/prepared/source" "$base" "$work/patch" \
     --hooks "$RUNNER_TEMP/prepared/native-hooks.json" "$work/asked/$mod" > "$work/patch.log" 2>&1; then
  said "REFUSED by the patch generator: $(tail -n 3 "$work/patch.log" | tr '\n' ' ' | cut -c1-600)"
  exit 0
fi
if python3 -c "import json,sys; sys.exit(0 if json.load(open('$work/patch/plan.json'))['mixins'] else 1)"; then
  if ! "$MIXINS" apply --workspace "$work/patch/patch-workspace" --mods "$work/patch/patch-mods" \
       --out "$work/patch/patch-applied" > "$work/mixins.log" 2>&1; then
    said "REFUSED by horizon-mixins: $(grep -iE 'error|refus' "$work/mixins.log" | head -n 3 | tr '\n' ' ' | cut -c1-600)"
    exit 0
  fi
fi
if ! python3 tools/older_mod_wire.py "$base" "$work/patch" crates/horizon-game audio,controllers,horizon-extras > "$work/wire.log" 2>&1; then
  said "NOT WIRED: $(tail -n 2 "$work/wire.log" | tr '\n' ' ')"
  restore
  exit 0
fi
# ONLY_PATCHES=1 (native-route-play's `patches` job): the patches made, applied and wired, with
# no game built, so a refusal shows minutes into a run.
if [ "${ONLY_PATCHES:-}" = 1 ]; then
  said "patches made, applied and wired"
  restore
  exit 0
fi
( cd "$base" && cargo metadata --format-version 1 --offline > /dev/null 2>&1 )
if diff "$RUNNER_TEMP/clean/Cargo.lock" "$base/Cargo.lock" | grep -q '^<'; then
  said "CHANGES THE GAME'S PACKAGES in Cargo.lock: $(diff "$RUNNER_TEMP/clean/Cargo.lock" "$base/Cargo.lock" | grep '^<' | head -n 4 | tr '\n' ' ')"
  restore
  exit 0
fi
touch -r "$RUNNER_TEMP/clean/Cargo.lock" "$base/Cargo.lock"
began=$SECONDS
( cd "$base" && HORIZON_GAME_BUILD_ID=$COMMIT cargo build -v --profile fast -p horizon-game --bin horizon-client ) > "$work/build.log" 2>&1
code=$?
took=$((SECONDS - began))
compiled=$(grep -E '^ +Compiling ' "$work/build.log" | awk '{print $2}' | tr '\n' ' ')
if [ "$code" != 0 ]; then
  said "DID NOT COMPILE after ${took}s: $(grep -E '^error' -A 3 "$work/build.log" | head -n 12 | tr '\n' ' ' | cut -c1-900)"
  cp -R "$base/native-patches" "$work/patch-src"
  restore
  exit 0
fi
python3 tools/older_mod_smoke.py --xvfb --offscreen --mod "$mod" --pictures "$work/pictures" \
  --client "$base/target/fast/horizon-client" --resources "$RUNNER_TEMP/resources" > "$work/smoke.txt" 2>&1
played=$?
checks=$(grep -E "^$mod: (works|DOES NOT)" "$work/smoke.txt" | sed "s/^$mod: //" | cut -c1-200 | tr '\n' ';')
if [ "$played" = 0 ]; then
  said "built in ${took}s (compiled: ${compiled}); played clean; ${checks:-no measured check}"
else
  said "built in ${took}s (compiled: ${compiled}); THE PLAY FAILED: $(grep -E 'error|panicked' "$work/smoke.txt" | head -n 3 | tr '\n' ' ' | cut -c1-400); ${checks}"
fi
restore
