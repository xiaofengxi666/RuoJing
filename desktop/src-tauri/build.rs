fn main() {
    println!("cargo:rerun-if-env-changed=RUOJING_UPDATE_ENDPOINT");
    println!("cargo:rerun-if-env-changed=RUOJING_UPDATE_PUBLIC_KEY");
    // 声明应用命令后，它们不再默认对所有页面开放，只有运行时下发的 capability 才能调用。
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(
        tauri_build::AppManifest::new().commands(&["open_path", "select_directory", "select_model_file", "open_external_url",
            "update_status", "update_source", "update_check", "update_download", "update_install"]),
    ))
    .expect("tauri build 失败");
}
