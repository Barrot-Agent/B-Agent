import pytest
from barrot_agent.infinite_ingest.sources import SourceFetcher, infer_kind
from barrot_agent.infinite_ingest.models import IngestItem, FetchError

FIXTURE = """<?xml version="1.0"?>
<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">
  <GetRecord>
    <record>
      <metadata>
        <oai_dc:dc xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/"
                   xmlns:dc="http://purl.org/dc/elements/1.1/">
          <dc:title>Attention Is All You Need</dc:title>
          <dc:creator>Vaswani, A.</dc:creator>
          <dc:creator>Shazeer, N.</dc:creator>
          <dc:description>We propose a new architecture based on attention.</dc:description>
          <dc:date>2017-06-12</dc:date>
          <dc:identifier>https://arxiv.org/abs/1706.03762</dc:identifier>
        </oai_dc:dc>
      </metadata>
    </record>
  </GetRecord>
</OAI-PMH>"""


def test_infer_kind_routes_oai():
    assert infer_kind("https://repo.edu/oai?verb=GetRecord&identifier=x") == "paper"
    assert infer_kind("https://oai-pmh.example.org/oai") == "paper"


def test_oai_getrecord_extracts_fields(monkeypatch):
    f = SourceFetcher()
    monkeypatch.setattr(f, "_get", lambda url, *_a, **kw: FIXTURE)
    url = "https://repo.edu/oai?verb=GetRecord&metadataPrefix=oai_dc&identifier=oai:repo:1"
    doc = f.fetch(IngestItem(url=url, kind="auto"))
    assert doc.kind == "paper"
    assert "Attention" in doc.title
    assert "creator:" in doc.text and "Vaswani" in doc.text
    assert "Vaswani, A." in doc.extra["creators"]
    assert "attention" in doc.text.lower()
    assert doc.extra["descriptions"] == ["We propose a new architecture based on attention."]
    assert "2017-06-12" in doc.text
    assert doc.published == "2017-06-12"
    assert "1706.03762" in doc.text
    assert "https://arxiv.org/abs/1706.03762" in doc.extra["identifiers"]


def test_oai_explicit_kind_routes_to_harvester(monkeypatch):
    f = SourceFetcher()
    monkeypatch.setattr(f, "_get", lambda url, *_a, **kw: FIXTURE)
    url = "https://repo.edu/oai?verb=GetRecord&metadataPrefix=oai_dc&identifier=oai:repo:1"
    doc = f.fetch(IngestItem(url=url, kind="oai"))
    assert doc.kind == "paper"
    assert doc.title == "Attention Is All You Need"
    assert doc.published == "2017-06-12"


def test_oai_missing_verb_raises():
    f = SourceFetcher()
    with pytest.raises(FetchError, match="verb="):
        f.fetch(IngestItem(url="https://repo.edu/oai", kind="auto"))
    with pytest.raises(FetchError, match="verb="):
        f.fetch(IngestItem(url="https://repo.edu/oai?verb=", kind="auto"))


def test_oai_missing_record_raises(monkeypatch):
    f = SourceFetcher()
    monkeypatch.setattr(f, "_get", lambda url, *_a, **kw: "<OAI-PMH><error>bad</error></OAI-PMH>")
    with pytest.raises(FetchError, match="OAI-PMH error"):
        f.fetch(IngestItem(url="https://repo.edu/oai?verb=GetRecord&identifier=x", kind="auto"))
