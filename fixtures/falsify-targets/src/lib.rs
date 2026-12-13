//! A fixture for the falsify targets selftest: a library and two binaries, each with Kani
//! harnesses and falsification patches, so a replay has to name the target a harness sits in.

// Global assembly, which Kani refuses unless the manifest sets `ignore-global-asm`.
core::arch::global_asm!(".text");

/// The larger of two bytes.
pub fn larger(a: u8, b: u8) -> u8 {
    if a > b { a } else { b }
}

/// A byte halved, rounding down.
pub fn half(a: u8) -> u8 {
    a / 2
}

/// A byte limited to 100.
pub fn clamp(a: u8) -> u8 {
    a.min(100)
}

/// The sum of two bytes, each limited to 100.
pub fn clamped_sum(a: u8, b: u8) -> u16 {
    u16::from(clamp(a)) + u16::from(clamp(b))
}

#[cfg(kani)]
mod proofs;
