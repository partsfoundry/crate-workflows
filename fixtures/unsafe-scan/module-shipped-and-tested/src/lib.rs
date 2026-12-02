//! One file, declared for tests and for every other build.

#[cfg(test)]
pub mod shared;
#[cfg(not(test))]
mod shared;
