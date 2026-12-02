#!/usr/bin/x "
#[cfg(not(test))]
pub mod x;
pub const A: &str = " ; #[cfg(test)] mod x; // ";
