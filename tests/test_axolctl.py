from pathlib import Path

import pytest

from deploy import axolctl

NVIDIA_SMI_HEADER = """
+-----------------------------------------------------------------------------------------+
| NVIDIA-SMI 595.99.02              Driver Version: 595.99.02      CUDA Version: 13.2     |
+-----------------------------------------+------------------------+----------------------+
"""


def test_cuda_arch_from_compute_capability():
    assert axolctl.cuda_arch("12.0") == "120"  # RTX 50xx (Blackwell)
    assert axolctl.cuda_arch("8.6") == "86"  # RTX 30xx
    assert axolctl.cuda_arch(" 8.9\n") == "89"


def test_cuda_arch_rejects_garbage():
    with pytest.raises(ValueError):
        axolctl.cuda_arch("[N/A]")


def test_driver_cuda_version_from_nvidia_smi():
    assert axolctl.driver_cuda_version(NVIDIA_SMI_HEADER) == (13, 2)
    assert axolctl.driver_cuda_version("no header here") is None


def test_env_round_trip(tmp_path):
    values = {name: f"value-{i}" for i, (name, _, _) in enumerate(axolctl.SETTINGS)}
    values["EXTRA_KEY"] = "kept"
    env = tmp_path / ".env"

    env.write_text(axolctl.env_text(values))

    assert axolctl.read_env(env) == values


