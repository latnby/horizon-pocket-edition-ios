//! Horizon PE: the patch crates of mods that change game functions (`[[native.mixin]]`,
//! `[[native.module]]`, `[[native.bridge]]`), written for a build that compiles them with Cargo.
//!
//! Horizon's launcher builds such mods against a prebuilt game without compiling the game again
//! (launcher/src/native_mods/patch.rs): each function a row targets is copied out of the source
//! into a patch crate (`horizon_mod_api_gen::patch`), horizon-mixins applies the rows to the
//! copies, and the copies are installed through the replacement slots the staged game has. The
//! launcher's own steps are inside its program and end in its own compiler calls; an iPhone app
//! is built by Cargo on a build machine, so the same generator is run here and its result left as
//! files:
//!
//!   OUT/patch-workspace/<crate>/   the copies, one crate a game crate (before the mixins)
//!   OUT/patch-mods/<mod>/          each mod's rows aimed at the copies, as horizon-mixins reads
//!   OUT/plan.json                  the crates, and each copy's install with the mods that asked
//!
//!     horizon-pe-patch SOURCE BUILD_DATA OUT [--hooks CATALOG] MOD_DIR...
//!
//! SOURCE is the game's source as the commit has it; BUILD_DATA the folder the staging pass
//! wrote `functions.json` into. A MOD_DIR is a mod of the newer format (`horizon-mod.toml`, its
//! `[native]` rows) or a bundle of the older one (`horizon-mixin.toml`): the older format's
//! `[[injection]]`, `[[module]]` and `[[bridge]]` are the rows the newer format took over as
//! `[[native.mixin]]`, `[[native.module]]` and `[[native.bridge]]`, so a bundle is read as it
//! is. A row of the older format that names a hook instead of a function (`hook = "frame"`) is
//! resolved through CATALOG, the hooks' list horizon-materialize writes (`native-hooks.json`).
//! Published loops (`[[native.loop]]`) and added fields (`[[state]]`) are refused by name.
use horizon_mod_api_gen::{functions, patch};
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

/// The patch crate's name, as the launcher's.
const CRATE: &str = "horizon_patch";

struct Mod {
    id: String,
    version: String,
    dir: PathBuf,
    mixins: Vec<toml::Table>,
    modules: Vec<toml::Table>,
    bridges: Vec<toml::Table>,
}

fn text<'a>(table: &'a toml::Table, key: &str, of: &str) -> Result<&'a str, String> {
    table
        .get(key)
        .and_then(toml::Value::as_str)
        .ok_or_else(|| format!("{of}: no `{key}`"))
}

fn rows(native: &toml::Table, key: &str, of: &str) -> Result<Vec<toml::Table>, String> {
    match native.get(key) {
        None => Ok(Vec::new()),
        Some(toml::Value::Array(items)) => items
            .iter()
            .map(|item| {
                item.as_table()
                    .cloned()
                    .ok_or_else(|| format!("{of}: [[native.{key}]] holds something else than rows"))
            })
            .collect(),
        Some(_) => Err(format!("{of}: native.{key} is not rows")),
    }
}

/// The hooks' list: a hook's function by its name and version.
type Hooks = BTreeMap<(String, i64), String>;

fn read_hooks(path: &Path) -> Result<Hooks, String> {
    let of = path.display().to_string();
    let catalog: serde_json::Value = serde_json::from_str(
        &fs::read_to_string(path).map_err(|e| format!("{of}: {e}"))?,
    )
    .map_err(|e| format!("{of}: {e}"))?;
    let mut hooks = Hooks::new();
    for hook in catalog["hooks"].as_array().ok_or_else(|| format!("{of}: no hooks"))? {
        let (Some(name), Some(version), Some(target)) = (
            hook["name"].as_str(),
            hook["version"].as_i64(),
            hook["target"].as_str(),
        ) else {
            return Err(format!("{of}: a hook without a name, version and target: {hook}"));
        };
        hooks.insert((name.to_owned(), version), target.to_owned());
    }
    Ok(hooks)
}

