use std::{
    env,
    ffi::{OsStr, OsString},
    io::{self, Write},
};

use anyhow::{Context, Result};
use clap::{CommandFactory, Parser};
use clap_complete::{CompleteEnv, CompletionCandidate, Shell, env::Shells};
use todomd::{config::Config, repository};

use crate::{Cli, Command, SessionCommand};

const COMPLETE_ENV: &str = "TODOMD_COMPLETE";

pub fn complete() {
    CompleteEnv::with_factory(Cli::command)
        .var(COMPLETE_ENV)
        .complete();
}

pub fn generate(shell: Shell) -> Result<()> {
    let mut out = io::stdout().lock();
    Shells::builtins()
        .completer(&shell.to_string())
        .context("unsupported completion shell")?
        .write_registration(COMPLETE_ENV, "todomd", "todomd", "todomd", &mut out)?;
    match shell {
        // Ask Readline to quote spaces and shell metacharacters on insertion.
        Shell::Bash => writeln!(out, "compopt -o filenames todomd 2>/dev/null || :")?,
        // When autoloaded from fpath, registration itself runs on the first Tab.
        Shell::Zsh => writeln!(
            out,
            r#"if [[ $funcstack[1] == _todomd ]]; then _clap_dynamic_completer_todomd "$@"; fi"#
        )?,
        _ => {}
    }
    Ok(())
}

pub fn lists(current: &OsStr) -> Vec<CompletionCandidate> {
    let words = words_before_cursor();
    let escaped = words.iter().any(|word| word == "--");
    let prefix = unquote(current.to_owned()).to_string_lossy().to_lowercase();
    if !escaped && prefix.starts_with('-') {
        return Vec::new();
    }
    let Ok(cli) = Cli::try_parse_from(words) else {
        return Vec::new();
    };
    let selected = match cli.command {
        Some(
            Command::Edit(args)
            | Command::Session {
                command: SessionCommand::Create(args),
            },
        ) => args.lists,
        Some(Command::Show(args)) => args.lists,
        _ => return Vec::new(),
    };
    Config::load(cli.config.as_deref())
        .and_then(|config| repository::list_names(&config))
        .unwrap_or_default()
        .into_iter()
        .filter(|name| escaped || !name.starts_with('-'))
        .filter(|name| !name.contains(char::is_control) && !selected.contains(name))
        .filter(|name| name.to_lowercase().starts_with(&prefix))
        .map(CompletionCandidate::new)
        .collect()
}

fn words_before_cursor() -> Vec<OsString> {
    // CompleteEnv invokes `todomd -- todomd ...`. Fish passes only words up
    // to the cursor, already unquoted except for the current token.
    let words = env::args_os().skip(2);
    let Some(index) = env::var("_CLAP_COMPLETE_INDEX")
        .ok()
        .and_then(|v| v.parse().ok())
    else {
        let count = words.len().saturating_sub(1);
        return words.take(count).collect();
    };
    let bash = env::var_os("_CLAP_COMPLETE_COMP_TYPE").is_some();
    let mut args = Vec::<OsString>::new();
    for word in words.take(index) {
        // Bash splits --config=path into three words by default.
        if bash
            && word == "="
            && args
                .last()
                .is_some_and(|arg| arg.as_encoded_bytes().starts_with(b"--"))
        {
            continue;
        }
        args.push(unquote(word));
    }
    args
}

fn unquote(word: OsString) -> OsString {
    let Some(raw) = word.to_str() else {
        return word;
    };
    if !raw.contains(['\\', '\'', '"']) {
        return word;
    }
    match shlex::split(raw).as_deref() {
        Some([value]) => value.into(),
        // The current word may still have an open quote.
        None => raw.trim_start_matches(['\'', '"']).into(),
        _ => word,
    }
}
