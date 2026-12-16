"""Offline tests for Infinite Ingest source adapters."""

from __future__ import annotations

import json
import os
import unittest
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

from barrot_agent.infinite_ingest.models import (
    FetchError, IngestItem, RawRecord, sha256_text, utc_now,
)
from barrot_agent.infinite_ingest.transmuter import Transmuter
from barrot_agent.infinite_ingest.sources import SourceFetcher, infer_kind


PROTOCOLS_HTML = '''<!doctype html><html><head><title>Fallback title</title>
<script type="application/ld+json">{
  "@context": "https://schema.org",
  "@graph": [{"@type": ["CreativeWork", "ScholarlyArticle"],
    "headline": "Cell counting protocol",
    "description": "A reproducible cell counting method.",
    "identifier": "doi:10.17504/protocols.io.btqgnmtw",
    "datePublished": "2021-04-02T06:08:00Z",
    "author": [{"@type": "Person", "name": "A. Researcher"}],
    "keywords": ["leukocyte", "cell counting"]}]
}</script></head><body><main>Step one: prepare the sample.</main></body></html>'''

OAI_PAGE_ONE = """<?xml version="1.0"?>
<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"
 xmlns:dc="http://purl.org/dc/elements/1.1/">
<ListRecords>
<record><header><identifier>oai:repo:1</identifier><datestamp>2026-01-01</datestamp></header>
<metadata><oai_dc:dc xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/">
<dc:title>First institutional paper</dc:title>
<dc:creator>Jane Doe</dc:creator>
<dc:description>First abstract.</dc:description>
</oai_dc:dc></metadata></record>
</ListRecords><resumptionToken>page-2</resumptionToken></OAI-PMH>"""

OAI_PAGE_TWO = """<?xml version="1.0"?>
<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/"
 xmlns:dc="http://purl.org/dc/elements/1.1/">
<ListRecords>
<record><header><identifier>oai:repo:2</identifier><datestamp>2026-01-02</datestamp></header>
<metadata><oai_dc:dc xmlns:oai_dc="http://www.openarchives.org/OAI/2.0/oai_dc/">
<dc:title>Second institutional paper</dc:title>
<dc:subject>Open archives</dc:subject>
</oai_dc:dc></metadata></record>
</ListRecords><resumptionToken></resumptionToken></OAI-PMH>"""


