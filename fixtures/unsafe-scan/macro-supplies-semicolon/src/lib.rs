macro_rules! m {
    ($($i:tt)*) => { $($i)*; };
}
#[cfg(not(test))]
m!(pub mod x);
#[cfg(test)]
mod x;
