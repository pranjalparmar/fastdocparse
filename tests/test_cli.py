"""Tests for the CLI entrypoint."""

import json
import os
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, patch

import pymupdf
import pytest
from PIL import Image
from typer.testing import CliRunner

from fastdocparse import __version__
from fastdocparse.cli import _bundled_schema_files, app
from fastdocparse.config import ExtractionConfig
from fastdocparse.parsing import BBox, ParsedElement

runner = CliRunner()
REPO_ROOT = Path(__file__).parent.parent
SAMPLE_IMAGE = REPO_ROOT / "sample_invoice.png"
INVOICE_SCHEMA_PATH = REPO_ROOT / "src" / "fastdocparse" / "schemas" / "invoice.json"


def _mock_openai_returning(content: str):
    mock_client = MagicMock()
    mock_client.chat.completions.create.return_value.choices = [MagicMock(message=MagicMock(content=content))]
    return mock_client


def test_extract_command_success():
    fake_result = json.dumps({
        "invoice_number": "INV-1", "invoice_date": None, "exporter_name": None,
        "exporter_address": None, "importer_name": None, "importer_address": None,
        "currency": None, "total_price": None, "line_items": [],
    })
    with patch("fastdocparse.llm_client.OpenAI", return_value=_mock_openai_returning(fake_result)):
        result = runner.invoke(app, ["extract", str(SAMPLE_IMAGE), str(INVOICE_SCHEMA_PATH), "--api-key", "test-key"])

    assert result.exit_code == 0
    payload = json.loads(result.output)
    assert payload["invoice_number"]["value"] == "INV-1"
    assert "_meta" in payload


def test_extract_command_no_credentials_shows_friendly_message():
    """No --api-key, no --base-url, and no relevant env vars set: should fail fast with
    setup guidance instead of reaching the network and getting an OpenAI auth error."""
    result = runner.invoke(
        app,
        ["extract", str(SAMPLE_IMAGE), str(INVOICE_SCHEMA_PATH)],
        env={"LLM_API_KEY": "", "OPENAI_API_KEY": "", "FASTDOCPARSE_BASE_URL": ""},
    )

    assert result.exit_code == 1
    assert "no LLM credentials configured" in result.output
    assert "OPENAI_API_KEY" in result.output
    assert "--base-url" in result.output


def test_extract_command_treats_blank_env_var_as_absent():
    """A blank/empty env var (e.g. LLM_API_KEY="") must still trigger the friendly
    credentials message, not silently bypass it into LLMClient's dummy-key fallback."""
    result = runner.invoke(
        app,
        ["extract", str(SAMPLE_IMAGE), str(INVOICE_SCHEMA_PATH)],
        env={"LLM_API_KEY": "   ", "OPENAI_API_KEY": "", "FASTDOCPARSE_BASE_URL": ""},
    )

    assert result.exit_code == 1
    assert "no LLM credentials configured" in result.output


def test_extract_command_accepts_openai_api_key_env_var():
    """README documents `export OPENAI_API_KEY=...` as valid setup; the --api-key
    option must actually read it, not just the fastdocparse-specific LLM_API_KEY."""
    fake_result = json.dumps({
        "invoice_number": "INV-1", "invoice_date": None, "exporter_name": None,
        "exporter_address": None, "importer_name": None, "importer_address": None,
        "currency": None, "total_price": None, "line_items": [],
    })
    with patch("fastdocparse.llm_client.OpenAI", return_value=_mock_openai_returning(fake_result)):
        result = runner.invoke(
            app,
            ["extract", str(SAMPLE_IMAGE), str(INVOICE_SCHEMA_PATH)],
            env={"OPENAI_API_KEY": "sk-from-env"},
        )

    assert result.exit_code == 0