class SourceAdapterTests(unittest.TestCase):
    def test_protocols_domain_is_inferred(self):
        self.assertEqual(infer_kind("https://www.protocols.io/view/example/abc"), "protocol")
        self.assertEqual(infer_kind("https://protocols.io/view/example/abc"), "protocol")

    def test_protocols_jsonld_graph_and_array_type(self):
        fetcher = SourceFetcher(http_get=lambda url, headers=None: PROTOCOLS_HTML)
        item = IngestItem(
            url="https://www.protocols.io/view/example/abc",
            kind="auto",
        )
        doc = fetcher.fetch(item)
        self.assertEqual(doc.kind, "protocol")
        self.assertEqual(doc.title, "Cell counting protocol")
        self.assertIn("Step one: prepare the sample.", doc.text)
        self.assertEqual(doc.published, "2021-04-02T06:08:00Z")
        self.assertEqual(doc.extra["doi"], "10.17504/protocols.io.btqgnmtw")
        self.assertEqual(doc.extra["authors"], ["A. Researcher"])
        self.assertEqual(doc.extra["keywords"], ["leukocyte", "cell counting"])

    def test_protocols_falls_back_to_page_text_without_jsonld(self):
        html = (
            "<html><head><title>Plain protocol</title></head>"
            "<body>Procedure text.</body></html>"
        )
        fetcher = SourceFetcher(http_get=lambda url, headers=None: html)
        doc = fetcher.fetch(
            IngestItem(url="https://protocols.io/view/plain/abc", kind="auto")
        )
        self.assertEqual(doc.title, "Plain protocol")
        self.assertIn("Procedure text", doc.text)
        self.assertEqual(doc.extra, {})

    def test_oai_pmh_follows_resumption_token_and_extracts_dublin_core(self):
        calls = []

        def transport(url, headers=None):
            calls.append(url)
            return OAI_PAGE_ONE if len(calls) == 1 else OAI_PAGE_TWO

        fetcher = SourceFetcher(http_get=transport)
        url = (
            "https://repository.example.edu/server/oai/request?"
            "verb=ListRecords&metadataPrefix=oai_dc"
        )
        doc = fetcher.fetch(IngestItem(url=url, kind="auto"))
        self.assertEqual(doc.kind, "paper")
        self.assertEqual(doc.extra["records_count"], 2)
        self.assertEqual(doc.extra["pages_fetched"], 2)
        self.assertEqual(doc.extra["oai_identifiers"], ["oai:repo:1", "oai:repo:2"])
        self.assertIn("First institutional paper", doc.text)
        self.assertIn("Second institutional paper", doc.text)
        self.assertIn("resumptionToken=page-2", calls[1])
        self.assertEqual(
            parse_qs(urlsplit(calls[1]).query),
            {"verb": ["ListRecords"], "resumptionToken": ["page-2"]},
        )
        self.assertFalse(doc.extra["pagination_truncated"])


    def test_oai_pmh_pagination_has_a_hard_page_cap(self):
        calls = []

        def transport(url, headers=None):
            calls.append(url)
            return OAI_PAGE_ONE

        fetcher = SourceFetcher(http_get=transport)
        url = "https://repository.example.edu/oai?verb=ListRecords&metadataPrefix=oai_dc"
        doc = fetcher.fetch(IngestItem(url=url, kind="auto"))
        self.assertEqual(len(calls), 5)
        self.assertEqual(doc.extra["pages_fetched"], 5)
        self.assertTrue(doc.extra["pagination_truncated"])
        self.assertEqual(doc.extra["resumption_token"], "page-2")

    def test_oai_pmh_rejects_document_type_declarations(self):
        xml = (
            '<!DOCTYPE OAI-PMH [<!ENTITY x "unsafe">]>'
            '<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">'
            "</OAI-PMH>"
        )
        fetcher = SourceFetcher(http_get=lambda url, headers=None: xml)
        item = IngestItem(
            url="https://repository.example.edu/oai?verb=ListRecords",
            kind="auto",
        )
        with self.assertRaisesRegex(FetchError, "prohibited"):
            fetcher.fetch(item)

    def test_oai_pmh_accepts_explicit_paper_kind_and_getrecord(self):
        xml = '''<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">
        <GetRecord><record><header><identifier>oai:repo:3</identifier></header>
        <metadata><dc><title>One record</title><creator>Researcher</creator></dc></metadata>
        </record></GetRecord></OAI-PMH>'''
        fetcher = SourceFetcher(http_get=lambda url, headers=None: xml)
        url = (
            "https://repo.example/oai?verb=GetRecord&"
            "identifier=oai%3Arepo%3A3&metadataPrefix=oai_dc"
        )
        doc = fetcher.fetch(IngestItem(url=url, kind="paper"))
        self.assertIn("One record", doc.text)
        self.assertEqual(doc.extra["records_count"], 1)

    def test_oai_pmh_errors_are_not_silently_ingested(self):
        xml = '''<OAI-PMH xmlns="http://www.openarchives.org/OAI/2.0/">
        <error code="noRecordsMatch">No records match.</error></OAI-PMH>'''
        fetcher = SourceFetcher(http_get=lambda url, headers=None: xml)
        with self.assertRaisesRegex(FetchError, "noRecordsMatch"):
            item = IngestItem(
                url="https://repo.example/oai?verb=ListRecords",
                kind="auto",
            )
            fetcher.fetch(item)

    def test_protocol_documents_flow_into_extractive_memory(self):
        text = (
            "The sample was incubated at 37 degrees Celsius for 20 minutes. "
            "The solution was diluted before the cells were counted under a microscope."
        )
        record = RawRecord(
            url="https://www.protocols.io/view/example/abc",
            kind="protocol",
            title="Cell counting protocol",
            sha256=sha256_text(text),
            text=text,
            fetched_at=utc_now(),
        )
        memories = Transmuter().transmute(record, capability="lab_methods")
        self.assertTrue(memories)
        self.assertTrue(all(memory.kind == "fact" for memory in memories))
        self.assertTrue(all("protocol" in memory.tags for memory in memories))
        self.assertTrue(any("incubated" in memory.statement for memory in memories))

    def test_pubmed_uses_optional_ncbi_api_key(self):
        seen = []

        def transport(url, headers=None):
            seen.append(url)
            return (
                "<ArticleTitle>Test title</ArticleTitle>"
                "<AbstractText>Test abstract.</AbstractText>"
            )

        fetcher = SourceFetcher(http_get=transport)
        with patch.dict(os.environ, {"NCBI_API_KEY": "test-key"}):
            item = IngestItem(url="https://pubmed.ncbi.nlm.nih.gov/12345678/")
            doc = fetcher._pubmed(item, "paper")
        self.assertIn("Test abstract", doc.text)
        self.assertEqual(parse_qs(urlsplit(seen[0]).query)["api_key"], ["test-key"])

    def test_openalex_uses_optional_mailto_polite_pool(self):
        seen = []

        def transport(url, headers=None):
            seen.append(url)
            return json.dumps(
                {
                    "title": "Test work",
                    "abstract_inverted_index": {"Abstract": [0], "text.": [1]},
                }
            )

        fetcher = SourceFetcher(http_get=transport)
        with patch.dict(os.environ, {"OPENALEX_MAILTO": "research@example.org"}):
            doc = fetcher._openalex(
                IngestItem(url="https://openalex.org/W123"), "paper"
            )
        self.assertIn("Abstract text", doc.text)
        self.assertEqual(parse_qs(urlsplit(seen[0]).query)["mailto"], ["research@example.org"])


if __name__ == "__main__":
    unittest.main()
