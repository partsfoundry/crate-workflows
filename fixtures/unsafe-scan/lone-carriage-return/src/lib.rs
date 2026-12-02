#[cfg(test)]
mod x;
// "
#[cfg(not(test))]
pub mod x;
pub const A: &str = "";