def test_extract_command_accepts_model_and_base_url_env_vars():
    """FASTDOCPARSE_MODEL / FASTDOCPARSE_BASE_URL should work as flag-free config for
    local-model users who don't want to repeat --model/--base-url on every command."""
    fake_result = json.dumps({
        "invoice_number": "INV-1", "invoice_date": None, "exporter_name": None,
        "exporter_address": None, "importer_name": None, "importer_address": None,
        "currency": None, "total_price": None, "line_items": [],
    })
    with patch("fastdocparse.llm_client.OpenAI", return_value=_mock_openai_returning(fake_result)) as mock_openai:
        result = runner.invoke(
            app,
            ["extract", str(SAMPLE_IMAGE), str(INVOICE_SCHEMA_PATH)],
            env={
                "FASTDOCPARSE_MODEL": "llama3.2",
                "FASTDOCPARSE_BASE_URL": "http://localhost:11434/v1",
                "LLM_API_KEY": "ollama",
            },
        )

    assert result.exit_code == 0
    mock_openai.assert_called_once_with(base_url="http://localhost:11434/v1", api_key="ollama", timeout=60.0)
    assert mock_openai.return_value.chat.completions.create.call_args.kwargs["model"] == "llama3.2"


def test_version_flag_prints_package_version():
    result = runner.invoke(app, ["--version"])

    assert result.exit_code == 0
    assert result.output.strip() == f"fastdocparse {__version__}"


def test_bundled_schema_files_include_yaml_extensions(tmp_path):
    for filename in ("invoice.json", "receipt.yaml", "shipment.yml"):
        (tmp_path / filename).touch()
    (tmp_path / "notes.txt").touch()

    assert [path.name for path in _bundled_schema_files(tmp_path)] == [
        "invoice.json",
        "receipt.yaml",
        "shipment.yml",
    ]

def test_extract_command_rejects_unsupported_extension(tmp_path):
    bad_file = tmp_path / "resume.docx"
    bad_file.write_text("not a real document")

    result = runner.invoke(app, ["extract", str(bad_file), str(INVOICE_SCHEMA_PATH)])

    assert result.exit_code == 1
    assert "Unsupported file type" in result.output


def test_inspect_command_displays_inferred_invoice_rows_and_saves_json(tmp_path):
    invoice = REPO_ROOT / "synthetic-customs-docs" / "A10_Proforma_Differential_AT-UK.pdf"
    if not invoice.is_file():
        return
    output_path = tmp_path / "parsed.json"

    result = runner.invoke(app, ["inspect", str(invoice), "--output", str(output_path)])

    assert result.exit_code == 0, result.output
    assert "2 tables" not in result.output
    assert "inferred" in result.output
    assert "87085055" in result.output
    assert "1.650,00" in result.output
    assert "920,00" in result.output
    assert "2.570,00" in result.output
    assert output_path.is_file()
    parsed_json = json.loads(output_path.read_text())
    assert parsed_json["pages"][0]["elements"]


def test_inspect_command_writes_markdown_when_output_has_md_extension(tmp_path):
    invoice = REPO_ROOT / "synthetic-customs-docs" / "A10_Proforma_Differential_AT-UK.pdf"
    if not invoice.is_file():
        return
    markdown_path = tmp_path / "invoice-parse.md"

    result = runner.invoke(app, ["inspect", str(invoice), "--output", str(markdown_path)])

    assert result.exit_code == 0, result.output
    assert markdown_path.is_file()
    markdown = markdown_path.read_text()
    assert markdown.startswith("# Parsed document:")
    assert "| Description | Tariff code | Currency | Price |" in markdown
    assert "1.650,00" in markdown and "920,00" in markdown
    assert "2.570,00" in markdown
    assert "cell_bboxes_pt" in markdown
    table_rows = [line for line in markdown.splitlines() if line.startswith("| ")]
    assert len(table_rows) == 4
    assert table_rows[2].endswith("1.650,00 |")
    assert table_rows[3].endswith("920,00 |")


