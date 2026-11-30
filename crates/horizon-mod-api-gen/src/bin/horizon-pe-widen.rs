//! Horizon PE: every item, inherent method and named field of the given source folders `pub`, in
//! a copy of the source kept for older-format mods (tools/older_mod_base.py).
//!
//! A mod's patched functions are compiled in crates of their own, which mirror the game's modules
//! (`horizon_mod_api_gen::patch`) and so name the game's items from outside the crate. Horizon's
//! staging pass makes reachable what its list names, in the game crate; the older mods name more,
//! and in the crates below it too. Visibility only: what is compiled is the same.
//!
//! Left as they are: a trait's items and a trait's impl (no visibility there), what a function
//! body declares, a `use` that names a `macro_rules!` macro (a macro not exported can't be made
//! public by a `use`), and macros. Each file is edited in place, at the spans syn reports, so its
//! text is otherwise unchanged.
//!
//!     horizon-pe-widen DIR...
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
    edits: Vec<Edit>,
}

impl Widen<'_> {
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

    fn fields(&mut self, fields: &syn::Fields) {
        match fields {
            syn::Fields::Named(named) => {
                for field in &named.named {
                    if let Some(ident) = &field.ident {
                        self.vis(&field.vis, ident.span());
                    }
                }
            }
            syn::Fields::Unnamed(unnamed) => {
                for field in &unnamed.unnamed {
                    self.vis(&field.vis, field.ty.span());
                }
            }
            syn::Fields::Unit => {}
        }
    }

    fn items(&mut self, items: &[syn::Item]) {
        for item in items {
            match item {
                syn::Item::Fn(f) => self.vis(&f.vis, f.sig.span()),
                syn::Item::Struct(s) => {
                    self.vis(&s.vis, s.struct_token.span);
                    self.fields(&s.fields);
                }
                syn::Item::Union(u) => {
                    self.vis(&u.vis, u.union_token.span);
                    for field in &u.fields.named {
                        if let Some(ident) = &field.ident {
                            self.vis(&field.vis, ident.span());
                        }
                    }
                }
                syn::Item::Enum(e) => self.vis(&e.vis, e.enum_token.span),
                syn::Item::Const(c) => self.vis(&c.vis, c.const_token.span),
                syn::Item::Static(s) => self.vis(&s.vis, s.static_token.span),
                syn::Item::Type(t) => self.vis(&t.vis, t.type_token.span),
                syn::Item::Trait(t) => {
                    let next = t
                        .unsafety
                        .map(|u| u.span)
                        .or(t.auto_token.map(|a| a.span))
                        .unwrap_or(t.trait_token.span);
                    self.vis(&t.vis, next);
                }
                syn::Item::Mod(m) => {
                    self.vis(&m.vis, m.mod_token.span);
                    if let Some((_, inner)) = &m.content {
                        self.items(inner);
                    }
                }
                syn::Item::Use(u) => {
                    let mut names = Vec::new();
                    names_of(&u.tree, &mut names);
                    if !names.iter().any(|n| self.macros.contains(n)) {
                        self.vis(&u.vis, u.use_token.span);
                    }
                }
                syn::Item::Impl(i) if i.trait_.is_none() => {
                    for member in &i.items {
                        match member {
                            syn::ImplItem::Fn(f) if f.defaultness.is_none() => {
                                self.vis(&f.vis, f.sig.span())
                            }
                            syn::ImplItem::Const(c) if c.defaultness.is_none() => {
                                self.vis(&c.vis, c.const_token.span)
                            }
                            _ => {}
                        }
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
    let dirs: Vec<PathBuf> = std::env::args_os().skip(1).map(PathBuf::from).collect();
    if dirs.is_empty() {
        eprintln!("usage: horizon-pe-widen DIR...");
        std::process::exit(2);
    }
    let mut all = Vec::new();
    for dir in &dirs {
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
