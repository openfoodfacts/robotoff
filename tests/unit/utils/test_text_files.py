import gzip

import pytest

from robotoff.utils import dump_text, text_file_iter


@pytest.mark.parametrize("suffix", [".txt", ".txt.gz"])
def test_multilingual_dictionary(tmp_path, suffix):
    path = tmp_path / ("brands" + suffix)
    entries = ["caf\u00e9", "\u8336"]
    dump_text(path, entries)
    raw = path.read_bytes()
    if suffix == ".txt.gz":
        raw = gzip.decompress(raw)
    assert raw.decode("utf-8").splitlines() == entries
    assert list(text_file_iter(path)) == entries
