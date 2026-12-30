mod capture;
mod desktop;
mod uia;
const DEEP: u8 = 1;
const COMPOSER: u8 = 2;
const PROGRESS: u8 = 4;
fn main() {
    if capture::run().is_err() {
        std::process::exit(1);
    }
}
