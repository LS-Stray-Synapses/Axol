#!/usr/bin/env python3
"""axol: set up, start and stop Axol's containers on any machine.

Run it through ./axol from the repo root. It needs only Python 3 (no packages),
so it works before anything else is installed.

    ./axol setup        check this machine and write .env (asks, with defaults)
    ./axol doctor       check only
    ./axol start        start Axol and wait until it's ready
    ./axol stop         stop it (your data stays)
    ./axol status       what's running
    ./axol logs [name]  follow the logs (Ctrl+C stops watching, not Axol)
    ./axol rebuild      rebuild the images after changing code, then start
    ./axol model        download the model (resumable) and check its fingerprint
    ./axol update       get the latest code (git pull) and rebuild only if needed
    ./axol autostart on|off   start Axol when this machine boots

Why each piece exists: docs/Architecture/Containers.md
"""

import argparse
import hashlib
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
ENV_FILE = REPO / ".env"
HOME = Path.home()
STORAGE_CONF = HOME / ".config" / "containers" / "storage.conf"
UNIT_FILE = HOME / ".config" / "systemd" / "user" / "axol.service"
LAUNCHER_UNIT = HOME / ".config" / "systemd" / "user" / "axol-launcher.service"
SANDBOX_IMAGE = "localhost/axol-sandbox:latest"

# The model image is built on CUDA 13.2.1, so the driver must support at least 13.2.
MIN_DRIVER_CUDA = (13, 2)
# Building the model image the first time needs this much free space (GB).
MIN_FREE_GB = 15

# Models ./axol can download, pinned by SHA-256 like everything else from outside.
# (Values from Hugging Face's file listing; checked against a local download.)
KNOWN_MODELS = {
    "Ternary-Bonsai-2-27B-PQ2_0.gguf": (
        "https://huggingface.co/prism-ml/Ternary-Bonsai-2-27B-gguf/resolve/main/Ternary-Bonsai-2-27B-PQ2_0.gguf",
        "3907dc1658db1f78a9826bf8d5bcb8dc65db0d466388937af57f2294fae62ec1",
        7206168928,
    ),
}

# The NVIDIA Container Toolkit, from NVIDIA's signed apt repository (their install guide:
# https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html).
TOOLKIT_INSTALL = (
    "curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | "
    "sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg && "
    "curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | "
    "sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | "
    "sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list && "
    "sudo apt-get update && sudo apt-get install -y nvidia-container-toolkit"
)

# Every setting in .env: (name, question, default). The defaults suit most machines.
SETTINGS = [
    ("AXOL_WORKSPACE_PATH", "Folder for your files (the agent reads and writes here)", str(HOME / "Axol-workspace")),
    ("AXOL_DATA_PATH", "Folder for Axol's chats and memory", str(HOME / ".local/share/axol")),
    ("AXOL_MODELS_PATH", "Folder that holds the model file (mounted read-only)", str(HOME / "Models/Bonsai-27B")),
    ("AXOL_MODEL_FILE", "Model file name inside that folder", "Ternary-Bonsai-2-27B-PQ2_0.gguf"),
    ("AXOL_PORT", "Port on this machine for the UI", "8000"),
    ("AXOL_GPU", "GPU to use (from `nvidia-ctk cdi list`)", "nvidia.com/gpu=0"),
    ("AXOL_CUDA_ARCH", "GPU architecture to compile for (detected)", "120"),
    ("AXOL_CTX_SIZE", "Context size in tokens (8192 fits 8 GB; more VRAM allows more)", "8192"),
    ("AXOL_MESHNET_ADDRESS", "Meshnet address to listen on too (empty = only this machine)", ""),
]
# Settings that may be empty.
OPTIONAL_SETTINGS = {"AXOL_MESHNET_ADDRESS"}
# NordVPN Meshnet (like Tailscale) gives each device an address in this range.
MESHNET_RANGE = ipaddress.ip_network("100.64.0.0/10")


# --------------------------------------------------------------------------- pure helpers (tested)