def test_inspect_markdown_renders_image_geometry_and_caption_relation(tmp_path):
    image_stream = BytesIO()
    Image.new("RGB", (20, 12), "blue").save(image_stream, format="PNG")
    pdf = pymupdf.open()
    page = pdf.new_page(width=300, height=400)
    page.insert_image(pymupdf.Rect(40, 100, 140, 160), stream=image_stream.getvalue())
    page.insert_text((40, 180), "Figure 1: Sample diagram", fontsize=10)
    pdf_path = tmp_path / "figure.pdf"
    pdf.save(pdf_path)
    pdf.close()

    result = runner.invoke(app, ["inspect", str(pdf_path), "--format", "markdown"])

    assert result.exit_code == 0, result.output
    assert "### Figures and images" in result.output
    assert "embedded_image" in result.output
    assert "bbox_pt: (40.0, 100.0, 140.0, 160.0)" in result.output
    assert "Caption: Figure 1: Sample diagram" in result.output
    assert "### Other text" not in result.output


def test_inspect_markdown_renders_ocr_as_compact_positioned_list(tmp_path):
    image_stream = BytesIO()
    Image.new("RGB", (20, 12), "white").save(image_stream, format="PNG")
    pdf = pymupdf.open()
    page = pdf.new_page(width=300, height=400)
    page.insert_image(page.rect, stream=image_stream.getvalue(), keep_proportion=False)
    pdf_path = tmp_path / "scan.pdf"
    pdf.save(pdf_path)
    pdf.close()

    with patch(
        "fastdocparse.parsing.pdf._ocr_page_elements",
        return_value=[
            ParsedElement(
                type="text_block",
                text="Scanned text",
                bbox=BBox(0.1, 0.2, 0.3, 0.22),
                source="positioned_ocr",
            )
        ],
    ):
        result = runner.invoke(app, ["inspect", str(pdf_path), "--format", "markdown"])

    assert result.exit_code == 0, result.output
    assert "### Positioned OCR lines (reading order is approximate)" in result.output
    assert "| Y position (pt) | X range (pt) | Text | Confidence |" in result.output
    assert "| 80.0 | 30.0–90.0 | Scanned text |  |" in result.output


def test_extract_command_reports_bad_schema_cleanly(tmp_path):
    bad_schema = tmp_path / "bad_schema.json"
    bad_schema.write_text('{"name": "Bad", "fields": "not a list"}')

    result = runner.invoke(app, ["extract", str(SAMPLE_IMAGE), str(bad_schema), "--api-key", "test-key"])

    assert result.exit_code == 1
    assert "Could not load schema" in result.output


def test_extract_command_writes_output_file(tmp_path):
    fake_result = json.dumps({
        "invoice_number": "INV-1", "invoice_date": None, "exporter_name": None,
        "exporter_address": None, "importer_name": None, "importer_address": None,
        "currency": None, "total_price": None, "line_items": [],
    })
    output_path = tmp_path / "result.json"
    with patch("fastdocparse.llm_client.OpenAI", return_value=_mock_openai_returning(fake_result)):
        result = runner.invoke(app, ["extract", str(SAMPLE_IMAGE), str(INVOICE_SCHEMA_PATH), "--output", str(output_path), "--api-key", "test-key"])

    assert result.exit_code == 0
    assert output_path.exists()
    assert json.loads(output_path.read_text())["invoice_number"]["value"] == "INV-1"


def test_schema_from_text_success(tmp_path):
    fake_schema = json.dumps({
        "name": "ShipmentManifest",
        "fields": [{"name": "bill_of_lading", "description": "B/L number", "required": True}],
    })
    output_path = tmp_path / "generated.json"
    with patch("fastdocparse.llm_client.OpenAI", return_value=_mock_openai_returning(fake_schema)):
        result = runner.invoke(app, ["schema-from-text", "the bill of lading number", "--output", str(output_path), "--api-key", "test-key"])

    assert result.exit_code == 0
    assert output_path.exists()
    saved = json.loads(output_path.read_text())
    assert saved["name"] == "ShipmentManifest"

