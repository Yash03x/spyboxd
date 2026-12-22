"""Pinned SSH transport for private Spyboxd staging and profile delivery."""
from __future__ import annotations

import ipaddress
import os
from pathlib import Path
import re
import stat

from scripts.profile_delivery import DeliveryError


def _private_file(path: Path):
    info = path.lstat()
    if (path.absolute() != path.resolve() or not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1
            or info.st_size == 0):
        raise DeliveryError("Expected a private owner-only regular file.")


def ssh_command(directory: Path, *, staging: bool = False) -> list[str]:
    """The host/IP comes only from a separately verified, single-line host pin."""
    directory = directory.absolute()
    if (directory.resolve() != directory or not directory.is_dir()
            or directory.stat().st_uid != os.getuid() or directory.stat().st_mode & 0o077
            or not re.fullmatch(r"[a-zA-Z0-9._/ -]+", str(directory))):
        raise DeliveryError("Use a private SSH directory without links or expansion tokens.")
    identity = directory / ("stage_ed25519" if staging else "profiles_ed25519")
    pin = directory / "known_hosts"
    for path in (identity, pin):
        _private_file(path)
    fields = pin.read_text(encoding="ascii").strip().split()
    if (len(fields) != 3 or fields[1] != "ssh-ed25519"
            or not re.fullmatch(r"[a-zA-Z0-9+/]{68}", fields[2])):
        raise DeliveryError("Expected one verified IPv4 Ed25519 host pin without a comment.")
    address = ipaddress.IPv4Address(fields[0])
    if not address.is_global or address.is_multicast:
        raise DeliveryError("Expected the public IPv4 of the verified server.")
    user = "spyboxd-stage" if staging else "spyboxd-upload"
    command = "spyboxd-stage-v1" if staging else "spyboxd-profile-v1"
    return [
        "/usr/bin/ssh", "-4", "-T", "-F", "/dev/null", "-i", str(identity),
        "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "IdentityAgent=none",
        "-o", "StrictHostKeyChecking=yes", "-o", "GlobalKnownHostsFile=/dev/null",
        "-o", f'UserKnownHostsFile="{pin}"',
        "-o", "HostKeyAlgorithms=ssh-ed25519", "-o", "UpdateHostKeys=no",
        "-o", "PasswordAuthentication=no", "-o", "KbdInteractiveAuthentication=no",
        "-o", "ForwardAgent=no", "-o", "ClearAllForwardings=yes",
        "-o", "ConnectTimeout=12", "-o", "ServerAliveInterval=30", "-o", "ServerAliveCountMax=3",
        f"{user}@{address}", command,
    ]
