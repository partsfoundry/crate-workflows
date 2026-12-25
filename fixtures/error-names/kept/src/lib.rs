//! Fixture: the bad type passes through its per-name exemption.

pub struct UnsupportedLink;

impl core::error::Error for UnsupportedLink {}