def test_schema_from_text_from_file_success(tmp_path):
    description = 'Extract the "bill of lading" number.\nIt is required.'
    description_path = tmp_path / "description.txt"
    description_path.write_text(description, encoding="utf-8")
    fake_schema = json.dumps({
        "name": "ShipmentManifest",
        "fields": [{
            "name": "bill_of_lading",
            "description": "B/L number",
            "required": True,
        }],
    })
    output_path = tmp_path / "generated.json"
    mock_client = _mock_openai_returning(fake_schema)
    with patch("fastdocparse.llm_client.OpenAI", return_value=mock_client):
        result = runner.invoke(app, [
            "schema-from-text",
            "--from-file", str(description_path),
            "--output", str(output_path),
            "--api-key", "test-key",
        ])
    assert result.exit_code == 0, result.output

    saved = json.loads(output_path.read_text())
    assert saved["name"] == "ShipmentManifest"

    mock_client.chat.completions.create.assert_called_once()
    messages = mock_client.chat.completions.create.call_args.kwargs["messages"]
    assert description in messages[0]["content"]


def test_schema_from_text_stdin_success(tmp_path):
    description = 'Extract the invoice number – café.\nInclude the total amount.\n'
    fake_schema = json.dumps({
        "name": "Invoice",
        "fields": [{"name": "invoice_number", "description": "Invoice number", "required": True}],
    })
    output_path = tmp_path / "generated.json"
    mock_client = _mock_openai_returning(fake_schema)
    with patch("fastdocparse.llm_client.OpenAI", return_value=mock_client):
        result = runner.invoke(app, [
            "schema-from-text", "-", "--output", str(output_path), "--api-key", "test-key",
        ], input=description)

    assert result.exit_code == 0, result.output
    assert json.loads(output_path.read_text())["name"] == "Invoice"
    mock_client.chat.completions.create.assert_called_once()
    messages = mock_client.chat.completions.create.call_args.kwargs["messages"]
    assert description in messages[0]["content"]


@pytest.mark.parametrize("description", ["", " \n\t"])
def test_schema_from_text_rejects_empty_stdin(tmp_path, description):
    output_path = tmp_path / "generated.json"

    with patch("fastdocparse.cli.LLMClient") as mock_client:
        result = runner.invoke(app, [
            "schema-from-text", "-", "--output", str(output_path),
        ], input=description)

    assert result.exit_code == 1
    assert "Description from stdin must not be empty." in result.output
    mock_client.assert_not_called()
    assert not output_path.exists()


def test_schema_from_text_rejects_unreadable_stdin(tmp_path):
    output_path = tmp_path / "generated.json"

    with (
        patch("fastdocparse.cli.typer.get_text_stream", side_effect=OSError("Read failed")),
        patch("fastdocparse.cli.LLMClient") as mock_client,
    ):
        result = runner.invoke(app, [
            "schema-from-text", "-", "--output", str(output_path),
        ])

    assert result.exit_code == 1
    assert "Could not read description from stdin: Read failed" in result.output
    mock_client.assert_not_called()
    assert not output_path.exists()


@pytest.mark.parametrize("description", ["Extract name", "-"])
def test_schema_from_text_rejects_both_inputs(tmp_path, description):
    output_path = tmp_path / "generated.json"

    with patch("fastdocparse.cli.LLMClient") as mock_client:
        result = runner.invoke(app, [
            "schema-from-text",
            description,
            "--from-file", str(tmp_path / "description.txt"),
            "--output", str(output_path),
        ])

    assert result.exit_code == 1
    assert "not both" in result.output
    mock_client.assert_not_called()
    assert not output_path.exists()

def test_schema_from_text_rejects_missing_input(tmp_path):
    output_path = tmp_path / "generated.json"

    with patch("fastdocparse.cli.LLMClient") as mock_client:
        result = runner.invoke(app, [
            "schema-from-text",
            "--output", str(output_path),
        ])

    assert result.exit_code == 1
    assert "Provide an inline description or --from-file." in result.output
    mock_client.assert_not_called()
    assert not output_path.exists()

def test_schema_from_text_rejects_missing_file(tmp_path):
    output_path = tmp_path / "generated.json"

    with patch("fastdocparse.cli.LLMClient") as mock_client:
        result = runner.invoke(app, [
            "schema-from-text",
            "--from-file", str(tmp_path / "missing.txt"),
            "--output", str(output_path),
        ])

    assert result.exit_code == 1
    assert "Could not read description file:" in result.output
    mock_client.assert_not_called()
    assert not output_path.exists()

