macro_rules! s {
    (#[cfg(test)] $i:item) => { $i };
}
#[cfg(not(test))]
s! { #[cfg(test)] pub mod x; }
#[cfg(test)]
mod x;
