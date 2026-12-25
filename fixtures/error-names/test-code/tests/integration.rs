//! Fixture: a public error type under tests/ is test code and passes.

pub struct IntegrationLink;

impl core::error::Error for IntegrationLink {}