/// A bundle of the older format: its rows are the newer format's under their older names.
fn read_bundle(dir: &Path, hooks: &Hooks) -> Result<Mod, String> {
    let path = dir.join("horizon-mixin.toml");
    let of = path.display().to_string();
    let manifest: toml::Table = fs::read_to_string(&path)
        .map_err(|e| format!("{of}: {e}"))?
        .parse()
        .map_err(|e| format!("{of}: {e}"))?;
    let about = manifest
        .get("mod")
        .and_then(toml::Value::as_table)
        .ok_or_else(|| format!("{of}: no [mod]"))?;
    if !rows(&manifest, "state", &of)?.is_empty() {
        return Err(format!("{of}: [[state]] adds fields to the game's types, which a game built once can't take"));
    }
    let mut mixins = Vec::new();
    for mut row in rows(&manifest, "injection", &of)? {
        if !row.contains_key("target") {
            let name = text(&row, "hook", &of)?.to_owned();
            let version = row.get("hook_version").and_then(toml::Value::as_integer).unwrap_or(1);
            let target = hooks.get(&(name.clone(), version)).ok_or_else(|| {
                format!("{of}: the hook {name} (version {version}) is not in the hooks' list")
            })?;
            row.insert("target".into(), target.clone().into());
        }
        row.remove("hook");
        row.remove("hook_version");
        mixins.push(row);
    }
    Ok(Mod {
        id: text(about, "id", &of)?.to_owned(),
        version: text(about, "version", &of)?.to_owned(),
        dir: dir.to_owned(),
        mixins,
        modules: rows(&manifest, "module", &of)?,
        bridges: rows(&manifest, "bridge", &of)?,
    })
}

fn read_mod(dir: &Path, hooks: &Hooks) -> Result<Mod, String> {
    let path = dir.join("horizon-mod.toml");
    if !path.is_file() && dir.join("horizon-mixin.toml").is_file() {
        return read_bundle(dir, hooks);
    }
    let of = path.display().to_string();
    let manifest: toml::Table = fs::read_to_string(&path)
        .map_err(|e| format!("{of}: {e}"))?
        .parse()
        .map_err(|e| format!("{of}: {e}"))?;
    let empty = toml::Table::new();
    let native = manifest
        .get("native")
        .and_then(toml::Value::as_table)
        .unwrap_or(&empty);
    if !rows(native, "loop", &of)?.is_empty() {
        return Err(format!("{of}: [[native.loop]] is not taken by this build yet"));
    }
    if !rows(native, "state", &of)?.is_empty() {
        return Err(format!("{of}: [[native.state]] is refused: use an attachment"));
    }
    Ok(Mod {
        id: text(&manifest, "id", &of)?.to_owned(),
        version: text(&manifest, "version", &of)?.to_owned(),
        dir: dir.to_owned(),
        mixins: rows(native, "mixin", &of)?,
        modules: rows(native, "module", &of)?,
        bridges: rows(native, "bridge", &of)?,
    })
}

/// Every string of a row's value: its bindings name types and values the copies must resolve.
fn strings(value: &toml::Value, out: &mut Vec<String>) {
    match value {
        toml::Value::String(text) => out.push(text.replace('$', " ")),
        toml::Value::Array(items) => items.iter().for_each(|v| strings(v, out)),
        toml::Value::Table(table) => table.values().for_each(|v| strings(v, out)),
        _ => {}
    }
}

