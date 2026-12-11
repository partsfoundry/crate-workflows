//! Calls the safe parser only. The word unsafe in a comment does not count.

#![no_main]

libfuzzer_sys::fuzz_target!(|data: &[u8]| {
    let _ = unsafe_fn_only::length(data);
});