@pytest.mark.parametrize("content", [
    b"",
    b"   \n\t",
    b"\xef\xbb\xbf   \n\t",
])
def test_schema_from_text_rejects_empty_file(tmp_path, content):
    description_path = tmp_path / "description.txt"
    description_path.write_bytes(content)
    output_path = tmp_path / "generated.json"

    with patch("fastdocparse.cli.LLMClient") as mock_client:
        result = runner.invoke(app, [
            "schema-from-text",
            "--from-file", str(description_path),
            "--output", str(output_path),
        ])

    assert result.exit_code == 1
    assert "Description file must not be empty." in result.output
    mock_client.assert_not_called()
    assert not output_path.exists()

def test_schema_from_text_rejects_invalid_encoding(tmp_path):
    description_path = tmp_path / "description.txt"
    description_path.write_bytes(b"\xff\xfe")
    output_path = tmp_path / "generated.json"

    with patch("fastdocparse.cli.LLMClient") as mock_client:
        result = runner.invoke(app, [
            "schema-from-text",
            "--from-file", str(description_path),
            "--output", str(output_path),
        ])

    assert result.exit_code == 1
    assert "Could not read description file:" in result.output
    mock_client.assert_not_called()
    assert not output_path.exists()

def test_schema_from_text_rejects_directory(tmp_path):
    output_path = tmp_path / "generated.json"

    with patch("fastdocparse.cli.LLMClient") as mock_client:
        result = runner.invoke(app, [
            "schema-from-text",
            "--from-file", str(tmp_path),
            "--output", str(output_path),
        ])

    assert result.exit_code == 1
    assert "Could not read description file:" in result.output
    mock_client.assert_not_called()
    assert not output_path.exists()

def test_schema_from_text_rejects_unreadable_file(tmp_path):
    description_path = tmp_path / "description.txt"
    description_path.write_text("Extract name", encoding="utf-8")
    output_path = tmp_path / "generated.json"

    with (
        patch("pathlib.Path.read_text", side_effect=PermissionError("Access denied")),
        patch("fastdocparse.cli.LLMClient") as mock_client,
    ):
        result = runner.invoke(app, [
            "schema-from-text",
            "--from-file", str(description_path),
            "--output", str(output_path),
        ])

    assert result.exit_code == 1
    assert "Could not read description file:" in result.output
    assert "Access denied" in result.output
    mock_client.assert_not_called()
    assert not output_path.exists()

def test_extract_command_creates_missing_output_directory(tmp_path):
    fake_result = json.dumps({
        "invoice_number": "INV-1", "invoice_date": None, "exporter_name": None,
        "exporter_address": None, "importer_name": None, "importer_address": None,
        "currency": None, "total_price": None, "line_items": [],
    })
    output_path = tmp_path / "nested" / "dir" / "result.json"
    with patch("fastdocparse.llm_client.OpenAI", return_value=_mock_openai_returning(fake_result)):
        result = runner.invoke(app, ["extract", str(SAMPLE_IMAGE), str(INVOICE_SCHEMA_PATH), "--output", str(output_path), "--api-key", "test-key"])

    assert result.exit_code == 0
    assert output_path.exists()


def test_extract_command_rejects_unregistered_kind_cleanly():
    result = runner.invoke(app, ["extract", str(SAMPLE_IMAGE), str(INVOICE_SCHEMA_PATH), "--kind", "docx", "--api-key", "test-key"])

    assert result.exit_code == 1
    assert "No ingestion handler registered" in result.output


