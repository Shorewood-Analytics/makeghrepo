//! Random adjective-noun repo names, e.g. `quiet-otter`, and name validation.

use std::collections::HashSet;

pub const ADJECTIVES: &[&str] = &[
    "amber",
    "ancient",
    "autumn",
    "bold",
    "brave",
    "bright",
    "brisk",
    "calm",
    "clever",
    "cosmic",
    "crimson",
    "crisp",
    "curious",
    "dapper",
    "daring",
    "dusty",
    "eager",
    "electric",
    "fancy",
    "fluffy",
    "fuzzy",
    "gentle",
    "gilded",
    "glad",
    "golden",
    "grand",
    "happy",
    "hidden",
    "humble",
    "icy",
    "jolly",
    "keen",
    "kind",
    "lively",
    "lucky",
    "lunar",
    "mellow",
    "misty",
    "modest",
    "mossy",
    "nimble",
    "noble",
    "odd",
    "polite",
    "proud",
    "quick",
    "quiet",
    "rapid",
    "rustic",
    "shiny",
    "silent",
    "silver",
    "sleepy",
    "sly",
    "smooth",
    "snowy",
    "solar",
    "sunny",
    "swift",
    "tidy",
    "tiny",
    "vivid",
    "wandering",
    "warm",
    "witty",
    "zesty",
];

pub const NOUNS: &[&str] = &[
    "acorn", "badger", "beacon", "bison", "brook", "cactus", "canyon", "comet", "coral", "crane",
    "dune", "ember", "falcon", "fern", "finch", "fjord", "fox", "garden", "geyser", "glacier",
    "harbor", "heron", "hollow", "island", "lagoon", "lantern", "lichen", "lynx", "maple",
    "meadow", "meteor", "moose", "nebula", "newt", "oasis", "orbit", "otter", "owl", "panda",
    "pebble", "pine", "prairie", "quartz", "rabbit", "raven", "reef", "river", "sparrow", "spruce",
    "summit", "system", "thicket", "tiger", "tundra", "valley", "walrus", "willow", "wombat",
    "yak", "zephyr",
];

/// Lowercase and collapse anything that isn't [a-z0-9] into single dashes.
pub fn normalize_name(name: &str) -> String {
    let mut out = String::new();
    let mut dash = false;
    for c in name.trim().to_lowercase().chars() {
        if c.is_ascii_lowercase() || c.is_ascii_digit() {
            out.push(c);
            dash = false;
        } else if !dash {
            out.push('-');
            dash = true;
        }
    }
    out.trim_matches('-').to_string()
}

/// Lowercase letters, digits and dashes (not leading/trailing), 1-100 chars.
pub fn validate_name(name: &str) -> Result<String, String> {
    let ok = !name.is_empty()
        && name.len() <= 100
        && name
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
        && !name.starts_with('-')
        && !name.ends_with('-');
    if ok {
        Ok(name.to_string())
    } else {
        Err(format!(
            "invalid repo name {name:?}: use lowercase letters, digits and dashes (not leading/trailing), max 100 chars"
        ))
    }
}

/// Python import name for a repo name: `quiet-otter` -> `quiet_otter`.
pub fn package_name(name: &str) -> String {
    let pkg = name.replace('-', "_");
    if pkg.chars().next().is_some_and(|c| c.is_ascii_digit()) {
        format!("_{pkg}")
    } else {
        pkg
    }
}

/// Sample distinct adjective-noun pairs, stopping at the first available name.
pub fn unique_random_name(
    mut is_taken: impl FnMut(&str) -> Result<bool, String>,
) -> Result<String, String> {
    const ATTEMPTS: usize = 25;
    let pairs = ADJECTIVES.len() * NOUNS.len();
    let mut tried = HashSet::new();
    for _ in 0..ATTEMPTS.min(pairs) {
        let mut index = getrandom::u32().map_err(|e| format!("generate repository name: {e}"))?
            as usize
            % pairs;
        // Never spend a second availability request on a pair tried by this invocation.
        while !tried.insert(index) {
            index = (index + 1) % pairs;
        }
        let candidate = format!(
            "{}-{}",
            ADJECTIVES[index / NOUNS.len()],
            NOUNS[index % NOUNS.len()]
        );
        if !is_taken(&candidate)? {
            return Ok(candidate);
        }
    }
    Err(format!(
        "could not find a free random name in {} attempts",
        tried.len()
    ))
}

/// GitHub logins: alphanumerics and single inner hyphens, max 39 chars.
pub fn validate_owner(owner: &str) -> Result<String, String> {
    let bytes = owner.as_bytes();
    let ok = !bytes.is_empty()
        && bytes.len() <= 39
        && bytes
            .iter()
            .all(|b| b.is_ascii_alphanumeric() || *b == b'-')
        && !owner.starts_with('-')
        && !owner.ends_with('-')
        && !owner.contains("--");
    if ok {
        Ok(owner.to_string())
    } else {
        Err(format!("invalid GitHub owner {owner:?}"))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalizes() {
        assert_eq!(normalize_name("  My Repo!! "), "my-repo");
        assert_eq!(normalize_name("a__b"), "a-b");
    }

    #[test]
    fn validates() {
        assert!(validate_name("quiet-otter").is_ok());
        assert!(validate_name("a").is_ok());
        assert!(validate_name("-a").is_err());
        assert!(validate_name("A").is_err());
        assert!(validate_owner("benpshore").is_ok());
        assert!(validate_owner("a--b").is_err());
    }

    #[test]
    fn packages() {
        assert_eq!(package_name("quiet-otter"), "quiet_otter");
        assert_eq!(package_name("1up"), "_1up");
    }

    #[test]
    fn skips_taken_names_and_returns_the_first_available() {
        let mut tried = Vec::new();
        let found = unique_random_name(|candidate| {
            assert!(validate_name(candidate).is_ok());
            tried.push(candidate.to_string());
            Ok(tried.len() <= 2)
        })
        .unwrap();
        assert_eq!(tried.len(), 3);
        assert_eq!(found, tried[2]);
        assert_ne!(tried[0], found);
        assert_ne!(tried[1], found);
    }

    #[test]
    fn limits_lookup_to_distinct_names() {
        let mut tried = HashSet::new();
        let error = unique_random_name(|candidate| {
            assert!(tried.insert(candidate.to_string()));
            Ok(true)
        })
        .unwrap_err();
        assert_eq!(tried.len(), 25);
        assert_eq!(error, "could not find a free random name in 25 attempts");
    }

    #[test]
    fn aborts_immediately_on_lookup_failure() {
        let mut calls = 0;
        let error = unique_random_name(|_| {
            calls += 1;
            Err("GitHub lookup failed".to_string())
        })
        .unwrap_err();
        assert_eq!(error, "GitHub lookup failed");
        assert_eq!(calls, 1);
    }
}
