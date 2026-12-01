// include_dir embeds the shared Python assets. Track additions and removals too.
fn main() {
    println!("cargo:rerun-if-changed=src/makeghrepo/langs");
    println!("cargo:rerun-if-changed=src/makeghrepo/templates/project");
}
