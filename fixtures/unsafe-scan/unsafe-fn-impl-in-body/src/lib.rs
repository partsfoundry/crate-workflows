//! An `unsafe fn` whose body holds an `impl`, whose method any safe code can call.

/// A wrapper.
pub struct Wrapper(pub *const u8);

/// Not safe to call.
///
/// # Safety
///
/// None needed.
pub unsafe fn hidden() {
    impl Wrapper {
        /// Reads through the pointer, from safe code.
        pub fn read(&self) -> u8 {
            // SAFETY: none; this is the method the scan refuses.
            unsafe { *self.0 }
        }
    }
}
