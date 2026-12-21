use std::{env, path::PathBuf};

fn main() {
    let headers = "../../../dsp/include";
    println!("cargo:rerun-if-changed={headers}");
    println!("cargo:rerun-if-changed=src/stretch.cpp");
    let mut build = cc::Build::new();
    build
        .cpp(true)
        .std("c++17")
        .opt_level(2)
        .include(headers)
        .include(format!("{headers}/linear/include"))
        .file("src/stretch.cpp");

    let target = env::var("TARGET").unwrap();
    if target.ends_with("-msvc") {
        build.flag("/EHsc").define("_USE_MATH_DEFINES", None);
    }
    // LLVM-MinGW supplies libc++ instead of libstdc++. Bundle its static archives
    // so the executable also runs outside a developer shell.
    let mut llvm_mingw = false;
    if target.ends_with("-windows-gnu") {
        let compiler = build.get_compiler();
        let output = compiler
            .to_command()
            .arg("-print-file-name=libc++.a")
            .output()
            .expect("locate MinGW C++ libraries");
        let archive = PathBuf::from(String::from_utf8_lossy(&output.stdout).trim());
        if compiler.is_like_clang() && archive.is_file() {
            llvm_mingw = true;
            // Keep llvm-mingw's CRT search directory out of the link.
            // Otherwise it overrides Rust's self-contained GNU start files.
            let out = PathBuf::from(env::var_os("OUT_DIR").unwrap());
            for lib in ["libc++.a", "libunwind.a"] {
                std::fs::copy(archive.with_file_name(lib), out.join(lib)).unwrap();
            }
            build.cpp_link_stdlib(None);
        }
    }
    build.compile("voxora_stretch");
    if llvm_mingw {
        println!("cargo:rustc-link-lib=static=c++");
        println!("cargo:rustc-link-lib=static=unwind");
    }
}
