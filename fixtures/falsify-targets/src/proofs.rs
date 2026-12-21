//! The library's harnesses.

use crate::{clamp, clamped_sum, half, larger};

/// The larger of two bytes is at least both.
/// Falsification: replayable `falsifications/proofs.larger_is_at_least_both.patch`, `falsifications/proofs.larger_is_at_least_both.returns_a.patch`
#[kani::proof]
fn larger_is_at_least_both() {
    let a: u8 = kani::any();
    let b: u8 = kani::any();
    let m = larger(a, b);
    assert!(m >= a && m >= b);
}

/// Only an aarch64 host compiles this harness.
/// Falsification: replayable `falsifications/proofs.half_never_grows_on_aarch64.patch`
#[cfg(target_arch = "aarch64")]
#[kani::proof]
fn half_never_grows_on_aarch64() {
    let a: u8 = kani::any();
    assert!(half(a) <= a);
}

/// A stub stands in for the clamp.
fn clamp_stub(a: u8) -> u8 {
    if a > 100 { 100 } else { a }
}

/// A clamped sum never exceeds twice the limit.
/// Falsification: replayable `falsifications/proofs.clamped_sum_is_bounded.patch`
#[kani::proof]
#[kani::stub(clamp, clamp_stub)]
fn clamped_sum_is_bounded() {
    let a: u8 = kani::any();
    let b: u8 = kani::any();
    assert!(clamped_sum(a, b) <= 200);
}
