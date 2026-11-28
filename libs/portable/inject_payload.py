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


def fail(msg):
    print("ERROR: " + msg, flush=True)
    sys.exit(1)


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
