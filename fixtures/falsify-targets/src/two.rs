//! The binary `two`: a harness whose name is also in the other binary.

/// A byte doubled without overflow.
fn widen(a: u8) -> u16 {
    u16::from(a) * 2
}

fn main() {
    let _ = widen(1);
}

#[cfg(kani)]
mod proofs {
    use super::widen;

    /// A doubled byte is at least the byte.
    /// Falsification: replayable `falsifications/two.proofs.the_same_name.patch`
    #[kani::proof]
    fn the_same_name() {
        let a: u8 = kani::any();
        assert!(widen(a) >= u16::from(a));
    }
}
