import httpx
import pytest

from pixnix import discovery


@pytest.mark.parametrize(
    ("raw", "doi"),
    [
        ("  DOI: 10.1234/ABC.5  ", "10.1234/abc.5"),
        ("https://doi.org/10.1000%2FA.B?x=y#part", "10.1000/a.b"),
        (
            "http://dx.doi.org/10.1016/S0011-1000(03)00001-0",
            "10.1016/s0011-1000(03)00001-0",
        ),
        ("10.5555/foo(bar)", "10.5555/foo(bar)"),
        ("10.5555/bad doi", ""),
        ("https://other.test/10.1234/abc", ""),
        ("doi:10.123/no", ""),
        ("10.1234/", ""),
        ("not a DOI", ""),
        ("", ""),
    ],
)
def test_normalize_doi(raw, doi):
    assert discovery.normalize_doi(raw) == doi


@pytest.fixture(autouse=True)
def crossref(monkeypatch):
    """Intercept all HTTP, including accidental network calls during file conversion."""
    requests, replies = [], []

    def send(client, request, **kwargs):
        assert request.method == "GET" and request.url.host == "api.crossref.org"
        requests.append(request.url)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, int):
            return httpx.Response(reply, request=request)
        return httpx.Response(
            200, json={"status": "ok", "message": reply}, request=request
        )

    monkeypatch.setattr(httpx.Client, "send", send)
    return requests, replies


def test_search_by_doi_url_maps_work_and_cleans_markup(crossref):
    requests, replies = crossref
    replies.append(
        {
            "DOI": "10.1234/EXAMPLE",
            "URL": "https://example.org/article",
            "title": ["A <i>simple</i> test"],
            "author": [{"given": "Grace", "family": "Hopper"}, {"name": "X Group"}],
            "published-print": {"date-parts": [[2020, 1]]},
            "container-title": ["A &amp; B"],
            "volume": "12",
            "issue": "2",
            "page": "10-12",
            "abstract": "<jats:p>A &amp; B</jats:p><jats:p>End.</jats:p>",
        }
    )
    assert discovery.search("https://doi.org/10.1234/Example?x=1") == [
        {
            "title": "A simple test",
            "authors": "Grace Hopper; X Group",
            "year": "2020",
            "published": "2020-01",
            "url": "https://example.org/article",
            "doi": "10.1234/example",
            "journal": "A & B",
            "abstract": "A & B End.",
            "volume": "12",
            "issue": "2",
            "pages": "10-12",
        }
    ]
    assert requests[0].path == "/works/10.1234/example"
    assert not requests[0].query


def test_keyword_search_skips_duplicates_and_untitled_works(crossref):
    requests, replies = crossref
    replies.append(
        {
            "items": [
                {
                    "DOI": "10.1234/1",
                    "title": ["First"],
                    "issued": {"date-parts": [[2019]]},
                },
                {"DOI": "10.1234/1", "title": ["Duplicate"]},
                {"DOI": "10.1234/2", "title": []},
                {
                    "DOI": "10.1234/3",
                    "title": ["Last"],
                    "article-number": "e123",
                    "published": {"date-parts": [[2024, 2, 29]]},
                    "URL": "https://example.org/last",
                },
                {"DOI": "10.1234/4", "title": ["Over limit"]},
            ]
        }
    )
    result = discovery.search("  ocean optics  ", limit=2)
    assert [x["title"] for x in result] == ["First", "Last"]
    assert result[0]["year"] == "2019"
    assert result[0]["published"] == "2019" and result[0]["url"] == ""
    assert result[1]["published"] == "2024-02-29"
    assert result[1]["url"] == "https://example.org/last"
    assert "URL" in requests[0].params["select"].split(",")
    assert result[1]["pages"] == "e123" and result[1]["authors"] == ""
    assert requests[0].params["query.bibliographic"] == "ocean optics"
    assert requests[0].params["rows"] == "2"


@pytest.mark.parametrize(
    "query, limit",
    [
        ("", 1),
        ("doi:broken", 1),
        ("10.1234/", 1),
        ("https://doi.org/not-a-doi", 1),
        ("ocean", 0),
    ],
)
def test_search_rejects_invalid_inputs_offline(query, limit, crossref):
    with pytest.raises(ValueError, match="[一-龥]"):
        discovery.search(query, limit)
    assert not crossref[0]


@pytest.mark.parametrize(
    "reply", [404, 429, 503, httpx.ReadTimeout("timeout"), None, {"items": None}]
)
def test_search_errors_in_chinese(reply, crossref):
    crossref[1].append(reply)
    with pytest.raises(ValueError, match="[一-龥]"):
        discovery.search("10.1234/X" if reply == 404 else "ocean")


