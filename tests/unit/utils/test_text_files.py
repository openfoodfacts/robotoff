import gzip
from functools import partial
from pathlib import Path

import pytest

from robotoff import utils


@pytest.mark.parametrize("suffix", [".txt", ".txt.gz"])
def test_multilingual_dictionary(
    tmp_path: Path, suffix: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / ("brands" + suffix)
    entries = ["caf\u00e9", "\u8336"]
    # Simulate a Windows default for both open and gzip.open. An explicit
    # encoding from either helper overrides the default supplied by partial.
    open_fn = partial(utils.get_open_fn(path), encoding="cp1252")
    monkeypatch.setattr(utils, "get_open_fn", lambda _: open_fn)

    utils.dump_text(path, entries)
    raw = path.read_bytes()
    if suffix == ".txt.gz":
        raw = gzip.decompress(raw)
    assert raw.decode("utf-8").splitlines() == entries
    assert list(utils.text_file_iter(path)) == entries
