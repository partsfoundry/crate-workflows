//! Calls the raw-pointer constructor, so a crash may be a memory-safety flaw.

#![no_main]

libfuzzer_sys::fuzz_target!(|data: &[u8]| {
    // SAFETY: none; this is the target the scan refuses.
    let _ = unsafe { unsafe_fn_only::from_pointer(data.as_ptr()) };
});
