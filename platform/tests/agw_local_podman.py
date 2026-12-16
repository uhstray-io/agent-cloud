"""Select and bound a local Podman engine for synthetic runtime fixtures."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from dataclasses import dataclass, field


@dataclass
class LocalPodman:
    binary: str
    prefix: tuple[str, ...]
    env: dict[str, str] = field(repr=False)

    def run(self, args, *, input=None, timeout=60, env=None, text=True, **kwargs):
        selected_env = _base_env(self.env if env is None else env)
        return subprocess.run(
            [self.binary, *self.prefix, *args],
            input=input,
            timeout=timeout,
            env=selected_env,
            text=text,
            capture_output=True,
            check=False,
            **kwargs,
        )

    def image_exists(self, image):
        result = self.run(["image", "exists", image], timeout=15)
        if result.returncode == 0:
            return True
        if result.returncode == 1:
            return False
        raise RuntimeError(f"local Podman image-cache check failed with status {result.returncode}")

    def require_images(self, images):
        import pytest

        for image in images:
            if not self.image_exists(image):
                pytest.skip(f"required local Podman image is not cached: {image}")

    def remove_container(self, name):
        result = self.run(["rm", "-f", name], timeout=30)
        if result.returncode == 0:
            return
        exists = self.run(["container", "exists", name], timeout=15)
        if exists.returncode == 1:
            return
        raise RuntimeError(f"local Podman could not remove fixture container (status {result.returncode})")

    def remove_network(self, name):
        result = self.run(["network", "rm", name], timeout=30)
        if result.returncode == 0:
            return
        exists = self.run(["network", "exists", name], timeout=15)
        if exists.returncode == 1:
            return
        raise RuntimeError(f"local Podman could not remove fixture network (status {result.returncode})")


def _base_env(source=None):
    env = dict(os.environ if source is None else source)
    env.pop("CONTAINER_HOST", None)
    env.pop("CONTAINER_CONNECTION", None)
    return env


def local_podman(*, system=None, which=None, run=None, env=None):
    """Return a Podman command pinned to this host's local engine, or None if absent."""
    binary = (shutil.which if which is None else which)("podman")
    if binary is None:
        return None
    selected_system = platform.system() if system is None else system
    selected_env = _base_env(env)
    if selected_system == "Linux":
        return LocalPodman(binary, ("--remote=false",), selected_env)
    if selected_system != "Darwin":
        raise RuntimeError(f"unsupported local Podman host platform: {selected_system}")

    def machine(*args):
        result = (subprocess.run if run is None else run)(
            [binary, "machine", *args],
            capture_output=True, text=True, timeout=15, env=selected_env, check=False,
        )
        if result.returncode != 0:
            raise RuntimeError(f"local Podman machine {args[0]} failed with status {result.returncode}")
        return json.loads(result.stdout)

    try:
        machines = machine("list", "--format", "json")
        if not isinstance(machines, list) or not all(
            isinstance(row, dict) and isinstance(row.get("Running"), bool)
            and isinstance(row.get("Name"), str) and row["Name"] and not row["Name"].startswith("-")
            for row in machines
        ):
            raise ValueError
        running = [row["Name"] for row in machines if row["Running"]]
        if not running:
            return None
        if len(running) != 1:
            raise ValueError
        inspected = machine("inspect", running[0])
        if isinstance(inspected, dict):
            inspected = [inspected]
        if len(inspected) != 1 or inspected[0]["Name"] != running[0] or inspected[0]["State"] != "running":
            raise ValueError
        socket_path = inspected[0]["ConnectionInfo"]["PodmanSocket"]["Path"]
        if not isinstance(socket_path, str) or not socket_path.startswith("/"):
            raise ValueError
    except (KeyError, TypeError, ValueError, json.JSONDecodeError):
        raise RuntimeError("local Podman requires exactly one running machine with a Unix socket") from None
    return LocalPodman(binary, ("--url", "unix://" + socket_path), selected_env)
