fn main() {
    println!("cargo:rerun-if-changed=launcher.rc");
    println!("cargo:rerun-if-changed=../src-tauri/icons/icon.ico");
    embed_resource::compile("launcher.rc", embed_resource::NONE)
        .manifest_optional()
        .expect("failed to embed PromptBook Studio launcher resources");
}
