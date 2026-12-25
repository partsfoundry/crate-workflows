//! Fixture: an error variant that opens with Multiple is refused; ProblemError passes Rule 1.

pub enum ProblemError {
    MultipleThings,
}

impl core::error::Error for ProblemError {}
