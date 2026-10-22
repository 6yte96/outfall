"""Phase 1 — acquisition: fetching, unpacking safely, and the adoption order.

Hermetic. The release listing and the download go through `httpx.MockTransport`
and the archives are built in the test, so no asset is ever fetched; the
candidate binaries are real executables, because the gate's whole job is what a
process does.

`system_candidates` is driven with an explicit `env` *and* `hints`: without
both, every result here would depend on whether the machine running the suite
happens to have llama.cpp installed.
"""

from __future__ import annotations

import hashlib
import os
import stat
import sys
import tarfile
import zipfile
from pathlib import Path

import httpx
import pytest

from outfall.core.runners.llama_release import (
    PINNED_BUILD,
    AcquireFailed,
    Target,
    acquire,
    download_asset,
    safe_extract,
)

pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason="the gate tests execute /bin/sh scripts",
)

AVX2_LINUX = Target(os="linux", arch="x64", simd="avx2", gpu=False)
IVY_BRIDGE = Target(os="linux", arch="x64", simd="avx", gpu=False)

#: An env with nothing on PATH, so only what a test provides is discoverable.
EMPTY_ENV: dict[str, str] = {"PATH": ""}


def _exe(path: Path, body: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(path)


def _working_server(path: Path) -> str:
    return _exe(path, 'echo "version: 11724 (deadbeef)"')


def _tarball(dest: Path, members: dict[str, str], *, mode: int = 0o755) -> bytes:
    """A .tar.gz whose members are (name -> shell-script body).

    Each body gets a shebang: without one the extracted file is executable but
    unexecutable, and every acquisition test fails with ENOEXEC before the
    smoke gate can classify anything.
    """
    staging = dest.parent / "staging"
    staging.mkdir(parents=True, exist_ok=True)
    archive = dest
    with tarfile.open(archive, "w:gz") as tf:
        for name, body in members.items():
            f = staging / Path(name).name
            f.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
            info = tf.gettarinfo(str(f), arcname=name)
            info.mode = mode
            with open(f, "rb") as fh:
                tf.addfile(info, fh)
    return archive.read_bytes()


# ---------------------------------------------------------------------------
# download: digest, caps, truncation
# ---------------------------------------------------------------------------


async def test_a_download_is_verified_against_a_pinned_digest(tmp_path) -> None:
    payload = b"runtime-archive"
    digest = hashlib.sha256(payload).hexdigest()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=payload)

    dest = tmp_path / "llama.tar.gz"
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        got = await download_asset(http, "https://example.invalid/a.tar.gz", str(dest), expected_sha256=digest)
    assert got == digest
    assert dest.read_bytes() == payload


async def test_a_digest_mismatch_leaves_nothing_behind(tmp_path) -> None:
    """A wrong file must not be left where the next run would adopt it."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not what was pinned")

    dest = tmp_path / "llama.tar.gz"
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(AcquireFailed, match="digest mismatch"):
            await download_asset(http, "https://example.invalid/a.tar.gz", str(dest), expected_sha256="00" * 32)
    assert not dest.exists()
    assert not Path(f"{dest}.part").exists()


async def test_a_truncated_download_is_a_failure_not_a_short_file(tmp_path) -> None:
    """docs/FAILURES.md, from the other direction.

    A loader reporting `file too short` on a file that is *present* is the
    expensive version of this. Content-length disagreeing with what arrived is
    the cheap version, and it is caught here.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"short", headers={"content-length": "4096"})

    dest = tmp_path / "llama.tar.gz"
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(AcquireFailed, match="ended early"):
            await download_asset(http, "https://example.invalid/a.tar.gz", str(dest))
    assert not dest.exists()


async def test_a_declared_size_over_the_cap_is_refused_before_streaming(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"x", headers={"content-length": str(8 * 1024**4)})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(AcquireFailed, match="over the"):
            await download_asset(http, "https://example.invalid/a.tar.gz", str(tmp_path / "a.tar.gz"))


# ---------------------------------------------------------------------------
# extraction: an archive is untrusted input
# ---------------------------------------------------------------------------


def test_a_tar_member_that_escapes_the_destination_is_refused(tmp_path) -> None:
    archive = tmp_path / "evil.tar.gz"
    outside = tmp_path / "outside"
    outside.mkdir()
    staging = tmp_path / "s"
    staging.mkdir()
    victim = staging / "payload"
    victim.write_text("pwned", encoding="utf-8")
    with tarfile.open(archive, "w:gz") as tf:
        tf.add(str(victim), arcname="../outside/authorized_keys")

    dest = tmp_path / "unpacked"
    with pytest.raises(AcquireFailed, match="escapes the destination"):
        safe_extract(str(archive), str(dest))
    assert not (outside / "authorized_keys").exists()