def test_related_batches_reference_dois_and_preserves_citation_order(crossref):
    requests, replies = crossref
    replies.extend(
        [
            {
                "DOI": "10.1234/main",
                "title": ["Source"],
                "reference": [
                    {"DOI": "10.1234/main"},
                    {"DOI": "10.1234/B"},
                    {"DOI": "10.1234/b"},
                    {"unstructured": "Unparsed"},
                    {"DOI": "10.1234/A"},
                ],
            },
            {
                "items": [
                    {"DOI": "10.1234/a", "title": ["A"]},
                    {"DOI": "10.1234/b", "title": ["B"]},
                    {"DOI": "10.1234/not-cited", "title": ["Not cited"]},
                ]
            },
        ]
    )
    papers = discovery.related("https://doi.org/10.1234/Main", "Local note")
    assert [p["title"] for p in papers] == ["B", "A"]
    assert all(p["relation"] == "本文引用的参考文献" for p in papers)
    assert requests[1].params["filter"] == "doi:10.1234/b,doi:10.1234/a"
    assert len(requests) == 2


def test_related_uses_deposited_titles_even_without_reference_dois(crossref):
    requests, replies = crossref
    replies.append(
        {
            "title": ["Public title"],
            "reference": [
                {
                    "article-title": "Early work",
                    "author": "L Chen",
                    "year": 1999,
                    "journal-title": "Optics",
                    "first-page": "13",
                },
                {"unstructured": "Do not guess a title from arbitrary citation text"},
            ],
        }
    )
    (result,) = discovery.related("10.1234/main", "")
    assert result["title"] == "Early work" and result["authors"] == "L Chen"
    assert result["journal"] == "Optics" and result["year"] == "1999"
    assert result["published"] == "1999" and result["url"] == ""
    assert result["relation"] == "本文引用的参考文献" and not result["doi"]
    assert len(requests) == 1


@pytest.mark.parametrize("batch_fails", [False, True])
def test_related_topic_fallback_uses_public_title_not_local_metadata(
    batch_fails, crossref
):
    requests, replies = crossref
    source = {"DOI": "10.1234/main", "title": ["Public title"]}
    replies.append(source)
    if batch_fails:
        source["reference"] = [{"DOI": "10.1234/cited"}]
        replies.append(503)
    replies.append({"items": [source, {"DOI": "10.1234/other", "title": ["Other"]}]})
    result = discovery.related("10.1234/main", "UNPUBLISHED", limit=1)
    assert [p["title"] for p in result] == ["Other"]
    assert result[0]["relation"] == "题名主题匹配（未经引用核实）"
    assert requests[-1].params["query.title"] == "Public title"
    assert all("UNPUBLISHED" not in str(url) for url in requests)


def test_related_explicit_public_title_only_excludes_self(crossref):
    crossref[1].append({"items": [{"title": ["Test"]}, {"title": ["Other"]}]})
    result = discovery.related("", "Test")
    assert [p["title"] for p in result] == ["Other"]
    assert "匹配" in result[0]["relation"]


def test_related_rejects_empty_input(crossref):
    with pytest.raises(ValueError, match="[一-龥]"):
        discovery.related("", "")
    assert not crossref[0]


def test_related_broadens_topic_when_all_titles_are_identical(crossref):
    requests, replies = crossref
    replies.extend(
        [
            {
                "items": [
                    {"title": ["Gravitational Waves"], "DOI": "10.1234/1"},
                    {"title": ["Gravitational waves"], "DOI": "10.1234/2"},
                ]
            },
            {"items": [{"title": ["Detecting gravitational waves"]}]},
        ]
    )
    papers = discovery.related("", "gravitational waves", limit=1)
    assert [p["title"] for p in papers] == ["Detecting gravitational waves"]
    assert requests[-1].params["query.bibliographic"] == "gravitational waves"


def test_import_bibtex_handles_biblatex_tex_and_protected_group_names():
    text = r"""@inproceedings{local, title={Some {DNA} \& 中文},
        author={M{\"u}ller, Alex and {Research and Development} and 王明},
        date={2021-09-30}, booktitle={Symposium}, volume=21, number={3},
        pages={19--24}, doi={https://doi.org/10.1234/ABC}, abstract={Notes}}
    @online{site, title="Other title", url={https://doi.org/10.1234/X}}"""
    a, b = discovery.import_records(text, "bib")
    assert a == {
        "itemType": "conference",
        "citeKey": "local",
        "title": "Some DNA & 中文",
        "authors": "Müller, Alex; Research and Development; 王明",
        "year": "2021",
        "published": "2021-09-30",
        "url": "",
        "journal": "Symposium",
        "volume": "21",
        "issue": "3",
        "pages": "19-24",
        "doi": "10.1234/abc",
        "abstract": "Notes",
    }
    assert b["title"] == "Other title" and b["doi"] == "10.1234/x"
    assert b["url"] == "https://doi.org/10.1234/X" and b["published"] == ""
    assert "id" not in b and b["authors"] == ""


