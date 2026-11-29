#!/usr/bin/env python3
"""Attach the compression payload to a portable packer exe as an RDPKG resource.

The packer reads its per-customer payload from an RCDATA resource named RDPKG at
run time (see src/bin_reader.rs), which is the only embedding path that does not
depend on include_bytes! being recompiled with a fresh data.bin. Injecting here
keeps `cargo build` output reusable and makes the payload presence verifiable by
the size of the produced exe.

Windows only (UpdateResource API).
"""

import ctypes
import os
import sys

RT_RCDATA = 10
RESOURCE_NAME = "RDPKG"
MIN_PAYLOAD = 5 * 1024 * 1024
IDENTIFIER = b"linybot"
MD5_LENGTH = 32


def fail(msg):
    print("ERROR: " + msg, flush=True)
    sys.exit(1)


def validate_blob(blob):
    """Mirror of bin_reader::parse, so a malformed data.bin fails the build here
    instead of producing an exe that dies on the user's desktop."""
    if not blob.startswith(IDENTIFIER):
        fail("payload does not start with the linybot identifier")
    base = len(IDENTIFIER)
    files = 0
    while True:
        if blob[base : base + len(IDENTIFIER)] == IDENTIFIER:
            base += len(IDENTIFIER)
            break
        if base + 4 > len(blob):
            fail("payload is truncated while reading a path length")
        path_len = int.from_bytes(blob[base : base + 4], "big")
        base += 4 + path_len
        if base + 4 > len(blob):
            fail("payload is truncated while reading a file length")
        file_len = int.from_bytes(blob[base : base + 4], "big")
        base += 4 + file_len + MD5_LENGTH
        if base > len(blob):
            fail("payload is truncated while reading file data")
        files += 1
        if files > 100000:
            fail("payload does not terminate")
    executable = blob[base:].decode("utf-8", errors="replace").strip()
    if not executable:
        fail("payload carries no executable name")
    return files, executable


def main():
    if os.name != "nt":
        fail("payload injection requires Windows")
    if len(sys.argv) not in (3, 4):
        fail("usage: inject_payload.py <exe> <payload> [resource-name]")
    exe = os.path.abspath(sys.argv[1])
    blob_path = os.path.abspath(sys.argv[2])
    name = sys.argv[3] if len(sys.argv) == 4 else RESOURCE_NAME

    if not os.path.isfile(exe):
        fail(f"exe not found: {exe}")
    if not os.path.isfile(blob_path):
        fail(f"payload not found: {blob_path}")
    size = os.path.getsize(blob_path)
    if size < MIN_PAYLOAD:
        fail(f"payload {blob_path} is too small to be real ({size} bytes)")
    with open(blob_path, "rb") as f:
        blob = f.read()
    files, executable = validate_blob(blob)
    print(f"payload validated: {files} entries, executable={executable}", flush=True)

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.BeginUpdateResourceW.restype = ctypes.c_void_p
    kernel32.BeginUpdateResourceW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_int,
    ]
    kernel32.UpdateResourceW.restype = ctypes.c_int
    kernel32.UpdateResourceW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_ushort,
        ctypes.c_void_p,
        ctypes.c_uint,
    ]
    kernel32.EndUpdateResourceW.restype = ctypes.c_int
    kernel32.EndUpdateResourceW.argtypes = [ctypes.c_void_p, ctypes.c_int]

    exe_size_before = os.path.getsize(exe)
    update = kernel32.BeginUpdateResourceW(exe, False)
    if not update:
        fail(f"BeginUpdateResourceW failed ({ctypes.get_last_error()}) for {exe}")

    buffer = ctypes.create_string_buffer(blob, len(blob))
    ok = kernel32.UpdateResourceW(
        update, RT_RCDATA, name, 0, ctypes.cast(buffer, ctypes.c_void_p), size
    )
    if not ok:
        kernel32.EndUpdateResourceW(update, True)
        fail(f"UpdateResourceW failed ({ctypes.get_last_error()})")

    if not kernel32.EndUpdateResourceW(update, False):
        fail(f"EndUpdateResourceW failed ({ctypes.get_last_error()})")

    exe_size_after = os.path.getsize(exe)
    print(
        f"injected {size} bytes as {name} into {exe} "
        f"({exe_size_before} -> {exe_size_after} bytes)",
        flush=True,
    )
    if exe_size_after < size:
        fail("resource injection did not grow the exe")
    print(f"payload check: {exe_size_after} bytes >= {size} bytes", flush=True)


if __name__ == "__main__":
    main()
