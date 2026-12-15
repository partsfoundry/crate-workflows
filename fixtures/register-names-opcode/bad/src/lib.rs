//! Fixture: an opcode named `SIZE` is refused; a size carries its unit.

pub mod block {
    /// **Size**, the command that asks the device for its size.
    pub const SIZE: u8 = 3;
}
