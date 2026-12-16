//! A fixture crate for the release's name gate.
//!
//! Every public name here carries a ratified block, so the census and the gate start green. The
//! selftest removes the second block and expects the gate to refuse that one name.
//!
//! Name: ratified 2026-12-15 (calef, crate-workflows#300).

/// The first function.
///
/// Name: ratified 2026-12-15 (calef, crate-workflows#300).
pub fn first_name() -> u8 {
    1
}

/// The second function.
///
/// Name: ratified 2026-12-15 (calef, crate-workflows#300, second).
pub fn second_name() -> u8 {
    2
}

/// A public module in its own file.
///
/// Name: ratified 2026-12-15 (calef, crate-workflows#300).
pub mod bridge;
