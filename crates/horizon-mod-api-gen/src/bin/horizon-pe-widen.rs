//! Horizon PE: every item a module declares `pub`, in the given source folders of a copy of the
//! source kept for older-format mods (tools/older_mod_base.py).
//!
//! A mod's patched functions are compiled in crates of their own, which mirror the game's modules
//! (`horizon_mod_api_gen::patch`) and so name the game's items from outside the crate. Horizon's
//! staging pass makes reachable what its list names, in the game crate; the older mods name more,
//! and in the crates below it too.
//!
//! Only what can't change what the game does: a module's own items (functions, types,
//! constants, statics, traits, modules, its `use`s). Never a method or a field: one made visible
//! where it was not can take a call or a field access another resolved to before (a trait's
//! method, a field behind a `Deref`), and the game would do something else. Nor an item named as
//! a prelude name or a crate (SKIP, one name a line): made visible to a module that glob-imports
//! its module, it would stand in front of the prelude's or the crate's. Nor a `use` that names a
//! `macro_rules!` macro (a macro not exported can't be made public by a `use`). Each file is
//! edited in place, at the spans syn reports, so its text is otherwise unchanged.
//!
//!     horizon-pe-widen SKIP DIR...
use proc_macro2::{LineColumn, Span};
use std::collections::BTreeSet;
use std::path::{Path, PathBuf};
use syn::spanned::Spanned;

enum Edit {
    Insert(LineColumn),
    Replace(LineColumn, LineColumn),
}

struct Widen<'a> {
    macros: &'a BTreeSet<String>,
    skip: &'a BTreeSet<String>,
    edits: Vec<Edit>,
}

/// The std prelude's names (2021 and 2024): an item of one of these names stays as it is.
const PRELUDE: &[&str] = &[
    "Option", "Some", "None", "Result", "Ok", "Err", "Vec", "String", "Box", "ToString",
    "ToOwned", "Clone", "Copy", "Send", "Sync", "Sized", "Unpin", "Default", "Drop", "Eq",
    "PartialEq", "Ord", "PartialOrd", "Fn", "FnMut", "FnOnce", "Iterator", "IntoIterator",
    "DoubleEndedIterator", "ExactSizeIterator", "Extend", "From", "Into", "TryFrom", "TryInto",
    "AsRef", "AsMut", "FromIterator", "drop", "Future", "IntoFuture",
];

impl Widen<'_> {
    fn named(&mut self, name: &syn::Ident, vis: &syn::Visibility, next: Span) {
        let name = name.to_string();
        if !PRELUDE.contains(&name.as_str()) && !self.skip.contains(&name) {
            self.vis(vis, next);
        }
    }

    fn vis(&mut self, vis: &syn::Visibility, next: Span) {
        match vis {
            syn::Visibility::Public(_) => {}
            syn::Visibility::Inherited => self.edits.push(Edit::Insert(next.start())),
            syn::Visibility::Restricted(r) => self.edits.push(Edit::Replace(
                r.pub_token.span.start(),
                r.paren_token.span.close().end(),
            )),
        }
    }

    fn items(&mut self, items: &[syn::Item]) {
        for item in items {
            match item {
                syn::Item::Fn(f) => self.named(&f.sig.ident, &f.vis, f.sig.span()),
                syn::Item::Struct(s) => self.named(&s.ident, &s.vis, s.struct_token.span),
                syn::Item::Union(u) => self.named(&u.ident, &u.vis, u.union_token.span),
                syn::Item::Enum(e) => self.named(&e.ident, &e.vis, e.enum_token.span),
                syn::Item::Const(c) => self.named(&c.ident, &c.vis, c.const_token.span),
                syn::Item::Static(s) => self.named(&s.ident, &s.vis, s.static_token.span),
                syn::Item::Type(t) => self.named(&t.ident, &t.vis, t.type_token.span),
                syn::Item::Trait(t) => {
                    let next = t
                        .unsafety
                        .map(|u| u.span)
                        .or(t.auto_token.map(|a| a.span))
                        .unwrap_or(t.trait_token.span);
                    self.named(&t.ident, &t.vis, next);
                }
                syn::Item::Mod(m) => {
                    self.named(&m.ident, &m.vis, m.mod_token.span);
                    if let Some((_, inner)) = &m.content {
                        self.items(inner);
                    }
                }
                syn::Item::Use(u) => {
                    let mut names = Vec::new();
                    names_of(&u.tree, &mut names);
                    let blocked = names.iter().any(|n| {
                        self.macros.contains(n)
                            || self.skip.contains(n)
                            || PRELUDE.contains(&n.as_str())
                    });
                    if !blocked {
                        self.vis(&u.vis, u.use_token.span);
                    }
                }
                _ => {}
            }
        }
    }
}