def cuda_arch(compute_cap: str) -> str:
    """nvidia-smi's compute capability ("12.0", "8.6") → CMake's architecture ("120", "86")."""
    major, _, minor = compute_cap.strip().partition(".")
    if not major.isdigit() or not (minor or "0").isdigit():
        raise ValueError(f"not a compute capability: {compute_cap!r}")
    return f"{major}{minor or '0'}"


def driver_cuda_version(nvidia_smi_output: str) -> tuple[int, int] | None:
    """The newest CUDA the driver supports, from `nvidia-smi`'s header ("CUDA Version: 13.2")."""
    m = re.search(r"CUDA (?:UMD )?Version:\s*(\d+)\.(\d+)", nvidia_smi_output)
    return (int(m.group(1)), int(m.group(2))) if m else None


def read_env(path: Path) -> dict[str, str]:
    """NAME=value lines; comments and blank lines are skipped."""
    values: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                name, _, value = line.partition("=")
                values[name.strip()] = value.strip()
    return values


def env_text(values: dict[str, str]) -> str:
    lines = [
        "# Written by ./axol setup. Run it again to change these, or edit by hand.",
        "# Never committed (.gitignore) and never copied into an image (.containerignore).",
        "",
    ]
    for name, question, _ in SETTINGS:
        lines += [f"# {question}", f"{name}={values[name]}", ""]
    extra = {k: v for k, v in values.items() if k not in {s[0] for s in SETTINGS}}
    if extra:
        lines.append("# Other settings")
        lines += [f"{k}={v}" for k, v in extra.items()]
    return "\n".join(lines).rstrip() + "\n"


# Changes under these paths end up inside an image, so they need a rebuild.
IMAGE_INPUTS = ("deploy/llama/", "deploy/harness/", "deploy/sandbox/", "web/", "modules/", "plugins/",
                "mock_server.py", "requirements.txt", ".containerignore", "compose.yaml")
# The launcher runs on the host from these files (it imports read_env from axolctl.py),
# so a change to them needs a restart of the launcher, not a new image.
LAUNCHER_INPUTS = ("deploy/launcher/", "deploy/axolctl.py")


def touches(changed: list[str], inputs: tuple[str, ...]) -> bool:
    return any(f == p or f.startswith(p) for f in changed for p in inputs)


def needs_rebuild(changed: list[str]) -> bool:
    """True when any changed file is part of an image (docs and tests aren't)."""
    return touches(changed, IMAGE_INPUTS)


def needs_launcher_restart(changed: list[str]) -> bool:
    return touches(changed, LAUNCHER_INPUTS)


def meshnet_addresses(ip_output: str) -> list[str]:
    """IPv4 addresses in the Meshnet range, from `ip -4 -o addr show`."""
    found = []
    for m in re.finditer(r"\binet (\d+\.\d+\.\d+\.\d+)/", ip_output):
        if ipaddress.ip_address(m.group(1)) in MESHNET_RANGE:
            found.append(m.group(1))
    return found


def missing_settings(env: dict[str, str]) -> list[str]:
    return [name for name, _, _ in SETTINGS if name not in OPTIONAL_SETTINGS and not env.get(name)]


def storage_moved(xdg_data_home: str | None, home: Path, storage_conf_exists: bool) -> bool:
    """True when Podman would keep its storage somewhere unusual (a snap app's XDG_DATA_HOME)
    and nothing pins it: systemd, other terminals and the health checks would look elsewhere."""
    if storage_conf_exists or not xdg_data_home:
        return False
    return Path(xdg_data_home) != home / ".local" / "share"


def storage_conf_text(home: Path, uid: int) -> str:
    return (
        "# Keep Podman's images and containers in one place, whoever starts Podman.\n"
        "# (Snap apps like VSCodium change XDG_DATA_HOME, which otherwise moves this.)\n"
        "[storage]\n"
        'driver = "overlay"\n'
        f'graphroot = "{home}/.local/share/containers/storage"\n'
        f'runroot = "/run/user/{uid}/containers"\n'
    )


