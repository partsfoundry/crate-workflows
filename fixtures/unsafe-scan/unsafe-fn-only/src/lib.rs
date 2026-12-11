//! A parser over a slice, and one raw-pointer constructor that only `unsafe` code can call.

/// Reads the length word at the front of the blob.
pub fn length(data: &[u8]) -> Option<u32> {
    Some(u32::from_be_bytes(data.get(..4)?.try_into().ok()?))
}

/// Reads a blob from a pointer.
///
/// # Safety
///
/// The pointer is valid for reads of the length its first word states.
pub unsafe fn from_pointer<'a>(pointer: *const u8) -> Option<&'a [u8]> {
    // SAFETY: the caller promises four readable bytes.
    let head = unsafe { core::slice::from_raw_parts(pointer, 4) };
    let total = length(head)? as usize;
    // SAFETY: the caller promises the whole blob is readable.
    Some(unsafe { core::slice::from_raw_parts(pointer, total) })
}

/// A method only `unsafe` code can call, declared without a body.
pub trait Raw {
    /// Not safe to call.
    unsafe fn raw(&self) -> u8;
}

/// Reads through an ABI the caller names.
///
/// # Safety
///
/// The pointer is valid for one read.
pub unsafe extern "C" fn first(pointer: *const u8) -> u8 {
    // SAFETY: the caller promises one readable byte.
    unsafe { *pointer }
}
