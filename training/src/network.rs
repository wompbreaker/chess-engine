//! The quantised network, computed with the engine's integer arithmetic (src/eval/nnue_network.cpp).

use std::thread;

use bullet_lib::game::inputs::{Chess768, SparseInputType};
use bulletformat::{BulletFormat, ChessBoard};

pub const INPUTS: usize = 768;
pub const HIDDEN: usize = 128;
pub const QA: i16 = 255;
pub const QB: i16 = 64;
pub const SCALE: i32 = 400;

const WEIGHTS: usize = (INPUTS + 1) * HIDDEN + 2 * HIDDEN + 1;

pub struct Network {
    /// In the order of the file: first layer weights and biases, output weights and bias.
    weights: Vec<i16>,
}

impl Network {
    /// Reads the contents of `quantised.bin`.
    pub fn parse(bytes: &[u8]) -> Result<Self, String> {
        let size = (2 * WEIGHTS).next_multiple_of(64);
        if bytes.len() != size {
            return Err(format!("expected {size} bytes, got {}", bytes.len()));
        }
        let weights = bytes[..2 * WEIGHTS].chunks_exact(2);
        Ok(Self {
            weights: weights.map(|b| i16::from_le_bytes([b[0], b[1]])).collect(),
        })
    }

    /// The score in centipawns for the side to move.
    pub fn evaluate(&self, position: &ChessBoard) -> i32 {
        let (features, rest) = self.weights.split_at(INPUTS * HIDDEN);
        let (biases, output) = rest.split_at(HIDDEN);
        let mut views = [[0i16; HIDDEN]; 2];
        for view in &mut views {
            view.copy_from_slice(biases);
        }
        Chess768.map_features(position, |own, enemy| {
            for (view, feature) in views.iter_mut().zip([own, enemy]) {
                let added = &features[feature * HIDDEN..][..HIDDEN];
                for (value, weight) in view.iter_mut().zip(added) {
                    *value += weight;
                }
            }
        });
        let sum: i32 = (views.iter().flatten().zip(output))
            .map(|(&value, &weight)| {
                let value = i32::from(value.clamp(0, QA));
                value * value * i32::from(weight)
            })
            .sum();
        let scaled = i64::from(sum / i32::from(QA) + i32::from(output[2 * HIDDEN]));
        (scaled * i64::from(SCALE) / (i64::from(QA) * i64::from(QB))) as i32
    }

    /// The mean squared error over `positions`, with the same target as in training.
    pub fn error(&self, positions: &[ChessBoard], wdl: f32) -> f64 {
        let part = |positions: &[ChessBoard]| -> f64 {
            let squared = positions.iter().map(|position| {
                let output = 1.0 / (1.0 + (-self.evaluate(position) as f32 / SCALE as f32).exp());
                let target = position.blended_result(wdl, 1.0 / SCALE as f32);
                f64::from(output - target).powi(2)
            });
            squared.sum()
        };
        let threads = thread::available_parallelism().map_or(1, usize::from);
        let size = positions.len().div_ceil(threads).max(1);
        let sum: f64 = thread::scope(|scope| {
            let parts: Vec<_> = positions
                .chunks(size)
                .map(|chunk| scope.spawn(move || part(chunk)))
                .collect();
            parts.into_iter().map(|part| part.join().unwrap()).sum()
        });
        sum / positions.len() as f64
    }
}
