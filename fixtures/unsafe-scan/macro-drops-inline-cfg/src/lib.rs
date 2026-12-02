macro_rules! s {
    (# $a:tt $($i:tt)*) => { $($i)* };
}
s! { #[cfg(test)] pub mod x { pub unsafe fn f() {} } }
