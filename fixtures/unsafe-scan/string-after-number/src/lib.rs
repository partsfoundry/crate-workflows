#[cfg(test)]
mod x;
macro_rules! m {
    ($($t:tt)*) => {};
}
m!(1" ");
#[cfg(not(test))]
pub mod x;
pub const A: &str = "";