fn names_of(tree: &syn::UseTree, out: &mut Vec<String>) {
    match tree {
        syn::UseTree::Path(p) => names_of(&p.tree, out),
        syn::UseTree::Name(n) => out.push(n.ident.to_string()),
        syn::UseTree::Rename(r) => {
            out.push(r.ident.to_string());
            out.push(r.rename.to_string());
        }
        syn::UseTree::Glob(_) => {}
        syn::UseTree::Group(g) => g.items.iter().for_each(|t| names_of(t, out)),
    }
}

fn files(dir: &Path, out: &mut Vec<PathBuf>) {
    let Ok(entries) = std::fs::read_dir(dir) else {
        return;
    };
    for entry in entries.flatten() {
        let path = entry.path();
        if path.is_dir() {
            files(&path, out);
        } else if path.extension().is_some_and(|e| e == "rs") {
            out.push(path);
        }
    }
}

fn offset(text: &str, lines: &[usize], at: LineColumn) -> usize {
    let start = lines[at.line - 1];
    text[start..]
        .char_indices()
        .nth(at.column)
        .map_or(text.len(), |(i, _)| start + i)
}

fn main() {
    let args: Vec<PathBuf> = std::env::args_os().skip(1).map(PathBuf::from).collect();
    if args.len() < 2 {
        eprintln!("usage: horizon-pe-widen SKIP DIR...");
        std::process::exit(2);
    }
    let skip: BTreeSet<String> = std::fs::read_to_string(&args[0])
        .unwrap_or_else(|e| {
            eprintln!("horizon-pe-widen: {}: {e}", args[0].display());
            std::process::exit(1);
        })
        .lines()
        .map(str::trim)
        .filter(|l| !l.is_empty())
        .map(str::to_owned)
        .collect();
    let dirs = &args[1..];
    let mut all = Vec::new();
    for dir in dirs {
        files(dir, &mut all);
    }
    let mut macros = BTreeSet::new();
    for file in &all {
        let text = std::fs::read_to_string(file).unwrap_or_default();
        let mut rest = text.as_str();
        while let Some(at) = rest.find("macro_rules!") {
            rest = &rest[at + "macro_rules!".len()..];
            let name: String = rest
                .trim_start()
                .chars()
                .take_while(|c| c.is_alphanumeric() || *c == '_')
                .collect();
            if !name.is_empty() {
                macros.insert(name);
            }
        }
    }
    let (mut widened, mut changed) = (0usize, 0usize);
    for file in &all {
        let text = match std::fs::read_to_string(file) {
            Ok(text) => text,
            Err(e) => {
                eprintln!("horizon-pe-widen: {}: {e}", file.display());
                std::process::exit(1);
            }
        };
        // A file syn can't read (a fragment `include!`d elsewhere) is left as it is.
        let Ok(parsed) = syn::parse_file(&text) else {
            continue;
        };
        let mut widen = Widen {
            macros: &macros,
            skip: &skip,
            edits: Vec::new(),
        };
        widen.items(&parsed.items);
        if widen.edits.is_empty() {
            continue;
        }
        let lines: Vec<usize> = std::iter::once(0)
            .chain(text.match_indices('\n').map(|(i, _)| i + 1))
            .collect();
        let mut spans: Vec<(usize, usize, &str)> = widen
            .edits
            .iter()
            .map(|edit| match edit {
                Edit::Insert(at) => {
                    let at = offset(&text, &lines, *at);
                    (at, at, "pub ")
                }
                Edit::Replace(from, to) => {
                    (offset(&text, &lines, *from), offset(&text, &lines, *to), "pub")
                }
            })
            .collect();
        spans.sort_by(|a, b| b.0.cmp(&a.0));
        let mut out = text.clone();
        for (from, to, with) in &spans {
            out.replace_range(*from..*to, with);
        }
        if let Err(e) = std::fs::write(file, out) {
            eprintln!("horizon-pe-widen: {}: {e}", file.display());
            std::process::exit(1);
        }
        widened += spans.len();
        changed += 1;
    }
    println!("horizon-pe-widen: {widened} visibilities made pub in {changed} files");
}