def unit_text(repo: Path, compose: str, wait_for: str = "") -> str:
    """A systemd user service that starts Axol at boot. With a Meshnet address, it first
    waits (up to 2 minutes) for that address to exist, because Meshnet may connect after
    Axol tries to start; if it still fails, systemd tries again every 30 seconds."""
    wait = ""
    if wait_for:
        wait = (f"ExecStartPre=/bin/sh -c 'for i in $(seq 60); do "
                f"ip -4 -o addr show | grep -q \" {wait_for}/\" && exit 0; sleep 2; done; exit 0'\n")
    return (
        "[Unit]\n"
        "Description=Axol (model + harness containers)\n"
        "Wants=network-online.target\n"
        "After=network-online.target\n"
        "Wants=axol-launcher.service\n"
        "After=axol-launcher.service\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        "RemainAfterExit=yes\n"
        f"WorkingDirectory={repo}\n"
        f"{wait}"
        f"ExecStart={compose} up -d\n"
        f"ExecStop={compose} down\n"
        "Restart=on-failure\n"
        "RestartSec=30\n"
        "TimeoutStartSec=600\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def launcher_unit_text(repo: Path, python: str) -> str:
    """A systemd user service for the launcher, the one part of Axol that starts containers.
    It runs on the host, outside every container, with the system's Python (stdlib only)."""
    return (
        "[Unit]\n"
        "Description=Axol launcher (starts a sandbox for each job)\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"WorkingDirectory={repo}\n"
        "ExecStartPre=/bin/mkdir -p -m 0700 %t/axol\n"
        f"ExecStart={python} {repo}/deploy/launcher/launcher.py\n"
        "ExecStopPost=/usr/bin/podman rm -f -t 0 --filter label=axol.job\n"
        "Restart=on-failure\n"
        "RestartSec=5\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def launcher_socket() -> Path:
    """Where the launcher listens. launcher.py asks this too, so the two can't disagree."""
    runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return Path(runtime) / "axol" / "launcher.sock"


def launcher_answers(path: Path, timeout: float = 2) -> bool:
    """True when the launcher listens at path. It answers a line that isn't a start
    request with {"error": ...}, which is all we need to know it's there."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(str(path))
            s.sendall(b"are you there?\n")
            reply = json.loads(s.makefile("rb").readline())
    except (OSError, ValueError):
        return False
    return isinstance(reply, dict) and "error" in reply


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def download(url: str, dest: Path, sha256: str, size: int | None = None, progress=None) -> None:
    """Download to dest.part, resuming a partial file, then check the fingerprint and
    rename. A file that doesn't match is deleted, never kept."""
    part = dest.with_name(dest.name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    have = part.stat().st_size if part.exists() else 0
    request = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
    with urllib.request.urlopen(request, timeout=60) as response:
        if have and response.status != 206:  # the server ignored the resume: start over
            have = 0
        with part.open("ab" if have else "wb") as f:
            while block := response.read(1 << 20):
                f.write(block)
                have += len(block)
                if progress:
                    progress(have, size)
    actual = sha256_of(part)
    if actual != sha256:
        part.unlink()
        raise ValueError(f"fingerprint mismatch for {dest.name}: got {actual}, expected {sha256}")
    part.rename(dest)


# --------------------------------------------------------------------------- checks

@dataclass
class Check:
    name: str
    ok: bool | None  # True = fine, False = must fix, None = warning
    detail: str = ""
    fix: str = ""


def run(cmd: list[str], timeout: int = 30) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return subprocess.CompletedProcess(cmd, 127, "", str(e))


def checks(env: dict[str, str]) -> list[Check]:
    out: list[Check] = []

    # Podman, rootless, compose
    if shutil.which("podman"):
        rootless = run(["podman", "info", "--format", "{{.Host.Security.Rootless}}"]).stdout.strip()
        out.append(Check("Podman, rootless", rootless == "true", f"rootless={rootless or '?'}",
                         "run Podman as your normal user, never with sudo"))
    else:
        out.append(Check("Podman", False, "not installed", "sudo apt install podman"))
    out.append(Check("podman-compose", bool(shutil.which("podman-compose")), "",
                     "sudo apt install podman-compose"))

    # Groups that are root without a password
    groups = run(["id", "-nG"]).stdout.split()
    risky = [g for g in ("docker", "lxd") if g in groups]
    out.append(Check("No root-equivalent groups", None if risky else True,
                     f"you're in: {', '.join(risky)}" if risky else "",
                     " ; ".join(f"sudo gpasswd -d $USER {g}" for g in risky) + " (then log out and in)" if risky else ""))

    # Spare user IDs for rootless containers
    user = os.environ.get("USER", "")
    subuid = Path("/etc/subuid").read_text() if Path("/etc/subuid").exists() else ""
    out.append(Check("Spare user IDs (/etc/subuid)", any(l.startswith(f"{user}:") for l in subuid.splitlines()),
                     "", f"sudo usermod --add-subuids 100000-165535 --add-subgids 100000-165535 {user}"))

    # Podman storage pinned when a snap app moved it
    moved = storage_moved(os.environ.get("XDG_DATA_HOME"), HOME, STORAGE_CONF.exists())
    out.append(Check("Podman storage in one place", None if moved else True,
                     "XDG_DATA_HOME points into a snap folder" if moved else "",
                     "./axol setup writes ~/.config/containers/storage.conf"))

    # GPU, driver, container toolkit
    smi = run(["nvidia-smi"])
    if smi.returncode == 0:
        version = driver_cuda_version(smi.stdout)
        ok = version is not None and version >= MIN_DRIVER_CUDA
        need = ".".join(map(str, MIN_DRIVER_CUDA))
        out.append(Check(f"NVIDIA driver supports CUDA ≥ {need}", ok,
                         f"supports {'.'.join(map(str, version))}" if version else "unknown",
                         "update the NVIDIA driver (sudo ubuntu-drivers install)"))
    else:
        out.append(Check("NVIDIA GPU and driver", False, "nvidia-smi not working",
                         "install the NVIDIA driver (sudo ubuntu-drivers install)"))
    if shutil.which("nvidia-ctk"):
        cdi = run(["nvidia-ctk", "cdi", "list"]).stdout
        gpu = env.get("AXOL_GPU", "nvidia.com/gpu=0")
        out.append(Check(f"GPU visible to containers ({gpu})", gpu in cdi, "",
                         "sudo nvidia-ctk cdi generate --output=/etc/cdi/nvidia.yaml"))
    else:
        out.append(Check("NVIDIA Container Toolkit", False, "nvidia-ctk not installed", TOOLKIT_INSTALL))

    # Settings, folders, model
    missing = missing_settings(env)
    out.append(Check("Settings (.env)", not missing, f"missing: {', '.join(missing)}" if missing else "",
                     "./axol setup"))
    for name in ("AXOL_WORKSPACE_PATH", "AXOL_DATA_PATH"):
        if env.get(name):
            out.append(Check(f"Folder {env[name]}", Path(env[name]).is_dir(), "", f"mkdir -p {env[name]}"))
    if env.get("AXOL_MODELS_PATH") and env.get("AXOL_MODEL_FILE"):
        model = Path(env["AXOL_MODELS_PATH"]) / env["AXOL_MODEL_FILE"]
        out.append(Check("Model file", model.is_file(), str(model),
                         "./axol model" if env["AXOL_MODEL_FILE"] in KNOWN_MODELS
                         else f"put {env['AXOL_MODEL_FILE']} in {env['AXOL_MODELS_PATH']}"))

    # Meshnet: the address Axol should listen on must exist (Meshnet on), or it can't start
    if env.get("AXOL_MESHNET_ADDRESS"):
        here = meshnet_addresses(run(["ip", "-4", "-o", "addr", "show"]).stdout)
        addr = env["AXOL_MESHNET_ADDRESS"]
        out.append(Check(f"Meshnet address {addr} present", True if addr in here else None,
                         "" if addr in here else "Meshnet seems off, or the address changed",
                         "turn Meshnet on (nordvpn set meshnet on), or run ./axol setup again"))

    # Job sandboxes: the image they run, and the launcher that starts them
    if shutil.which("podman"):
        built = run(["podman", "image", "exists", SANDBOX_IMAGE]).returncode == 0
        out.append(Check("Sandbox image (axol-sandbox)", True if built else None,
                         "" if built else "not built yet", "./axol start builds it"))
    answering = launcher_answers(launcher_socket())
    out.append(Check("Launcher answering", True if answering else None,
                     "" if answering else "not running", "./axol start starts it "
                     "(if it won't: journalctl --user -u axol-launcher)"))

    # Disk space for the first build
    free = shutil.disk_usage(HOME).free / 1e9
    out.append(Check(f"Free disk space (≥ {MIN_FREE_GB} GB for the first build)",
                     True if free >= MIN_FREE_GB else None, f"{free:.0f} GB free", "free some space"))
    return out


def print_checks(results: list[Check]) -> bool:
    for c in results:
        mark = {True: "✓", False: "✗", None: "!"}[c.ok]
        print(f"  {mark} {c.name}" + (f"  ({c.detail})" if c.detail else ""))
        if c.ok is not True and c.fix:
            print(f"      fix: {c.fix}")
    failed = [c for c in results if c.ok is False]
    print("\nReady." if not failed else f"\n{len(failed)} thing(s) to fix before Axol can start.")
    return not failed


# --------------------------------------------------------------------------- commands

def compose(*args: str, timeout: int | None = None) -> int:
    return subprocess.run(["podman-compose", *args], cwd=REPO, timeout=timeout).returncode


def detected_arch() -> str | None:
    r = run(["nvidia-smi", "--query-gpu=compute_cap", "--format=csv,noheader"])
    try:
        return cuda_arch(r.stdout.splitlines()[0]) if r.returncode == 0 and r.stdout.strip() else None
    except ValueError:
        return None


def egress_network_args() -> list[str]:
    """podman arguments for the sandbox network. --internal means no route out."""
    return ["network", "create", "--internal", "axol-egress"]


def proxy_networks() -> list[str]:
    """Networks the proxy joins: the sandbox side, then one network with a route out.
    Never axol-internal, where the harness and the model live."""
    return ["axol-egress", "axol-outside"]


def ensure_egress_network() -> int:
    """Create axol-egress if it is missing. Repeat starts leave the existing network alone."""
    if run(["podman", "network", "exists", "axol-egress"]).returncode == 0:
        return 0
    return run(["podman", *egress_network_args()]).returncode


def cmd_setup(args) -> int:
    current = read_env(ENV_FILE)
    defaults = {name: default for name, _, default in SETTINGS}
    arch = detected_arch()
    if arch:
        defaults["AXOL_CUDA_ARCH"] = arch
    values = dict(current)
    print("Axol setup. Press Enter to keep the value in [brackets].\n")
    for name, question, _ in SETTINGS:
        if name == "AXOL_MESHNET_ADDRESS":
            values[name] = ask_meshnet(current.get(name, ""), args.yes)
            continue
        suggestion = current.get(name) or defaults[name]
        if name == "AXOL_CUDA_ARCH" and arch and current.get(name) and current[name] != arch:
            print(f"  note: this machine's GPU is {arch}, .env says {current[name]}")
        answer = "" if args.yes else input(f"{question}\n  [{suggestion}] ").strip()
        values[name] = answer or suggestion
    ENV_FILE.write_text(env_text(values), encoding="utf-8")
    print(f"\nWrote {ENV_FILE}")

    for name in ("AXOL_WORKSPACE_PATH", "AXOL_DATA_PATH"):
        Path(values[name]).mkdir(parents=True, exist_ok=True)

    if storage_moved(os.environ.get("XDG_DATA_HOME"), HOME, STORAGE_CONF.exists()):
        print("\nPodman's storage would move with this app's XDG_DATA_HOME (a snap app).")
        answer = "y" if args.yes else input(f"Pin it in {STORAGE_CONF}? [Y/n] ").strip().lower()
        if answer in ("", "y", "yes"):
            STORAGE_CONF.parent.mkdir(parents=True, exist_ok=True)
            STORAGE_CONF.write_text(storage_conf_text(HOME, os.getuid()), encoding="utf-8")
            print(f"Wrote {STORAGE_CONF}")

    model = Path(values["AXOL_MODELS_PATH"]) / values["AXOL_MODEL_FILE"]
    if not model.is_file() and values["AXOL_MODEL_FILE"] in KNOWN_MODELS:
        size_gb = KNOWN_MODELS[values["AXOL_MODEL_FILE"]][2] / 1e9
        answer = "n" if args.yes else input(f"\nThe model isn't here yet. Download it now ({size_gb:.1f} GB)? [Y/n] ").strip().lower()
        if answer in ("", "y", "yes"):
            cmd_model(args)
        else:
            print("Later: ./axol model")

    install_launcher()
    print(f"Wrote {LAUNCHER_UNIT}")

    print("\nChecking this machine:")
    return 0 if print_checks(checks(values)) else 1


def ask_meshnet(current: str, yes: bool) -> str:
    """Who should reach Axol: only this machine, or also devices on Meshnet."""
    found = meshnet_addresses(run(["ip", "-4", "-o", "addr", "show"]).stdout)
    if yes:
        return current
    print("Who should reach Axol?")
    print("  1) only this machine (open it here, or through SSH)")
    if found:
        print(f"  2) this machine and your Meshnet devices (Axol listens on {found[0]} too; everyone logs in)")
    else:
        print("  (Meshnet isn't on here, so only option 1 now. Turn it on and run setup again for option 2.)")
    default = "2" if current and found else "1"
    answer = input(f"  [{default}] ").strip() or default
    return found[0] if answer == "2" and found else ""


def cmd_model(_args) -> int:
    env = read_env(ENV_FILE)
    if not env.get("AXOL_MODELS_PATH") or not env.get("AXOL_MODEL_FILE"):
        print("No settings yet: run ./axol setup first.")
        return 1
    name = env["AXOL_MODEL_FILE"]
    dest = Path(env["AXOL_MODELS_PATH"]) / name
    if name not in KNOWN_MODELS:
        print(f"{name} isn't one ./axol knows how to download. Put it in {dest.parent} yourself.")
        return 1
    url, sha256, size = KNOWN_MODELS[name]
    if dest.is_file():
        print(f"Checking the fingerprint of {dest} …")
        ok = sha256_of(dest) == sha256
        print("OK: it matches." if ok else "MISMATCH: this isn't the expected file. Delete it and run ./axol model again.")
        return 0 if ok else 1

    def progress(have: int, total: int | None) -> None:
        pct = f"{have / total:5.1%}" if total else ""
        print(f"\r  {have / 1e9:5.2f} GB {pct}", end="", flush=True)

    print(f"Downloading {name} ({size / 1e9:.1f} GB) to {dest.parent}")
    print("  (Ctrl+C is safe: running ./axol model again carries on where it stopped)")
    try:
        download(url, dest, sha256, size, progress)
    except KeyboardInterrupt:
        print("\nPaused. Run ./axol model to continue.")
        return 1
    except (ValueError, OSError) as e:
        print(f"\nFailed: {e}")
        return 1
    print("\nDownloaded, and the fingerprint matches.")
    return 0


def cmd_doctor(_args) -> int:
    print("Checking this machine:")
    return 0 if print_checks(checks(read_env(ENV_FILE))) else 1


def project_status() -> dict[str, str]:
    r = run(["podman", "ps", "--filter", "label=io.podman.compose.project=axol",
             "--format", "{{.Names}}\t{{.Status}}"])
    return dict(line.split("\t", 1) for line in r.stdout.splitlines() if "\t" in line)


def install_launcher() -> None:
    """Write the launcher's unit, and tell systemd, only when it changed (safe to repeat)."""
    # The python3 systemd would find, not this shell's (a venv may be active here).
    python = shutil.which("python3", path="/usr/local/bin:/usr/bin:/bin") or sys.executable
    text = launcher_unit_text(REPO, python)
    if LAUNCHER_UNIT.is_file() and LAUNCHER_UNIT.read_text(encoding="utf-8") == text:
        return
    LAUNCHER_UNIT.parent.mkdir(parents=True, exist_ok=True)
    LAUNCHER_UNIT.write_text(text, encoding="utf-8")
    run(["systemctl", "--user", "daemon-reload"])


def start_launcher() -> bool:
    """Start the launcher and wait (up to 5 s) until it answers on its socket."""
    install_launcher()
    if run(["systemctl", "--user", "start", "axol-launcher.service"]).returncode != 0:
        return False
    for _ in range(20):
        if launcher_answers(launcher_socket()):
            return True
        time.sleep(0.25)
    return False


def build_sandbox() -> int:
    return subprocess.run(["podman", "build", "-f", "deploy/sandbox/Containerfile",
                           "-t", SANDBOX_IMAGE, "."], cwd=REPO).returncode


def up_args(have_images: bool, build: bool) -> list[str]:
    """compose's arguments. A build must also recreate the containers: podman-compose
    otherwise leaves running ones on the old image."""
    return ["up", "-d"] if have_images and not build else ["up", "-d", "--build", "--force-recreate"]


def cmd_start(args) -> int:
    if not ENV_FILE.is_file():
        print("No settings yet: run ./axol setup first.")
        return 1
    if args.build or run(["podman", "image", "exists", SANDBOX_IMAGE]).returncode != 0:
        print("Building the sandbox image (where the agent's file tools run)…")
        if build_sandbox() != 0:
            return 1
    if not start_launcher():
        print("The launcher didn't start. See: journalctl --user -u axol-launcher")
        return 1
    have_images = all(run(["podman", "image", "exists", f"localhost/{i}:latest"]).returncode == 0
                      for i in ("axol-llama", "axol-harness"))
    if not have_images:
        print("Building the images first (the first time: ~5.6 GB download, a few minutes)…")
    if ensure_egress_network() != 0:
        print("Could not create the axol-egress network.")
        return 1
    rc = compose(*up_args(have_images, args.build))
    if rc != 0:
        return rc
    env = read_env(ENV_FILE)
    port = env.get("AXOL_PORT", "8000")
    print("Waiting for both containers to be ready", end="", flush=True)
    deadline = time.time() + 180
    while time.time() < deadline:
        st = project_status()
        if len(st) >= 2 and all("(healthy)" in s for s in st.values()):
            print(f"\nAxol is ready: http://127.0.0.1:{port}")
            if env.get("AXOL_MESHNET_ADDRESS"):
                print(f"  and on Meshnet:  http://{env['AXOL_MESHNET_ADDRESS']}:{port}")
            show_setup_link(st)
            return 0
        if any("Exited" in s for s in st.values()):
            break
        print(".", end="", flush=True)
        time.sleep(3)
    print("\nNot ready yet. See ./axol status and ./axol logs")
    return 1


def show_setup_link(status: dict[str, str]) -> None:
    """While nobody has an account, the harness logs a one-time link for the first admin."""
    harness = next((n for n in status if "harness" in n), None)
    if not harness:
        return
    logs = run(["podman", "logs", harness]).stdout + run(["podman", "logs", harness]).stderr
    links = re.findall(r"setup link: (\S+)", logs)
    if links:
        print("\nNo accounts yet. Create the first admin here (works once, for 24 hours):")
        print(f"  {links[-1]}")


def cmd_stop(_args) -> int:
    rc = compose("down")
    run(["systemctl", "--user", "stop", "axol-launcher.service"])
    return rc


def cmd_status(_args) -> int:
    st = project_status()
    if not st:
        print("Axol isn't running. Start it with ./axol start")
    for name, status in st.items():
        print(f"  {name:24} {status}")
    launcher = run(["systemctl", "--user", "is-active", "axol-launcher.service"]).stdout.strip()
    print(f"  {'axol-launcher':24} {launcher or 'unknown'}")
    sandboxes = run(["podman", "ps", "-q", "--filter", "label=axol.job"]).stdout.split()
    if sandboxes:
        print(f"  {'job sandboxes':24} {len(sandboxes)} running")
    return 0


def cmd_logs(args) -> int:
    try:
        return compose("logs", "-f", *([args.service] if args.service else []))
    except KeyboardInterrupt:
        return 0


def cmd_rebuild(args) -> int:
    args.build = True
    return cmd_start(args)


def git(*args: str) -> subprocess.CompletedProcess:
    return run(["git", "-C", str(REPO), *args], timeout=120)


def cmd_update(args) -> int:
    if git("rev-parse", "--is-inside-work-tree").stdout.strip() != "true":
        print("This copy of Axol isn't a git checkout, so it can't update itself.")
        return 1
    edited = [l for l in git("status", "--porcelain", "--untracked-files=no").stdout.splitlines() if l.strip()]
    if edited:
        print("This checkout has local edits, so update stops here rather than overwrite them:")
        print("\n".join(f"  {l}" for l in edited))
        print("Commit or undo them (git stash), then run ./axol update again.")
        return 1
    if git("fetch", "--quiet").returncode != 0:
        print("Couldn't reach the repository (git fetch failed). Check the network.")
        return 1
    old = git("rev-parse", "HEAD").stdout.strip()
    new = git("rev-parse", "@{u}").stdout.strip()
    if not new:
        print("This branch doesn't follow a remote branch, so there's nothing to update from.")
        return 1
    if old == new:
        print("Already up to date.")
        return 0
    if git("merge", "--ff-only", "--quiet", "@{u}").returncode != 0:
        print("The local branch has commits the remote doesn't, so it can't simply move forward.")
        print("Sort it out with git (git status, git log), then run ./axol update again.")
        return 1
    print("New since last time:")
    print(git("log", "--oneline", f"{old}..{new}").stdout.rstrip())
    changed = git("diff", "--name-only", old, new).stdout.split()
    if needs_launcher_restart(changed):
        print("\nThe launcher changed: restarting it (if it's running).")
        install_launcher()
        run(["systemctl", "--user", "try-restart", "axol-launcher.service"])
    if not needs_rebuild(changed):
        print("\nNo image changed: no rebuild needed.")
        return 0
    print("\nRebuilding what changed (your data isn't touched)…")
    args.build = True
    return cmd_start(args)


def cmd_autostart(args) -> int:
    if args.state == "on":
        exe = shutil.which("podman-compose") or "/usr/bin/podman-compose"
        UNIT_FILE.parent.mkdir(parents=True, exist_ok=True)
        UNIT_FILE.write_text(unit_text(REPO, exe, read_env(ENV_FILE).get("AXOL_MESHNET_ADDRESS", "")), encoding="utf-8")
        run(["systemctl", "--user", "daemon-reload"])
        rc = run(["systemctl", "--user", "enable", "axol.service"]).returncode
        # Lingering: your user services start at boot, before (and without) logging in.
        linger = run(["loginctl", "enable-linger", os.environ.get("USER", "")]).returncode
        print(f"Wrote {UNIT_FILE}")
        print("Axol will start when this machine boots." if rc == 0 else "Could not enable the service.")
        if linger != 0:
            print("Could not enable lingering: Axol will start when you log in, not at boot.")
        return rc
    run(["systemctl", "--user", "disable", "axol.service"])
    UNIT_FILE.unlink(missing_ok=True)
    run(["systemctl", "--user", "daemon-reload"])
    print("Axol won't start at boot any more. (Lingering is left as it was: "
          "`loginctl disable-linger $USER` turns it off.)")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="axol", description="Set up, start and stop Axol.")
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("setup", help="check this machine and write .env")
    s.add_argument("--yes", action="store_true", help="accept every default without asking")
    sub.add_parser("doctor", help="check this machine")
    st = sub.add_parser("start", help="start Axol and wait until it's ready")
    st.add_argument("--build", action="store_true", help="rebuild the images first")
    sub.add_parser("stop", help="stop Axol (your data stays)")
    sub.add_parser("status", help="what's running")
    lg = sub.add_parser("logs", help="follow the logs")
    lg.add_argument("service", nargs="?", choices=["axol-llama", "axol-harness"])
    sub.add_parser("rebuild", help="rebuild the images, then start")
    sub.add_parser("model", help="download the model and check its fingerprint")
    sub.add_parser("update", help="get the latest code and rebuild only if needed")
    au = sub.add_parser("autostart", help="start Axol when this machine boots")
    au.add_argument("state", choices=["on", "off"])
    args = p.parse_args(argv)
    commands = {"setup": cmd_setup, "doctor": cmd_doctor, "start": cmd_start, "stop": cmd_stop,
                "status": cmd_status, "logs": cmd_logs, "rebuild": cmd_rebuild, "autostart": cmd_autostart,
                "model": cmd_model, "update": cmd_update}
    return commands[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