fn extras(mods: &[Mod]) -> Result<patch::Extras, String> {
    let mut extras = patch::Extras::default();
    let normalize = |s: &str| s.replace('-', "_").to_ascii_lowercase();
    for m in mods {
        let of = &m.id;
        for row in &m.mixins {
            let helper = m.dir.join(text(row, "helper", of)?);
            let mut texts =
                vec![fs::read_to_string(&helper).map_err(|e| format!("{}: {e}", helper.display()))?];
            for (key, value) in row {
                if !matches!(key.as_str(), "id" | "target" | "kind" | "helper") {
                    strings(value, &mut texts);
                }
            }
            for text in texts {
                if let Ok(tokens) = text.parse::<proc_macro2::TokenStream>() {
                    patch::idents_in(&tokens, &mut extras.idents);
                }
            }
        }
        for row in &m.modules {
            let path = m.dir.join(text(row, "source", of)?);
            extras.modules.push(patch::SupportModule {
                id: format!("{of}:{}", text(row, "id", of)?),
                file: text(row, "file", of)?.to_owned(),
                name: text(row, "name", of)?.to_owned(),
                text: fs::read_to_string(&path).map_err(|e| format!("{}: {e}", path.display()))?,
                public: row.get("visibility").and_then(toml::Value::as_str) == Some("pub"),
            });
        }
        for row in &m.bridges {
            let id = text(row, "id", of)?;
            let field = |key: &str| row.get(key).and_then(toml::Value::as_str);
            extras.bridges.push(patch::Bridge {
                id: format!("{of}:{id}"),
                method: format!("__horizon_mixins_{}_{}", normalize(of), normalize(id)),
                kind: field("kind").unwrap_or_default().to_owned(),
                target: field("target").unwrap_or_default().to_owned(),
                member: field("member").map(str::to_owned),
            });
        }
    }
    Ok(extras)
}

fn write(path: &Path, text: &str) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| format!("{}: {e}", parent.display()))?;
    }
    fs::write(path, text).map_err(|e| format!("{}: {e}", path.display()))
}

