//! Uses every attribute and item the lint shim supplies, in the forms real harnesses write them.
//! `script/lint` compiles this against the shim, so an attribute the shim lacks fails there.

#![allow(dead_code)]

#[kani::proof]
#[kani::unwind(4)]
fn unwound() {
    let a: u8 = kani::any();
    kani::assume(a < 4);
    kani::assert(a < 4, "a stays below the bound");
}

#[kani::proof]
#[kani::should_panic]
fn panics() {
    let a: u8 = kani::any();
    assert!(a < 3);
}

#[kani::proof]
#[kani::solver(minisat)]
fn solved() {}

fn real() -> u8 {
    1
}

fn replacement() -> u8 {
    2
}

#[kani::proof]
#[kani::stub(real, replacement)]
fn stubbed() {
    let _ = real();
}

struct Wrapped(u64);

impl kani::Arbitrary for Wrapped {
    fn any() -> Self {
        Wrapped(kani::any())
    }
}

#[kani::proof]
fn arbitrary() {
    let _ = kani::any::<Wrapped>();
}

#[kani::proof]
fn constrained() {
    let a: u8 = kani::any_where(|a: &u8| *a < 4);
    let _wrapped: Wrapped = kani::any_where(|w: &Wrapped| w.0 > 0);
    kani::cover(a == 0, "zero is reachable");
    kani::cover!(a == 1);
}
