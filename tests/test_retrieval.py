from pathlib import Path
from unittest.mock import Mock

import pytest

from app.services import retrieval


def test_manifest_covers_all_formats_and_offsets():
    chunks = list(retrieval.load_chunks())
    assert len({key[0] for key, _, _ in chunks}) == 15
    assert chunks == list(retrieval.load_chunks())
    assert {Path(meta[1]).suffix for _, meta, _ in chunks} == {".pdf", ".txt", ".md"}
    for (_, page, start), (_, source, end), content in chunks:
        pages = list(retrieval.extract_pages(retrieval.ROOT / source))
        assert pages[page - 1][start:end] == content


def test_long_unicode_page_keeps_exact_overlapping_slices():
    text = "Tài liệu 🔍 của dự án. " * 800
    chunks = list(retrieval.split_page(text))
    assert chunks[0][0] == 0
    assert chunks[-1][1] == len(text)
    for start, end, content in chunks:
        assert text[start:end] == content
    for (_, previous_end, _), (start, end, _) in zip(chunks, chunks[1:]):
        assert start < previous_end < end


@pytest.mark.parametrize(
    ("project", "question", "error"),
    [("BETA", "question", PermissionError), ("ALPHA", " ", ValueError)],
)
def test_rejects_bad_search_before_openai_or_db(project, question, error):
    connection, client = Mock(), Mock()
    with pytest.raises(error):
        retrieval.search(connection, client, question, project, {"ALPHA"})
    assert not connection.mock_calls
    assert not client.mock_calls
