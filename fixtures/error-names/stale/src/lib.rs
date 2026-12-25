//! Fixture: an exemption entry for a name the rules accept must fail as stale.

pub struct UnsupportedLinkError;

impl core::error::Error for UnsupportedLinkError {}
