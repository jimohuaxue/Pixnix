import json

import pytest
from pydantic import ValidationError

from pixnix.store import Paper, Shelf


def test_metadata_survives_reopen_and_partial_edits(tmp_path):
    shelf = Shelf(tmp_path)
    fields = {
        "url": "https://example.org/paper?lang=zh&v=2",
        "published": "2024-02-29",
        "impactFactor": "4.20",
        "impactYear": "2023",
    }
    with shelf.db(write=True) as db:
        original = shelf.save(db, {"title": "Sample", **fields})

    shelf = Shelf(tmp_path)
    with shelf.db(write=True) as db:
        saved = shelf.save(db, {"favorite": True}, original["id"])
        assert {k: saved[k] for k in fields} == fields
        assert saved["created"] == original["created"]
        assert saved["year"] == "2024"
        edited = shelf.save(db, {"published": "2025-07"}, original["id"])
        assert edited["published"] == "2025-07" and edited["year"] == "2025"
        assert edited["impactYear"] == "2023"


def test_old_metadata_reads_with_empty_defaults_without_rewriting(tmp_path):
    shelf = Shelf(tmp_path)
    raw = json.dumps({"title": "Legacy", "year": "2010"})
    with shelf.db(write=True) as db:
        db.execute(
            "INSERT INTO papers(id,normalized,meta,created) VALUES('old','legacy',?,1)",
            (raw,),
        )
        paper = shelf.paper(db, "old")
        assert paper["year"] == "2010" and paper["created"] == 1
        assert paper["url"] == paper["published"] == ""
        assert paper["impactFactor"] == paper["impactYear"] == ""
        assert db.execute("SELECT meta FROM papers").fetchone()[0] == raw


@pytest.mark.parametrize(
    "value", ["2024-2", "20240229", "2023-02-29", "2024-13", "0000"]
)
def test_invalid_publication_date_rejected(value):
    with pytest.raises(ValidationError, match="发表日期"):
        Paper(title="Test", published=value)
