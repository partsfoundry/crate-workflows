//! Fixture: error variants that do not open with Multiple pass.

pub enum ProblemError {
    DuplicateThings,
    TooManyThings,
}

impl core::error::Error for ProblemError {}
