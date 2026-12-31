//! A bounded byte interface keeps the browser independent of native I/O and WASM glue.
use super::{Input, MAX_INPUT, measure};
use std::cell::RefCell;

thread_local! {
    static BUFFER: RefCell<Vec<u8>> = const { RefCell::new(Vec::new()) };
}

#[unsafe(no_mangle)]
pub extern "C" fn reset() {
    BUFFER.with_borrow_mut(Vec::clear);
}

#[unsafe(no_mangle)]
pub extern "C" fn append(byte: u8) {
    BUFFER.with_borrow_mut(|buffer| {
        if buffer.len() <= 4 * MAX_INPUT {
            buffer.push(byte);
        }
    });
}

#[unsafe(export_name = "measure")]
pub extern "C" fn execute() -> usize {
    BUFFER.with_borrow_mut(|buffer| {
        let Ok(text) = String::from_utf8(std::mem::take(buffer)) else {
            return 0;
        };
        let Ok(result) = measure(&Input { text }) else {
            return 0;
        };
        *buffer = serde_json::to_vec(&result).unwrap_or_default();
        buffer.len()
    })
}

#[unsafe(no_mangle)]
pub extern "C" fn read_byte(index: usize) -> u8 {
    BUFFER.with_borrow(|buffer| buffer.get(index).copied().unwrap_or_default())
}
