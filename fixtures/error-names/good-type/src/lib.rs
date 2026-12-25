//! Fixture: a public error type whose name ends in Error passes.

pub struct UnsupportedLinkError;

impl core::error::Error for UnsupportedLinkError {}
