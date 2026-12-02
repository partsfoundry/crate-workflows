macro_rules! m {
    (#[cfg(test)] $($i:tt)*) => { $($i)* };
}
m!(#[cfg(test)] mod x;);