def test_a_zip_member_that_escapes_the_destination_is_refused(tmp_path) -> None:
    archive = tmp_path / "evil.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("../outside/authorized_keys", "pwned")

    with pytest.raises(AcquireFailed, match="escapes the destination"):
        safe_extract(str(archive), str(tmp_path / "unpacked"))
    assert not (tmp_path / "outside" / "authorized_keys").exists()


def test_a_symlink_pointing_out_of_the_tree_is_refused(tmp_path) -> None:
    """A link is a deferred write-anywhere: harmless until something writes through it."""
    archive = tmp_path / "linky.tar.gz"
    with tarfile.open(archive, "w:gz") as tf:
        info = tarfile.TarInfo("escape")
        info.type = tarfile.SYMTYPE
        info.linkname = "../../etc/passwd"
        tf.addfile(info)

    with pytest.raises(AcquireFailed, match="link escapes the destination"):
        safe_extract(str(archive), str(tmp_path / "unpacked"))


def test_an_ordinary_archive_unpacks(tmp_path) -> None:
    archive = tmp_path / "ok.tar.gz"
    _tarball(archive, {"build/bin/llama-server": "#!/bin/sh\necho version\n"})
    dest = tmp_path / "unpacked"
    safe_extract(str(archive), str(dest))
    assert (dest / "build" / "bin" / "llama-server").is_file()


def test_an_unknown_archive_format_is_reported(tmp_path) -> None:
    blob = tmp_path / "runtime.7z"
    blob.write_bytes(b"x")
    with pytest.raises(AcquireFailed, match="unsupported archive format"):
        safe_extract(str(blob), str(tmp_path / "unpacked"))


# ---------------------------------------------------------------------------
# the adoption order
# ---------------------------------------------------------------------------


