#[cfg(test)]
mod x;
macro_rules! m {
    ($($t:tt)*) => {};
}
m!('ér"\" ; ");
#[cfg(not(test))]
pub mod x;
pub const A: &str = "";
