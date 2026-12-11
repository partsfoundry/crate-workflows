//! An `unsafe fn`, and a safe function that holds an `unsafe` block a fuzz target can reach.

/// Not safe to call.
///
/// # Safety
///
/// The pointer is valid for one read.
pub unsafe fn raw(pointer: *const u8) -> u8 {
    // SAFETY: the caller promises one readable byte.
    unsafe { *pointer }
}

/// Reads the first byte.
pub fn first(data: &[u8]) -> u8 {
    // SAFETY: none; this is the block the scan refuses.
    unsafe { raw(data.as_ptr()) }
}