def test_read_env_skips_comments_and_blanks(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# comment\n\nAXOL_PORT = 8001\n#AXOL_GPU=x\n")

    assert axolctl.read_env(env) == {"AXOL_PORT": "8001"}


def test_read_env_missing_file_is_empty(tmp_path):
    assert axolctl.read_env(tmp_path / "nope") == {}


def test_storage_moved_only_for_unusual_data_home():
    home = Path("/home/u")
    assert axolctl.storage_moved("/home/u/snap/codium/495/.local/share", home, storage_conf_exists=False)
    assert not axolctl.storage_moved("/home/u/snap/codium/495/.local/share", home, storage_conf_exists=True)
    assert not axolctl.storage_moved("/home/u/.local/share", home, storage_conf_exists=False)
    assert not axolctl.storage_moved(None, home, storage_conf_exists=False)


def test_storage_conf_uses_this_user():
    text = axolctl.storage_conf_text(Path("/home/u"), 1234)

    assert 'graphroot = "/home/u/.local/share/containers/storage"' in text
    assert 'runroot = "/run/user/1234/containers"' in text


def test_unit_starts_and_stops_compose_in_the_repo():
    text = axolctl.unit_text(Path("/srv/axol"), "/usr/bin/podman-compose")

    assert "WorkingDirectory=/srv/axol" in text
    assert "ExecStart=/usr/bin/podman-compose up -d" in text
    assert "ExecStop=/usr/bin/podman-compose down" in text
    assert "WantedBy=default.target" in text


def test_every_setting_used_by_compose_is_asked_for():
    compose = (axolctl.REPO / "compose.yaml").read_text()
    used = set(__import__("re").findall(r"\$\{(AXOL_[A-Z_]+)", compose))

    assert used <= {name for name, _, _ in axolctl.SETTINGS}


# --------------------------------------------------------------------------- the model download

import hashlib
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

CONTENT = bytes(range(256)) * 4096  # 1 MiB
CONTENT_SHA = hashlib.sha256(CONTENT).hexdigest()


@pytest.fixture
def file_server():
    """A tiny local server that, like Hugging Face, honours Range for resuming."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            start = 0
            if rng := self.headers.get("Range"):
                start = int(rng.removeprefix("bytes=").split("-")[0])
                self.send_response(206)
            else:
                self.send_response(200)
            body = CONTENT[start:]
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/model.gguf"
    server.shutdown()


def test_download_checks_the_fingerprint(tmp_path, file_server):
    dest = tmp_path / "model.gguf"

    axolctl.download(file_server, dest, CONTENT_SHA, len(CONTENT))

    assert dest.read_bytes() == CONTENT
    assert not (tmp_path / "model.gguf.part").exists()


def test_download_resumes_a_partial_file(tmp_path, file_server):
    dest = tmp_path / "model.gguf"
    (tmp_path / "model.gguf.part").write_bytes(CONTENT[:1000])

    axolctl.download(file_server, dest, CONTENT_SHA, len(CONTENT))

    assert dest.read_bytes() == CONTENT


def test_download_with_wrong_fingerprint_keeps_nothing(tmp_path, file_server):
    dest = tmp_path / "model.gguf"

    with pytest.raises(ValueError, match="fingerprint mismatch"):
        axolctl.download(file_server, dest, "0" * 64, len(CONTENT))

    assert not dest.exists()
    assert not (tmp_path / "model.gguf.part").exists()


def test_known_model_matches_this_setup():
    url, sha, size = axolctl.KNOWN_MODELS["Ternary-Bonsai-2-27B-PQ2_0.gguf"]

    assert url.startswith("https://huggingface.co/prism-ml/")
    assert len(sha) == 64 and size > 7e9


def test_rebuild_only_when_an_image_changes():
    assert axolctl.needs_rebuild(["mock_server.py"])
    assert axolctl.needs_rebuild(["web/src/store.ts", "README.md"])
    assert axolctl.needs_rebuild(["deploy/llama/Containerfile"])
    assert axolctl.needs_rebuild(["compose.yaml"])
    assert not axolctl.needs_rebuild(["README.md", "docs/Home.md", "tests/test_settings.py"])
    assert not axolctl.needs_rebuild(["deploy/axolctl.py"])  # the tool itself isn't in an image
    assert not axolctl.needs_rebuild([])


# --------------------------------------------------------------------------- Meshnet

IP_OUTPUT = """1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever preferred_lft forever
2: wlp3s0    inet 192.168.10.53/24 brd 192.168.10.255 scope global dynamic wlp3s0
5: nordlynx    inet 100.92.14.7/32 scope global nordlynx\\       valid_lft forever preferred_lft forever
6: podman1    inet 10.89.0.1/24 brd 10.89.0.255 scope global podman1
"""


def test_meshnet_addresses_are_the_100_64_range_only():
    assert axolctl.meshnet_addresses(IP_OUTPUT) == ["100.92.14.7"]
    assert axolctl.meshnet_addresses("2: eth0    inet 100.128.0.1/24 scope global eth0") == []  # outside /10


def test_meshnet_is_optional_but_the_rest_is_required():
    env = {name: "x" for name, _, _ in axolctl.SETTINGS}
    env["AXOL_MESHNET_ADDRESS"] = ""

    assert axolctl.missing_settings(env) == []
    del env["AXOL_PORT"]
    assert axolctl.missing_settings(env) == ["AXOL_PORT"]


def test_boot_service_waits_for_meshnet_and_retries():
    text = axolctl.unit_text(Path("/srv/axol"), "/usr/bin/podman-compose", wait_for="100.92.14.7")

    assert "100.92.14.7" in text and "ExecStartPre=" in text
    assert "Restart=on-failure" in text
    assert "100.92" not in axolctl.unit_text(Path("/srv/axol"), "/usr/bin/podman-compose")


# --------------------------------------------------------------------------- the launcher and sandboxes

import asyncio
import re
import socket
import tempfile
import threading

from deploy.launcher.launcher import Launcher, serve


def test_launcher_unit_runs_the_launcher_from_the_repo():
    text = axolctl.launcher_unit_text(Path("/srv/axol"), "/usr/bin/python3")

    assert "Type=simple" in text
    assert "ExecStart=/usr/bin/python3 /srv/axol/deploy/launcher/launcher.py" in text
    assert "Restart=on-failure" in text
    assert "ExecStartPre=/bin/mkdir -p -m 0700 %t/axol" in text  # the folder compose mounts
    assert re.search(r"ExecStopPost=.*podman rm -f .*--filter label=axol\.job", text)  # no sandbox outlives it
    assert "WantedBy=default.target" in text


def test_axol_unit_wants_the_launcher_started_first():
    text = axolctl.unit_text(Path("/srv/axol"), "/usr/bin/podman-compose")

    assert "Wants=axol-launcher.service" in text
    assert "After=axol-launcher.service" in text
    assert "Requires=axol-launcher.service" not in text  # restarting the launcher mustn't restart Axol


def test_sandbox_changes_need_a_rebuild():
    assert axolctl.needs_rebuild(["deploy/sandbox/Containerfile"])
    assert axolctl.needs_rebuild(["modules/file_tools.py"])
    assert not axolctl.needs_rebuild(["deploy/launcher/launcher.py"])  # runs on the host, in no image


def test_launcher_changes_need_a_restart():
    assert axolctl.needs_launcher_restart(["deploy/launcher/profiles.json"])
    assert axolctl.needs_launcher_restart(["deploy/axolctl.py"])  # the launcher imports read_env from it
    assert not axolctl.needs_launcher_restart(["modules/jobs.py", "README.md"])
    assert not axolctl.needs_launcher_restart([])


def test_compose_gives_the_harness_the_socket_and_sandbox_mode():
    compose = (axolctl.REPO / "compose.yaml").read_text()
    harness = compose.split("\n  axol-harness:\n")[1].split("\nnetworks:")[0]

    assert "AXOL_JOBS: sandbox" in harness
    assert re.search(r"\$\{XDG_RUNTIME_DIR:\?[^}]+\}/axol:/run/axol:ro", harness)


def test_the_egress_network_has_no_route_out():
    assert axolctl.egress_network_args() == ["network", "create", "--internal", "axol-egress"]


def test_the_proxy_is_not_on_axols_network():
    networks = axolctl.proxy_networks()
    assert "axol-egress" in networks
    assert "axol-internal" not in networks
    assert any(name != "axol-egress" for name in networks)
    

def test_axol_and_the_launcher_agree_on_the_socket(monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1234")

    assert axolctl.launcher_socket() == Path("/run/user/1234/axol/launcher.sock")
    assert "launcher_socket()" in (axolctl.REPO / "deploy/launcher/launcher.py").read_text()


@pytest.fixture
def short_dir():
    """Socket paths must be under ~100 characters, and pytest's tmp_path is longer."""
    return Path(tempfile.mkdtemp(prefix="axl"))


@pytest.fixture
def real_launcher(short_dir):
    """The real launcher, listening in a thread of its own (its own event loop)."""
    loop = asyncio.new_event_loop()
    path = short_dir / "launcher.sock"
    server = loop.run_until_complete(serve(path, Launcher({"files": {}}, short_dir)))
    thread = threading.Thread(target=loop.run_forever, daemon=True)
    thread.start()
    yield path
    loop.call_soon_threadsafe(loop.stop)
    thread.join()
    server.close()
    loop.run_until_complete(server.wait_closed())
    loop.close()


def test_a_launcher_that_refuses_junk_is_answering(real_launcher):
    assert axolctl.launcher_answers(real_launcher)


def test_no_socket_is_not_answering(short_dir):
    assert not axolctl.launcher_answers(short_dir / "launcher.sock")


def test_something_else_on_the_socket_is_not_answering(short_dir):
    path = short_dir / "other.sock"
    with socket.socket(socket.AF_UNIX) as other:
        other.bind(str(path))
        other.listen(1)

        def say_hello():
            conn, _ = other.accept()
            conn.sendall(b"hello, I'm not the launcher\n")
            conn.close()

        threading.Thread(target=say_hello, daemon=True).start()
        assert not axolctl.launcher_answers(path)


def test_a_silent_socket_is_not_answering(short_dir):
    path = short_dir / "silent.sock"
    with socket.socket(socket.AF_UNIX) as silent:
        silent.bind(str(path))
        silent.listen(1)  # accepts the connection, then never says a word

        assert not axolctl.launcher_answers(path, timeout=0.3)


def test_a_rebuild_replaces_the_running_containers():
    # podman-compose builds the new image but keeps running containers on the old one
    # unless told to recreate them, so ./axol rebuild and ./axol update would change nothing.
    assert axolctl.up_args(have_images=True, build=True) == ["up", "-d", "--build", "--force-recreate"]
    assert axolctl.up_args(have_images=False, build=False) == ["up", "-d", "--build", "--force-recreate"]
    assert axolctl.up_args(have_images=True, build=False) == ["up", "-d"]
