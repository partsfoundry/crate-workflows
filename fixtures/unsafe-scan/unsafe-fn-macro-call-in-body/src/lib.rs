//! An `unsafe fn` whose body passes an `unsafe` block to a macro, which may write it into an item
//! that safe code can call.

/// Writes a method on `Wrapper` with the given body.
macro_rules! method {
    ($body:block) => {
        impl Wrapper {
            /// Reads through the pointer, from safe code.
            pub fn read(&self) -> u8 $body
        }
    };
}

/// A wrapper.
pub struct Wrapper(pub *const u8);

/// Not safe to call.
///
/// # Safety
///
/// None needed.
pub unsafe fn hidden() {
    method!({
        // SAFETY: none; this is the block the scan refuses.
        unsafe { *core::ptr::null::<u8>() }
    });
}