fn run(
    source: &Path,
    data: &Path,
    out: &Path,
    hooks: &Hooks,
    dirs: &[PathBuf],
) -> Result<(), String> {
    let mods = dirs.iter().map(|dir| read_mod(dir, hooks)).collect::<Result<Vec<_>, _>>()?;
    let path = data.join(functions::FILE);
    let index_text = fs::read_to_string(&path).map_err(|e| format!("{}: {e}", path.display()))?;
    let (build, index): (_, functions::FunctionIndex) =
        point_shape::build_data::read(functions::FILE, &index_text)
            .map_err(|e| format!("{}: {e}", path.display()))?;
    let index = index.checked().map_err(|e| format!("{}: {e}", path.display()))?;

    let mut targets = Vec::new();
    // Who asked for each target, for the install's refusal message.
    let mut asked: BTreeMap<String, Vec<String>> = BTreeMap::new();
    for m in &mods {
        for row in &m.mixins {
            let target = text(row, "target", &m.id)?.to_owned();
            asked.entry(target.clone()).or_default().push(m.id.clone());
            targets.push(target);
        }
    }
    let extras = extras(&mods)?;
    let generated = patch::generate(source, CRATE, &targets, &extras, &index).map_err(|refused| {
        refused
            .iter()
            .map(|r| {
                let owners = asked.get(&r.target).map(|ids| ids.join(", ")).unwrap_or_default();
                format!("{}: {owners}: {}: {}", r.code, r.target, r.why)
            })
            .collect::<Vec<_>>()
            .join("\n")
    })?;

    // The workspace horizon-mixins plans against: one patch crate per game crate with copies.
    let workspace = out.join("patch-workspace");
    let _ = fs::remove_dir_all(&workspace);
    let names: Vec<&str> = generated.libs.iter().map(|(name, _)| name.as_str()).collect();
    let members = names.iter().map(|n| format!("\"{n}\"")).collect::<Vec<_>>().join(", ");
    write(
        &workspace.join("Cargo.toml"),
        &format!("[workspace]\nmembers = [{members}]\nresolver = \"2\"\n"),
    )?;
    let packages: String = names
        .iter()
        .map(|n| format!("\n[[package]]\nname = \"{n}\"\nversion = \"0.0.0\"\n"))
        .collect();
    write(&workspace.join("Cargo.lock"), &format!("version = 4\n{packages}"))?;
    write(&workspace.join(".horizon-revision"), &build.commit)?;
    for (name, lib) in &generated.libs {
        let package = workspace.join(name);
        write(
            &package.join("Cargo.toml"),
            &format!(
                "[package]\nname = \"{name}\"\nversion = \"0.0.0\"\nedition = \"2024\"\n\n[lib]\npath = \"src/lib.rs\"\n"
            ),
        )?;
        write(&package.join("src/lib.rs"), lib)?;
    }

    // Each mod's rows, aimed at the copies, as the tool's bundles.
    let ids: BTreeMap<&str, &str> =
        generated.patched.iter().map(|p| (p.target.as_str(), p.id.as_str())).collect();
    let bundles = out.join("patch-mods");
    let _ = fs::remove_dir_all(&bundles);
    for m in mods.iter().filter(|m| !m.mixins.is_empty()) {
        let dir = bundles.join(&m.id);
        let mut aimed = Vec::new();
        for row in &m.mixins {
            let mut row = row.clone();
            let target = text(&row, "target", &m.id)?.to_owned();
            let helper = text(&row, "helper", &m.id)?.to_owned();
            let copy = ids
                .get(target.as_str())
                .ok_or_else(|| format!("{}: {target}: no copy was made", m.id))?;
            row.insert("target".into(), (*copy).into());
            let from = m.dir.join(&helper);
            let bytes = fs::read_to_string(&from).map_err(|e| format!("{}: {e}", from.display()))?;
            write(&dir.join(&helper), &bytes)?;
            aimed.push(toml::Value::Table(row));
        }
        let mut manifest = toml::Table::new();
        let mut about = toml::Table::new();
        about.insert("id".into(), m.id.clone().into());
        about.insert("version".into(), m.version.clone().into());
        manifest.insert("mod".into(), toml::Value::Table(about));
        let mut made_for = toml::Table::new();
        made_for.insert("horizon_revision".into(), build.commit.clone().into());
        manifest.insert("compatibility".into(), toml::Value::Table(made_for));
        manifest.insert("injection".into(), toml::Value::Array(aimed));
        write(
            &dir.join("horizon-mixin.toml"),
            &toml::to_string(&manifest).map_err(|e| e.to_string())?,
        )?;
    }

    let installs: Vec<serde_json::Value> = generated
        .patched
        .iter()
        .filter_map(|p| {
            let mut mods = asked.get(&p.target).cloned().unwrap_or_default();
            mods.sort_unstable();
            mods.dedup();
            Some(serde_json::json!({
                "target": p.target,
                "mods": mods,
                "install": p.install.as_ref()?,
            }))
        })
        .collect();
    let plan = serde_json::json!({
        "commit": build.commit,
        "crates": names,
        "mixins": !targets.is_empty(),
        "copies": generated.patched.len(),
        "installs": installs,
    });
    write(
        &out.join("plan.json"),
        &serde_json::to_string_pretty(&plan).map_err(|e| e.to_string())?,
    )?;
    println!(
        "horizon-pe-patch: {} function(s) copied into {} crate(s) for {} mod(s)",
        generated.patched.len(),
        names.len(),
        mods.len()
    );
    Ok(())
}

fn main() {
    let mut args: Vec<PathBuf> = std::env::args_os().skip(1).map(PathBuf::from).collect();
    let mut hooks = Hooks::new();
    if let Some(at) = args.iter().position(|a| a.as_os_str() == "--hooks") {
        if at + 1 >= args.len() {
            eprintln!("horizon-pe-patch: --hooks names a file");
            std::process::exit(2);
        }
        let file = args.remove(at + 1);
        args.remove(at);
        hooks = read_hooks(&file).unwrap_or_else(|why| {
            eprintln!("horizon-pe-patch: {why}");
            std::process::exit(1);
        });
    }
    if args.len() < 4 {
        eprintln!("usage: horizon-pe-patch SOURCE BUILD_DATA OUT [--hooks CATALOG] MOD_DIR...");
        std::process::exit(2);
    }
    if let Err(why) = run(&args[0], &args[1], &args[2], &hooks, &args[3..]) {
        eprintln!("horizon-pe-patch: {why}");
        std::process::exit(1);
    }
}
