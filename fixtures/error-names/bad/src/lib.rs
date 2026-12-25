//! Fixture: a public error type whose name does not end in Error is refused.

pub struct UnsupportedLink;

impl core::error::Error for UnsupportedLink {}
