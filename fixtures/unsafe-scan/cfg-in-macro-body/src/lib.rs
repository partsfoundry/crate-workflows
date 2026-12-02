macro_rules! m {
    ($($i:item)*) => { #[cfg(test)] $($i)* };
}
pub mod x;
