//! Fixture: a public error type that only tests define passes.

#[cfg(test)]
mod tests {
    pub struct TestLink;

    impl core::error::Error for TestLink {}
}