def test_extract_command_passes_max_pages_to_document_parser():
    fake_result = {
        "_meta": {"truncated": False, "truncation_reason": None},
        "invoice_number": {"value": "INV-1", "confidence": "high", "flags": ["grounded"]},
    }

    with patch("fastdocparse.cli.DocumentParser") as parser_cls, patch("fastdocparse.cli.LLMClient"):
        parser = parser_cls.return_value
        parser.extract.return_value = fake_result

        result = runner.invoke(app, ["extract", str(SAMPLE_IMAGE), str(INVOICE_SCHEMA_PATH), "--max-pages", "5", "--api-key", "test-key"])

    assert result.exit_code == 0
    _, kwargs = parser_cls.call_args
    assert isinstance(kwargs["config"], ExtractionConfig)
    assert kwargs["config"].max_pages == 5


def test_extract_command_passes_all_extraction_tuning_flags():
    fake_result = {
        "_meta": {"truncated": False, "truncation_reason": None},
        "invoice_number": {"value": "INV-1", "confidence": "high", "flags": ["grounded"]},
    }

    with patch("fastdocparse.cli.DocumentParser") as parser_cls, patch("fastdocparse.cli.LLMClient"):
        parser_cls.return_value.extract.return_value = fake_result

        result = runner.invoke(
            app,
            [
                "extract",
                str(SAMPLE_IMAGE),
                str(INVOICE_SCHEMA_PATH),
                "--max-pages",
                "7",
                "--chunk-max-tokens",
                "4096",
                "--pdf-render-dpi",
                "200",
                "--max-image-dim",
                "2048",
                "--ocr-min-confidence",
                "0.65",
                "--max-concurrent-chunks",
                "4",
                "--api-key",
                "test-key",
            ],
        )

    assert result.exit_code == 0
    _, kwargs = parser_cls.call_args
    config = kwargs["config"]
    assert config == ExtractionConfig(
        max_pages=7,
        chunk_max_tokens=4096,
        pdf_render_dpi=200,
        max_image_dim=2048,
        ocr_min_confidence=0.65,
        max_concurrent_chunks=4,
    )


def test_extract_command_passes_structured_pdf_and_evidence_flags():
    fake_result = {
        "_meta": {"truncated": False, "truncation_reason": None},
        "invoice_number": {"value": "INV-1", "confidence": "high", "flags": ["grounded"], "evidence": []},
    }

    with patch("fastdocparse.cli.DocumentParser") as parser_cls, patch("fastdocparse.cli.LLMClient"):
        parser_cls.return_value.extract.return_value = fake_result

        result = runner.invoke(
            app,
            [
                "extract",
                str(SAMPLE_IMAGE),
                str(INVOICE_SCHEMA_PATH),
                "--structured-pdf",
                "--include-evidence",
                "--api-key",
                "test-key",
            ],
        )

    assert result.exit_code == 0
    _, kwargs = parser_cls.call_args
    config = kwargs["config"]
    assert config.structured_pdf is True
    assert config.include_evidence is True


def test_extract_command_reports_invalid_ocr_confidence_cleanly():
    result = runner.invoke(
        app,
        [
            "extract",
            str(SAMPLE_IMAGE),
            str(INVOICE_SCHEMA_PATH),
            "--ocr-min-confidence",
            "2.0",
            "--api-key",
            "test-key",
        ],
    )

    assert result.exit_code == 1
    assert "ocr_min_confidence must be between 0 and 1" in result.output
    assert "Traceback" not in result.output


def test_extract_command_reports_invalid_max_pages_cleanly():
    result = runner.invoke(app, ["extract", str(SAMPLE_IMAGE), str(INVOICE_SCHEMA_PATH), "--max-pages", "0", "--api-key", "test-key"])

    assert result.exit_code == 1
    assert "max_pages must be positive" in result.output
    assert "Traceback" not in result.output


def test_schema_from_text_creates_missing_output_directory(tmp_path):
    fake_schema = json.dumps({
        "name": "ShipmentManifest",
        "fields": [{"name": "bill_of_lading", "description": "B/L number", "required": True}],
    })
    output_path = tmp_path / "nested" / "dir" / "generated.json"
    with patch("fastdocparse.llm_client.OpenAI", return_value=_mock_openai_returning(fake_schema)):
        result = runner.invoke(app, ["schema-from-text", "the bill of lading number", "--output", str(output_path), "--api-key", "test-key"])

    assert result.exit_code == 0
    assert output_path.exists()


