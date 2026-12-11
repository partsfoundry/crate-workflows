//! A macro that writes an `unsafe fn` and a safe function beside it.

macro_rules! reader {
    ($name:ident) => {
        /// Not safe to call.
        pub unsafe fn $name(pointer: *const u8) -> u8 {
            // SAFETY: the caller promises one readable byte.
            unsafe { *pointer }
        }
    };
}

reader!(raw);