def test_import_ris_handles_alternate_fields_and_bom():
    text = (
        "\ufeffTY  - JOUR\r\nT1  - Analysis\r\nA1  - 李明\r\nA1  - Smith, Jo\r\n"
        "JF  - Full Journal\r\nPY  - 2020\r\nY1  - 2020/02/01\r\nVL  - 3\r\nIS  - 4\r\n"
        "UR  - https://example.org/analysis\r\n"
        "SP  - 12\r\nEP  - 44\r\nN2  - Summary\r\nDO  - DOI:10.1234/D\r\nER  -\r\n"
    )
    assert discovery.import_records(text, "ris") == [
        {
            "itemType": "journal",
            "title": "Analysis",
            "authors": "李明; Smith, Jo",
            "year": "2020",
            "published": "2020-02-01",
            "url": "https://example.org/analysis",
            "journal": "Full Journal",
            "volume": "3",
            "issue": "4",
            "pages": "12-44",
            "doi": "10.1234/d",
            "abstract": "Summary",
        }
    ]


@pytest.mark.parametrize(
    "fmt, data",
    [
        ("other", "@article{a,title={Valid}}"),
        ("bib", ""),
        ("ris", "bad"),
        ("bib", "@article{a,title={broken"),
        ("bib", "@article{x,title=unknown}"),
        ("bib", "@article{a,author={Li}}"),
        ("ris", "TY  - JOUR\nAU  - Li\nER  -"),
        ("bib", "@article{a,title={Valid}}\n@article{b,title={broken"),
        ("ris", "TY  - JOUR\nTI  - Complete\nER  -\nTY  - JOUR\nTI  - Incomplete"),
    ],
)
def test_import_errors_in_chinese_instead_of_silent_data_loss(fmt, data):
    with pytest.raises(ValueError, match="[一-龥]"):
        discovery.import_records(data, fmt)


@pytest.mark.parametrize(
    "fmt, source, expected",
    [
        ("bib", "@article{x,title={A},year=2024,month=jan}", "2024-01"),
        ("bib", "@article{x,title={A},year={2021}}", "2021"),
        ("ris", "TY  - JOUR\nTI  - A\nPY  - 2021/07//\nER  -", "2021-07"),
        ("ris", "TY  - JOUR\nTI  - A\nPY  - 2021\nDA  - 2021/7/4\nER  -", "2021-07-04"),
    ],
)
def test_import_retains_date_precision(fmt, source, expected):
    (paper,) = discovery.import_records(source, fmt)
    assert paper["published"] == expected and paper["year"] == expected[:4]


@pytest.mark.parametrize("fmt", ["bib", "ris"])
@pytest.mark.parametrize("published", ["2024", "2024-02", "2024-02-29"])
def test_export_round_trip_uses_only_publication_fields(fmt, published, crossref):
    paper = {
        "title": "中文 & Müller: 10% #1",
        "authors": "Jane Doe; Li, Ming; Art and Science",
        "year": "2024",
        "published": published,
        "url": "https://example.org/a_b?x=%20&y=1#part",
        "journal": "A & B",
        "volume": "7",
        "issue": "2",
        "pages": "75-89",
        "doi": "10.1234/a_b",
        "abstract": "A study with $5 and α.",
    }
    records = [
        dict(paper, id="PRIVATE_ID", notes="PRIVATE_NOTES", impactFactor="PRIVATE_IF"),
        {"title": "Second"},
    ]
    data = discovery.export_records(records, fmt)
    assert "PRIVATE" not in data
    if fmt == "bib":
        assert (
            data.startswith("@article{")
            and "Jane Doe and Li, Ming and {Art and Science}" in data
        )
        assert r"10\% \#1" in data and "75--89" in data
        assert f"date = {{{published}}}" in data and "url = {https://" in data
    else:
        assert (
            data.startswith("TY  - JOUR") and "AU  - Jane Doe\nAU  - Li, Ming" in data
        )
        assert "SP  - 75" in data and "EP  - 89" in data
        assert "DA  - " + published.replace("-", "/") in data
        assert "UR  - " + paper["url"] in data
    first, second = discovery.import_records(data, fmt)
    assert first == {**paper, "itemType": "journal", "citeKey": "pixnix1"}
    assert second["title"] == "Second" and second["citeKey"] == "pixnix2"
    assert not crossref[0]


@pytest.mark.parametrize(
    "fmt, records", [("bib", []), ("ris", [{}]), ("csv", [{"title": "X"}])]
)
def test_export_validation(fmt, records):
    with pytest.raises(ValueError, match="[一-龥]"):
        discovery.export_records(records, fmt)


@pytest.mark.parametrize("fmt", ["bib", "ris"])
def test_literal_tex_and_multiline_metadata_cannot_add_records(fmt):
    title = r"W {1} ^ 2 \beta } ~ 25%"
    paper = {"title": title, "abstract": "text\nER  -\nTY  - JOUR\nTI  - Example"}
    (result,) = discovery.import_records(discovery.export_records([paper], fmt), fmt)
    assert result["title"] == title
    assert "Example" in result["abstract"]
