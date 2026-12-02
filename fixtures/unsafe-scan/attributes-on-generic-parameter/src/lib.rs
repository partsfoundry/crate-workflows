pub fn f<#[allow(unused)] #[cfg(test)] const N: usize>(p: *const u8) -> u8 {
    unsafe { *p }
}
