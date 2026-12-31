//! Shared operation contract. Transports never implement the operation themselves.
use serde::{Deserialize, Serialize};

#[cfg(not(target_arch = "wasm32"))]
pub mod storage;
#[cfg(target_arch = "wasm32")]
mod wasm;

pub const RESOURCE: &str = include_str!("../resource.json");
pub const MAX_INPUT: usize = 1024;

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Input {
    pub text: String,
}

#[derive(Debug, PartialEq, Serialize)]
pub struct Output {
    pub characters: usize,
    pub words: usize,
}

/// Replace this body with a repeatable workflow. Keep resource.json and the tests in sync.
pub fn measure(input: &Input) -> Result<Output, &'static str> {
    let text = &input.text;
    if text.chars().take(MAX_INPUT + 1).count() > MAX_INPUT {
        return Err("text exceeds 1024 characters");
    }
    let characters = || text.chars().count();
    let words = || text.split_whitespace().count();
    #[cfg(not(target_arch = "wasm32"))]
    let (characters, words) = rayon::join(characters, words);
    #[cfg(target_arch = "wasm32")]
    let (characters, words) = (characters(), words());
    Ok(Output { characters, words })
}

#[cfg(not(target_arch = "wasm32"))]
pub fn run(input: &Input) -> Result<Output, &'static str> {
    let result = measure(input)?;
    if let Some(path) = std::env::var_os("WORKFLOW_DB") {
        storage::record(std::path::Path::new(&path), &result)
            .map_err(|_| "could not record result")?;
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn character_and_word_boundaries_are_stable() {
        let result = measure(&Input {
            text: "one\n二".into(),
        })
        .unwrap();
        assert_eq!(
            result,
            Output {
                characters: 5,
                words: 2
            }
        );
        assert!(
            measure(&Input {
                text: "字".repeat(MAX_INPUT)
            })
            .is_ok()
        );
        assert!(
            measure(&Input {
                text: "a".repeat(MAX_INPUT + 1)
            })
            .is_err()
        );
        assert!(serde_json::from_str::<Input>(r#"{"text":"","extra":1}"#).is_err());
    }
}
