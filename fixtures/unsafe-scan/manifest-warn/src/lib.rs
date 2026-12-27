//! A crate whose manifest warns on unsafe code.

/// Reads the first byte.
pub fn first(data: &[u8]) -> u8 {
    unsafe { *data.as_ptr() }
}
