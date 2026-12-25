//! A size that fits a 64-bit `usize` and wraps a 32-bit one, for the selftest of
//! `helpers/tests-32-bit.sh`. The test passes on a 64-bit host and must fail on the 32-bit target.

/// The bytes that `blocks` blocks of `block_bytes` bytes hold.
pub fn size_bytes(blocks: u32, block_bytes: u32) -> usize {
    blocks as usize * block_bytes as usize
}

#[cfg(test)]
mod tests {
    #[test]
    fn eight_gibibytes_is_counted_whole() {
        assert_eq!(super::size_bytes(1 << 20, 1 << 13) as u64, 1 << 33);
    }
}