def test_schema_from_text_reports_generation_failure_cleanly(tmp_path):
    output_path = tmp_path / "generated.json"
    with patch("fastdocparse.llm_client.OpenAI", return_value=_mock_openai_returning("not json at all")):
        result = runner.invoke(app, ["schema-from-text", "vague request", "--output", str(output_path), "--api-key", "test-key"])

    assert result.exit_code == 1
    assert "Could not generate a schema" in result.output
    assert not output_path.exists()


def test_extract_command_missing_schema_shows_friendly_message():
    """When schema is omitted, the user should see how to create one — not Typer's generic error."""
    result = runner.invoke(app, ["extract", str(SAMPLE_IMAGE)])

    assert result.exit_code == 1
    assert "schema file is required" in result.output
    assert "schema-from-text" in result.output
    assert "list-schemas" in result.output


def test_list_schemas_shows_bundled_schemas():
    """list-schemas should enumerate at least the invoice.json bundled example."""
    result = runner.invoke(app, ["list-schemas"])

    assert result.exit_code == 0
    assert "invoice" in result.output.lower()


def test_list_schemas_describes_each_one():
    """A bare path does not say which schema fits your document (#55)."""
    result = runner.invoke(app, ["list-schemas"])

    assert result.exit_code == 0
    # The schema's own name, some of its field names, and how many there are.
    assert "Invoice:" in result.output
    assert "invoice_number" in result.output
    assert "fields)" in result.output


def test_list_schemas_names_files_not_absolute_paths_per_row():
    """The directory is the same for every row; repeating it hid the useful part."""
    result = runner.invoke(app, ["list-schemas"])
    rows = [
        line for line in result.output.splitlines()
        if line.startswith("  ") and ".json" in line and "extract document.pdf" not in line
    ]

    assert rows, result.output
    for row in rows:
        assert row.strip().startswith(("invoice.json", "shipment_manifest.json")), row


def test_list_schemas_still_prints_a_copyable_location():
    """Dropping the path per row must not remove the reader's way to find them."""
    result = runner.invoke(app, ["list-schemas"])

    assert "They are in:" in result.output
    assert "schemas" in result.output


def test_list_schemas_field_count_matches_the_schema():
    """The count is read from the file, not written down beside it."""
    from pathlib import Path

    from fastdocparse import cli
    from fastdocparse.schema import Schema

    bundled = Path(cli.__file__).parent / "schemas" / "invoice.json"
    expected = len(Schema.from_file(bundled).fields)

    result = runner.invoke(app, ["list-schemas"])

    assert f"({expected} fields)" in result.output


def test_validate_schema_valid_bundled():
    """validate-schema should successfully validate a bundled schema and report field count."""
    result = runner.invoke(app, ["validate-schema", str(INVOICE_SCHEMA_PATH)])

    assert result.exit_code == 0
    assert "Schema 'Invoice' is valid" in result.output
    from fastdocparse.schema import Schema

    fields = len(Schema.from_file(INVOICE_SCHEMA_PATH).fields)
    assert f"{fields} fields" in result.output
    assert "field(s)" not in result.output


def test_bundled_invoice_example_does_not_invent_product_descriptions():
    from fastdocparse.schema import Schema

    schema = Schema.from_file(INVOICE_SCHEMA_PATH)
    assert schema.examples
    snippet, expected = schema.examples[0]
    assert "Description" not in snippet
    assert all(item["product_description"] is None for item in expected["line_items"])


def test_validate_schema_singular_counts(tmp_path):
    schema_file = tmp_path / "one.json"
    schema_file.write_text(
        json.dumps(
            {
                "name": "One",
                "fields": [{"name": "x", "description": "x"}],
                "examples": [["x is 1", {"x": "1"}]],
            }
        )
    )
    result = runner.invoke(app, ["validate-schema", str(schema_file)])
    assert result.exit_code == 0
    assert "1 field, 1 example." in result.output


