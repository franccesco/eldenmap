use std::{env, fs, path::Path};
fn main() {
    let a: Vec<String> = env::args().collect();
    let out = Path::new(&a[1]);
    for p in &a[2..] {
        let b = fs::read(p).unwrap();
        let usz = u32::from_be_bytes(b[0x1C..0x20].try_into().unwrap()) as usize;
        let csz = u32::from_be_bytes(b[0x20..0x24].try_into().unwrap()) as usize;
        let mut d = vec![0u8; usz];
        let mut ex = oozextract::Extractor::new();
        match ex.read_from_slice(&b[0x4C..0x4C + csz], &mut d) {
            Ok(_) => {
                let name = Path::new(p).file_stem().unwrap();
                fs::write(out.join(name), &d).unwrap();
            }
            Err(e) => eprintln!("{p}: {e:?}"),
        }
    }
}
