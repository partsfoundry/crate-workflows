//! A crate whose manifest has no unsafe_code lint.

/// Reads the first byte.
pub fn first(data: &[u8]) -> u8 {
    unsafe { *data.as_ptr() }
}