def test_validate_schema_invalid_reserved_field(tmp_path):
    """validate-schema should reject schemas using reserved field names like _meta."""
    bad_schema = tmp_path / "bad_schema.json"
    bad_schema.write_text(json.dumps({
        "name": "Bad",
        "fields": [{"name": "_meta", "description": "reserved"}],
    }))

    result = runner.invoke(app, ["validate-schema", str(bad_schema)])

    assert result.exit_code == 1
    assert "Could not load schema" in result.output
    assert "_meta" in result.output


def test_validate_schema_invalid_json(tmp_path):
    """validate-schema should report clear error for malformed json."""
    broken_file = tmp_path / "broken.json"
    broken_file.write_text("{not-valid-json")

    result = runner.invoke(app, ["validate-schema", str(broken_file)])

    assert result.exit_code == 1
    assert "Could not load schema" in result.output


def test_validate_schema_valid_yaml(tmp_path):
    """validate-schema should accept .yaml/.yml, not just .json (credit: PR #59)."""
    yaml_schema = tmp_path / "custom_schema.yaml"
    yaml_schema.write_text(
        "name: YamlSchema\n"
        "fields:\n"
        "  - name: title\n"
        "    description: Document title\n"
    )

    result = runner.invoke(app, ["validate-schema", str(yaml_schema)])

    assert result.exit_code == 0
    assert "Schema 'YamlSchema' is valid" in result.output


def test_validate_schema_rejects_unsupported_extension(tmp_path):
    """validate-schema should report a clear error for an unsupported file extension,
    not just a generic "could not load" with no reason (credit: PR #59)."""
    txt_schema = tmp_path / "schema.txt"
    txt_schema.write_text("{}")

    result = runner.invoke(app, ["validate-schema", str(txt_schema)])

    assert result.exit_code == 1
    assert "Could not load schema" in result.output
    assert "Unsupported schema file extension" in result.output


def test_extract_command_rejects_unreadable_schema_cleanly(tmp_path, monkeypatch):
    """A schema that exists but can't be read (permission denied) must fail with a clean
    Typer-level error, not skip straight past the friendly-missing-schema path and crash
    later with a raw OSError when the code tries to actually open it.

    `os.access` is patched rather than the file's mode being changed: `chmod(0o000)`
    doesn't remove the owner's read access on Windows (the permission model there is
    ACL-based, and `chmod` only maps to the read-only attribute), so `os.access(...,
    R_OK)`, which is what Typer's `readable=True` actually calls, still answered True
    and the guard under test never fired. Patching the call directly exercises the same
    code path identically on every platform, credit: PR #64 (dchaudhari7177)."""
    unreadable_schema = tmp_path / "no_access.json"
    unreadable_schema.write_text('{"name": "T", "fields": []}')

    real_access = os.access

    def deny_reading_the_schema(path, mode, *args, **kwargs):
        if Path(path) == unreadable_schema and mode & os.R_OK:
            return False
        return real_access(path, mode, *args, **kwargs)

    monkeypatch.setattr(os, "access", deny_reading_the_schema)

    result = runner.invoke(app, ["extract", str(SAMPLE_IMAGE), str(unreadable_schema)])

    assert result.exit_code != 0
    assert "readable" in result.output.lower()


def test_extract_command_still_accepts_a_readable_schema(tmp_path):
    """The control for the test above: the guard must fire on unreadability
    specifically, not on every schema path handed to it. Without this, the
    os.access patch above would pass just as happily against a check that
    refused everything. Credit: PR #64 (dchaudhari7177)."""
    schema_file = tmp_path / "fine.json"
    schema_file.write_text('{"name": "T", "fields": [{"name": "x", "description": "x"}]}')

    fake_result = json.dumps({"x": "value"})
    with patch("fastdocparse.llm_client.OpenAI", return_value=_mock_openai_returning(fake_result)):
        result = runner.invoke(app, ["extract", str(SAMPLE_IMAGE), str(schema_file), "--api-key", "test-key"])

    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["x"]["value"] == "value"
    assert "readable" not in result.output.lower()
