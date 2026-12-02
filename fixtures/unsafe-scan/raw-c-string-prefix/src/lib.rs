#[cfg(test)]
mod x;
macro_rules! m {
    ($($t:tt)*) => {};
}
m!(cr"\" ; ");
#[cfg(not(test))]
pub mod x;
pub const A: &str = "";
