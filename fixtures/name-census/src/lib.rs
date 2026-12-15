//! A fixture crate for the name census.
//!
//! Every item here exists to be read by `helpers/name_census_json.py --selftest --require-live`.
//! The items above a `pub` boundary are in the census; the ones behind a private module, a
//! `pub(crate)`, a `#[doc(hidden)]`, a private type or `#[cfg(test)]` are not. The names are
//! deliberately plain: the point is the boundary, not the vocabulary.

#![allow(dead_code)]

/// A name every walk must list.
pub fn top_level() -> u8 {
    0
}

/// A private function: no client can write it.
fn private_function() {}

mod private_module {
    /// Public inside a private module, and not re-exported, so no client can write it.
    pub struct PrivateModuleStruct;
}

/// Visible to this crate only: not a client's name.
pub(crate) fn crate_visible() {}

/// Hidden from the rendered documentation, and absent from the artifact.
#[doc(hidden)]
pub fn hidden_item() {}

/// A public struct with one public field and one private field.
pub struct PublicStruct {
    /// A client constructs and reads this field.
    pub public_field: u8,
    private_field: u8,
}

impl PublicStruct {
    /// An associated constant on a public type.
    pub const ASSOCIATED_CONSTANT: u8 = 1;

    /// A method on a public type.
    pub fn visible_method(&self) -> u8 {
        self.private_field
    }

    /// A private method beside a public one.
    fn private_method(&self) {}
}

/// A private struct with a public field: the field is not reachable either.
struct PrivateStruct {
    pub visible_field: u8,
}

impl PrivateStruct {
    /// A public method on a private type: not a client's name.
    pub fn private_method(&self) {}
}

/// A public trait: its required and provided items are part of its surface.
pub trait PublicTrait {
    /// An associated type a client names when it implements the trait.
    type Required;

    /// An associated constant a client names when it implements the trait.
    const REQUIRED_CONSTANT: u8;

    /// A required method.
    fn required_method(&self);

    /// A provided method.
    fn provided_method(&self) {}
}

impl PublicTrait for PublicStruct {
    type Required = u8;
    const REQUIRED_CONSTANT: u8 = 2;

    /// A trait impl's method: the trait owns the name, not this impl.
    fn required_method(&self) {}
}

/// An enum whose every variant is a name.
pub enum PublicEnum {
    /// A unit variant.
    First,
    /// A struct variant with a named field.
    Second {
        /// The field a client names.
        value: u8,
    },
    /// A tuple variant whose field has no name.
    Third(u8),
}

mod inner {
    pub struct Renamed;
    pub struct Kept;
}

mod glob_module {
    pub struct Globbed;
}

pub use inner::Kept;
pub use inner::Renamed as BetterName;
pub use glob_module::*;

/// A constant a client can write.
pub const PUBLIC_CONSTANT: u8 = 3;

/// A static a client can write.
pub static PUBLIC_STATIC: u8 = 4;

/// A type alias a client can write.
pub type PublicAlias = u8;

/// A union a client can write; its public fields are names too.
pub union PublicUnion {
    pub first: u8,
    pub second: u16,
}

/// A public module whose public function is a name with the module in its path.
pub mod public_module {
    /// A function below one module.
    pub fn nested() {}
}

/// A name emitted by a macro at its invocation.
macro_rules! builtins {
    () => {
        /// Emitted at the invocation below.
        pub const BUILTINS: u8 = 5;
    };
}

builtins!();

/// A name behind a feature the live case enables with `--all-features`.
#[cfg(feature = "extra")]
pub fn feature_item() {}

#[cfg(test)]
mod tests {
    /// A test-only name: the build the census reads never compiles it.
    pub fn test_only() {}
}