async def test_a_binary_the_user_already_has_wins_over_a_download(tmp_path) -> None:
    """Order matters, not just outcome.

    On a machine upstream does not build for, the user's own binary is the only
    one that can run — so it has to be tried before the release, not after.
    """
    mine = _working_server(tmp_path / "mine" / "llama-server")

    async def no_network(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"the network was touched: {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as http:
        result = await acquire(
            AVX2_LINUX,
            http=http,
            root=str(tmp_path / "runtime"),
            env={"PATH": "", "OUTFALL_LLAMACPP_BIN": mine},
            hints=(),
        )
    assert result.ok
    assert result.binary == mine
    assert result.source == "system"


async def test_the_users_binary_is_used_even_where_no_upstream_build_fits(tmp_path) -> None:
    """The Ivy Bridge case: AVX only, so there is nothing to download.

    `acquire` must still succeed, because the user built one.
    """
    mine = _working_server(tmp_path / "mine" / "llama-server")
    result = await acquire(
        IVY_BRIDGE,
        root=str(tmp_path / "runtime"),
        env={"PATH": "", "OUTFALL_LLAMACPP_BIN": mine},
        hints=(),
    )
    assert result.ok
    assert result.source == "system"


async def test_a_broken_system_binary_is_rejected_and_recorded(tmp_path) -> None:
    """A candidate that fails the gate must be skipped *and* explained."""
    broken = _exe(tmp_path / "broken" / "llama-server", "kill -ILL $$")
    result = await acquire(
        IVY_BRIDGE,
        root=str(tmp_path / "runtime"),
        env={"PATH": "", "OUTFALL_LLAMACPP_BIN": broken},
        hints=(),
        allow_download=False,
    )
    assert result.ok is False
    assert any("SIGILL" in line for line in result.tried)
    assert broken in " ".join(result.tried)


async def test_a_cached_runtime_is_reused_without_the_network(tmp_path) -> None:
    root = tmp_path / "runtime"
    cached = root / "llama.cpp" / PINNED_BUILD / "build" / "bin" / "llama-server"
    _working_server(cached)

    async def no_network(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"the network was touched: {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as http:
        result = await acquire(AVX2_LINUX, http=http, root=str(root), env=EMPTY_ENV, hints=())
    assert result.ok
    assert result.source == "cached"
    assert result.build == PINNED_BUILD


async def test_an_unservable_machine_is_refused_before_the_download(tmp_path) -> None:
    """Nothing is fetched for a CPU the build cannot run on."""

    async def no_network(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"the network was touched: {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as http:
        result = await acquire(IVY_BRIDGE, http=http, root=str(tmp_path), env=EMPTY_ENV, hints=())
    assert result.ok is False
    assert result.reason is not None
    assert "-DGGML_AVX2=OFF" in result.reason


async def test_the_pinned_release_is_downloaded_unpacked_and_proved(tmp_path) -> None:
    """The happy path, end to end, with no network: listing, fetch, unpack, gate."""
    asset = f"llama-{PINNED_BUILD}-bin-ubuntu-x64.tar.gz"
    archive_bytes = _tarball(
        tmp_path / "src.tar.gz",
        {"build/bin/llama-server": 'echo "version: 11724 (deadbeef)"'},
    )

    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        if "api.github.com" in request.url.host:
            return httpx.Response(200, json={"assets": [{"name": asset}]})
        return httpx.Response(200, content=archive_bytes)

    root = tmp_path / "runtime"
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await acquire(AVX2_LINUX, http=http, root=str(root), env=EMPTY_ENV, hints=())

    assert result.ok, result.reason
    assert result.source == "downloaded"
    assert result.accelerator == "cpu"
    assert result.build == PINNED_BUILD
    assert result.digest == hashlib.sha256(archive_bytes).hexdigest()
    # Nothing was pinned for this asset, so the digest is recorded, not enforced.
    assert result.digest_verified is False
    assert result.binary is not None and os.path.isfile(result.binary)
    assert any(asset in url for url in seen)
    # The archive itself is not left lying around taking up a user's disk.
    assert not (root / "llama.cpp" / PINNED_BUILD / asset).exists()


async def test_a_downloaded_build_that_does_not_run_here_is_not_adopted(tmp_path) -> None:
    """The failure the whole module exists to prevent.

    A release can ship a binary this machine cannot execute even when the SIMD
    check passed — a mismatched glibc, a missing CUDA runtime. It must be
    reported, not handed to the router as the worker.
    """
    asset = f"llama-{PINNED_BUILD}-bin-ubuntu-x64.tar.gz"
    archive_bytes = _tarball(
        tmp_path / "src.tar.gz",
        {"llama-server": 'echo "llama-server: error while loading shared libraries: libggml.so" >&2'},
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if "api.github.com" in request.url.host:
            return httpx.Response(200, json={"assets": [{"name": asset}]})
        return httpx.Response(200, content=archive_bytes)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await acquire(AVX2_LINUX, http=http, root=str(tmp_path / "runtime"), env=EMPTY_ENV, hints=())

    assert result.ok is False
    assert result.reason is not None
    assert "does not run here" in result.reason
    assert any("could not be loaded" in line for line in result.tried)


async def test_an_archive_without_a_server_is_reported_clearly(tmp_path) -> None:
    asset = f"llama-{PINNED_BUILD}-bin-ubuntu-x64.tar.gz"
    archive_bytes = _tarball(tmp_path / "src.tar.gz", {"bin/llama-cli": "echo cli"})

    def handler(request: httpx.Request) -> httpx.Response:
        if "api.github.com" in request.url.host:
            return httpx.Response(200, json={"assets": [{"name": asset}]})
        return httpx.Response(200, content=archive_bytes)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await acquire(AVX2_LINUX, http=http, root=str(tmp_path / "runtime"), env=EMPTY_ENV, hints=())

    assert result.ok is False
    assert result.reason is not None
    assert "contains no llama-server" in result.reason


async def test_a_release_with_no_matching_asset_says_what_it_does_have(tmp_path) -> None:
    """A dead end has to be diagnosable without reading our source."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"assets": [{"name": "llama-bX-bin-macos-arm64.tar.gz"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await acquire(AVX2_LINUX, http=http, root=str(tmp_path / "runtime"), env=EMPTY_ENV, hints=())

    assert result.ok is False
    assert result.reason is not None
    assert "macos-arm64" in result.reason


async def test_an_unreachable_release_listing_is_distinguished_from_an_empty_one(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route to host")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await acquire(AVX2_LINUX, http=http, root=str(tmp_path / "runtime"), env=EMPTY_ENV, hints=())

    assert result.ok is False
    assert result.reason is not None
    assert "could not read" in result.reason


async def test_downloading_can_be_refused_outright(tmp_path) -> None:
    """`--no-download`: an air-gapped box should fail, not try."""

    async def no_network(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"the network was touched: {request.url}")

    async with httpx.AsyncClient(transport=httpx.MockTransport(no_network)) as http:
        result = await acquire(
            AVX2_LINUX,
            http=http,
            root=str(tmp_path / "runtime"),
            env=EMPTY_ENV,
            hints=(),
            allow_download=False,
        )
    assert result.ok is False
    assert result.reason is not None
    assert "downloading is disabled" in result.reason


async def test_the_result_serialises_for_the_dashboard(tmp_path) -> None:
    mine = _working_server(tmp_path / "mine" / "llama-server")
    result = await acquire(
        AVX2_LINUX,
        root=str(tmp_path / "runtime"),
        env={"PATH": "", "OUTFALL_LLAMACPP_BIN": mine},
        hints=(),
    )
    payload = result.to_dict()
    assert payload["ok"] is True
    assert payload["binary"] == mine
    assert payload["digestVerified"] is False
    assert isinstance(payload["tried"], list)
