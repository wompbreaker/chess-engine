//! Turns the text files of the data generator into shuffled files that bullet can load.
//!
//! bullet-utils can do this too, but it shuffles differently every time and skips bad lines.

use std::{
    fs::File,
    io::{self, BufRead, BufReader, BufWriter, Write},
    path::Path,
};

use bulletformat::{BulletFormat, ChessBoard};
use oorandom::Rand64;

const SHUFFLE_SEED: u128 = 1;

fn parse(input: impl BufRead) -> io::Result<Vec<ChessBoard>> {
    let mut positions = Vec::new();
    for (index, line) in input.lines().enumerate() {
        let position = line?.parse().map_err(|error| {
            io::Error::new(
                io::ErrorKind::InvalidData,
                format!("line {}: {error}", index + 1),
            )
        })?;
        positions.push(position);
    }
    Ok(positions)
}

fn shuffle(positions: &mut [ChessBoard]) {
    let mut random = Rand64::new(SHUFFLE_SEED);
    for last in (1..positions.len()).rev() {
        positions.swap(last, random.rand_range(0..last as u64 + 1) as usize);
    }
}

/// Reads `<FEN> | <score> | <result>` lines, writes them to `binary` in a random order that is the
/// same every time, and returns them.
pub fn convert(text: &Path, binary: &Path) -> io::Result<Vec<ChessBoard>> {
    let mut positions = parse(BufReader::new(File::open(text)?))?;
    shuffle(&mut positions);
    let mut output = BufWriter::new(File::create(binary)?);
    ChessBoard::write_to_bin(&mut output, &positions)?;
    output.flush()?;
    Ok(positions)
}

#[cfg(test)]
mod tests {
    use super::*;

    const LINE: &str = "4k3/8/8/8/8/8/4P3/4K3 b - - 0 1 | 120 | 1.0\n";

    #[test]
    fn scores_and_results_are_for_the_side_to_move() {
        let positions = parse(LINE.as_bytes()).unwrap();
        assert_eq!((positions[0].score(), positions[0].result()), (-120, 0.0));
    }

    #[test]
    fn a_bad_line_is_an_error() {
        let error = parse(format!("{LINE}nonsense\n").as_bytes()).unwrap_err();
        assert!(error.to_string().starts_with("line 2"));
    }

    #[test]
    fn shuffling_keeps_every_position_and_is_repeatable() {
        let numbered = |score| ChessBoard {
            score,
            ..Default::default()
        };
        let original: Vec<_> = (0..1000).map(numbered).collect();
        let mut once = original.clone();
        let mut twice = original.clone();
        shuffle(&mut once);
        shuffle(&mut twice);
        assert_eq!(once, twice);
        assert_ne!(once, original);
        once.sort_by_key(|position| position.score);
        assert_eq!(once, original);
    }
}
