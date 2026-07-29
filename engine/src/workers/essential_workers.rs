// Copyright Motia LLC and/or licensed to Motia LLC under one or more
// contributor license agreements. Licensed under the Elastic License 2.0;
// you may not use this file except in compliance with the Elastic License 2.0.
// This software is patent protected. We welcome discussions - reach out at team@iii.dev
// See LICENSE and PATENTS files for details.

//! Small, dependency-free parser for the exact external-worker instance IDs
//! whose loss must terminate the Engine process.

use std::{collections::HashSet, env};

pub(crate) const ESSENTIAL_WORKERS_ENV: &str = "III_ESSENTIAL_WORKERS";

pub(crate) fn parse_essential_worker_names(raw: Option<&str>) -> Result<HashSet<String>, String> {
    let Some(raw) = raw else {
        return Ok(HashSet::new());
    };

    if raw.trim().is_empty() {
        return Ok(HashSet::new());
    }

    let mut names = HashSet::new();
    for component in raw.split(',') {
        let name = component.trim();
        if name.is_empty() {
            return Err(format!(
                "{ESSENTIAL_WORKERS_ENV} contains an empty worker name"
            ));
        }
        if !names.insert(name.to_string()) {
            return Err(format!(
                "{ESSENTIAL_WORKERS_ENV} contains duplicate worker name '{name}'"
            ));
        }
    }
    Ok(names)
}

pub(crate) fn configured_essential_worker_names() -> Result<HashSet<String>, String> {
    parse_essential_worker_names(env::var(ESSENTIAL_WORKERS_ENV).ok().as_deref())
}

#[cfg(test)]
mod tests {
    use super::parse_essential_worker_names;

    #[test]
    fn defaults_to_empty() {
        assert!(parse_essential_worker_names(None).unwrap().is_empty());
        assert!(parse_essential_worker_names(Some("  ")).unwrap().is_empty());
    }

    #[test]
    fn exact_names_are_trimmed() {
        let names = parse_essential_worker_names(Some(
            "workers::persistence, workers::gateway,workers::supervisor",
        ))
        .unwrap();
        assert_eq!(names.len(), 3);
        assert!(names.contains("workers::persistence"));
        assert!(names.contains("workers::gateway"));
        assert!(names.contains("workers::supervisor"));
    }

    #[test]
    fn empty_or_duplicate_entries_are_rejected() {
        assert!(
            parse_essential_worker_names(Some("workers::persistence,,workers::gateway")).is_err()
        );
        assert!(parse_essential_worker_names(Some("workers::gateway,workers::gateway")).is_err());
    }
}
