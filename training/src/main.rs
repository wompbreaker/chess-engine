//! Trains the network of docs/nnue.md on the output of tools/datagen.py.
//!
//!     cargo run --release --features cuda -- <data> <out>
//!
//! <data> has train.txt and held-out.txt. The checkpoint with the lowest error on the held-out
//! games becomes <out>/quantised.bin, and <out>/training.json has the settings and all errors.

mod data;
mod network;

use std::{error::Error, fs, path::PathBuf};

use bullet_lib::{
    game::inputs::Chess768,
    nn::optimiser::AdamW,
    trainer::{
        save::SavedFormat,
        schedule::{TrainingSchedule, TrainingSteps, lr, wdl},
        settings::LocalSettings,
    },
    value::{ValueTrainerBuilder, loader::DirectSequentialDataLoader},
};
use clap::Parser;
use network::{HIDDEN, INPUTS, Network, QA, QB, SCALE};

const BATCH_SIZE: usize = 16_384;
const START_LR: f32 = 0.001;
const FINAL_LR: f32 = 0.000_002_5;
const LOADER_THREADS: usize = 4;

#[derive(Parser)]
struct Args {
    data: PathBuf,
    out: PathBuf,
    /// How often the network sees the whole data set
    #[arg(long, default_value_t = 40, value_parser = clap::value_parser!(u16).range(2..))]
    passes: u16,
    /// Share of the game result in the target; the rest is the search score
    #[arg(long, default_value_t = 0.5)]
    wdl: f32,
}

fn main() -> Result<(), Box<dyn Error>> {
    let args = Args::parse();
    if !(0.0..=1.0).contains(&args.wdl) {
        return Err("--wdl must be from 0 to 1".into());
    }
    if args.out.exists() {
        return Err(format!("{} already exists", args.out.display()).into());
    }
    let binary = args.data.join("train.bin");
    let mut training = data::convert(&args.data.join("train.txt"), &binary)?;
    let held_out = data::convert(
        &args.data.join("held-out.txt"),
        &args.data.join("held-out.bin"),
    )?;
    println!(
        "{} training and {} held-out positions",
        training.len(),
        held_out.len()
    );
    let batches = training.len() / BATCH_SIZE;
    if batches == 0 || held_out.is_empty() {
        return Err(format!("needs {BATCH_SIZE} training positions and a held-out one").into());
    }
    // An equally large sample is enough to compare the two errors.
    training.truncate(held_out.len());
    training.shrink_to_fit();
    fs::create_dir_all(&args.out)?;

    let mut trainer = ValueTrainerBuilder::default()
        .dual_perspective()
        // clips every weight to 1.98, so that the engine's integers cannot overflow
        .optimiser(AdamW)
        .inputs(Chess768)
        .save_format(&[
            SavedFormat::id("l0w").round().quantise::<i16>(QA),
            SavedFormat::id("l0b").round().quantise::<i16>(QA),
            SavedFormat::id("l1w").round().quantise::<i16>(QB),
            SavedFormat::id("l1b").round().quantise::<i16>(QA * QB),
        ])
        .loss_fn(|output, target| output.sigmoid().squared_error(target))
        .build(|builder, own, enemy| {
            let l0 = builder.new_affine("l0", INPUTS, HIDDEN);
            let l1 = builder.new_affine("l1", 2 * HIDDEN, 1);
            l1.forward(l0.forward(own).screlu().concat(l0.forward(enemy).screlu()))
        });

    // bullet calls this a superbatch. Here it is one pass over the data, with a checkpoint each.
    let passes = usize::from(args.passes);
    let schedule = TrainingSchedule {
        net_id: "pass".to_string(),
        eval_scale: SCALE as f32,
        steps: TrainingSteps {
            batch_size: BATCH_SIZE,
            batches_per_superbatch: batches,
            start_superbatch: 1,
            end_superbatch: passes,
        },
        wdl_scheduler: wdl::ConstantWDL { value: args.wdl },
        lr_scheduler: lr::CosineDecayLR {
            initial_lr: START_LR,
            final_lr: FINAL_LR,
            final_superbatch: passes,
        },
        save_rate: 1,
    };
    let settings = LocalSettings {
        threads: LOADER_THREADS,
        test_set: None, // not implemented in bullet, hence the check below
        output_directory: args.out.to_str().ok_or("the output path is not UTF-8")?,
        batch_queue_size: 64,
    };
    let binary = binary.to_str().ok_or("the data path is not UTF-8")?;
    trainer.run(
        &schedule,
        &settings,
        &DirectSequentialDataLoader::new(&[binary]),
    );

    println!("pass  training error  held-out error");
    let mut errors = Vec::new();
    let mut best = (f64::INFINITY, Vec::new(), 0);
    for pass in 1..=passes {
        let bytes = fs::read(args.out.join(format!("pass-{pass}/quantised.bin")))?;
        let network = Network::parse(&bytes)?;
        let error = network.error(&training, args.wdl);
        let held_out_error = network.error(&held_out, args.wdl);
        println!("{pass:4}  {error:14.6}  {held_out_error:14.6}");
        errors.push(format!("    [{error:.6}, {held_out_error:.6}]"));
        if held_out_error < best.0 {
            best = (held_out_error, bytes, pass);
        }
    }
    let (_, bytes, pass) = best;
    println!("pass {pass} has the lowest held-out error");
    fs::write(args.out.join("quantised.bin"), bytes)?;
    let summary = format!(
        "{{\n  \"passes\": {passes},\n  \"wdl\": {},\n  \"batch_size\": {BATCH_SIZE},\n  \
         \"batches_per_pass\": {batches},\n  \"start_lr\": {START_LR},\n  \
         \"final_lr\": {FINAL_LR},\n  \"best_pass\": {pass},\n  \
         \"training_and_held_out_errors\": [\n{}\n  ]\n}}\n",
        args.wdl,
        errors.join(",\n"),
    );
    fs::write(args.out.join("training.json"), summary)?;
    Ok(())
}
