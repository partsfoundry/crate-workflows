//! A crate whose manifest forbids unsafe code.

/// Reads the first byte.
pub fn first(data: &[u8]) -> u8 {
    unsafe { *data.as_ptr() }
}
