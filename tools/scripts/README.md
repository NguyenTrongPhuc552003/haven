# Haven Tools - Scripts

Helper shell scripts for building Haven and launching QEMU guests.

---

## `cross-compile.sh`

Detects or installs the AArch64 cross-compilation toolchain and runs a full
`cmake --preset arm64-qemu` build of the Haven hypervisor.

### Usage

```bash
tools/scripts/cross-compile.sh [--toolchain PATH] [--jobs N]
```

### Behaviour

1. **Toolchain detection** - checks for `aarch64-unknown-linux-gnu-gcc` or
   `aarch64-linux-gnu-gcc` on `$PATH`.  If neither is found, it attempts
   automatic installation via `apt-get` (Debian/Ubuntu) or `brew`
   (macOS/Homebrew).
2. **Build invocation** - runs:
   ```bash
   CROSS_COMPILE=<detected-prefix> cmake --preset arm64-qemu
   cmake --build build -- -j${JOBS:-$(nproc)}
   ```
3. **Artefacts** - places the hypervisor ELF at `build/haven.elf` and a flat
   binary at `build/haven.bin`.

### Options

| Flag          | Default       | Description                                                   |
| ------------- | ------------- | ------------------------------------------------------------- |
| `--toolchain` | auto-detected | Override: prefix path, e.g. `/opt/xcc/bin/aarch64-linux-gnu-` |
| `--jobs`      | `nproc`       | Parallel cmake build jobs                                      |

### Prerequisites

| Dependency                      | Minimum version | Notes                         |
| ------------------------------- | --------------- | ----------------------------- |
| `aarch64-unknown-linux-gnu-gcc` | GCC 12+         | Or any AArch64 cross-compiler |
| CMake                           | 3.22+           |                               |
| Ninja                           | 1.10+           | CMake build backend           |
| Python 3                        | 3.10+           | Used by config-gen scripts    |

---

## `qemu-run.sh`

Delegates to `scripts/qemu/qemu-run.sh`, which boots the `arm64-qemu` build
of Haven on QEMU `virt` with the two partition guests, if they are built.
It reads no configuration file and passes its arguments on unchanged.

### Usage

```bash
tools/scripts/qemu-run.sh
```

### Prerequisites

| Dependency                      | Minimum version | Notes                                          |
| ------------------------------- | --------------- | ---------------------------------------------- |
| `qemu-system-aarch64`           | QEMU 5.0+       | Earlier versions lack required GICv3 emulation |
| `aarch64-unknown-linux-gnu-gcc` | GCC 12+         | Only needed if ELF images are not pre-built    |

---

## Notes

- Both scripts are idempotent: running them multiple times is safe.
- CI cross-compiles with the CMake presets (`.github/workflows/ci.yml`); this script
  is intended for local development on macOS or non-standard Linux setups.
