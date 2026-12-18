"""Flask backend for Receipt & Warranty Vault (local SQLite/disk + Vercel Postgres/Blob)."""

from __future__ import annotations

import io
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from flask import Flask, Response, jsonify, render_template, request, send_from_directory
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from PIL import Image, ImageOps, UnidentifiedImageError
from werkzeug.utils import secure_filename

from database import (
    clean_text,
    compute_warranty_expiry,
    create_manual_warranty,
    create_receipt,
    delete_receipt,
    delete_warranty_item,
    ensure_db_initialized,
    get_dashboard_summary,
    get_receipt,
    is_postgres_mode,
    list_receipts,
    list_warranties,
    parse_iso_date,
    to_float_or_none,
    to_int_or_none,
    update_receipt,
    update_warranty_item,
)

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")
load_dotenv(BASE_DIR / ".env.local")

IS_VERCEL = bool(os.getenv("VERCEL"))
UPLOAD_DIR = BASE_DIR / "uploads"
if not IS_VERCEL:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".pdf"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png"}
MAX_FILE_BYTES = (4 * 1024 * 1024) if IS_VERCEL else (15 * 1024 * 1024)

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_GEMINI_FALLBACKS = (
    "gemini-3.5-flash",
    "gemini-3.1-flash-lite",
    "gemini-3.6-flash",
)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.getenv("FLASK_SECRET_KEY", "dev-receipt-vault-key")
app.config["MAX_CONTENT_LENGTH"] = MAX_FILE_BYTES + (512 * 1024)

if not IS_VERCEL:
    ensure_db_initialized()


def _is_blob_configured() -> bool:
    """Return True when Vercel Blob credentials are available."""
    if (os.getenv("BLOB_READ_WRITE_TOKEN") or "").strip():
        return True
    return bool(
        (os.getenv("VERCEL_OIDC_TOKEN") or "").strip()
        and (os.getenv("BLOB_STORE_ID") or "").strip()
    )


def _get_blob_access_order() -> list[str]:
    preferred = (os.getenv("BLOB_ACCESS") or "private").strip().lower()
    if preferred == "public":
        return ["public", "private"]
    return ["private", "public"]


def _get_gemini_config() -> tuple[str | None, str]:
    """Read Gemini API key and model from server-side environment."""
    # Reload .env files locally so edits take effect without restarting
    if not IS_VERCEL:
        load_dotenv(BASE_DIR / ".env", override=True)
        load_dotenv(BASE_DIR / ".env.local", override=False)
    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key or api_key == "your_gemini_api_key_here":
        api_key = None
    model_name = (os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
    return api_key, model_name


def _validate_receipt_file(file_storage) -> dict[str, Any]:
    """Validate uploaded receipt (JPG, JPEG, PNG, or PDF) without saving to disk."""
    if not file_storage or not file_storage.filename:
        raise ValueError("Please select a receipt file to upload (JPG, JPEG, PNG, or PDF).")

    original_name = secure_filename(file_storage.filename) or "receipt"
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError("Unsupported file format. Please upload a JPG, JPEG, PNG, or PDF file.")

    raw_bytes = file_storage.read()
    if not raw_bytes:
        raise ValueError("The uploaded file is empty.")
    if len(raw_bytes) > MAX_FILE_BYTES:
        limit_mb = MAX_FILE_BYTES // (1024 * 1024)
        raise ValueError(f"File exceeds the {limit_mb} MB maximum upload size.")

    if ext in IMAGE_EXTENSIONS:
        try:
            with Image.open(io.BytesIO(raw_bytes)) as img:
                img.verify()
            with Image.open(io.BytesIO(raw_bytes)) as img_check:
                fmt = (img_check.format or "").upper()
                if fmt not in {"JPEG", "PNG"}:
                    raise ValueError("Image content must be a valid JPEG or PNG.")
                width, height = img_check.size
                if width <= 0 or height <= 0:
                    raise ValueError("Image dimensions are invalid.")
        except ValueError:
            raise
        except (UnidentifiedImageError, OSError) as exc:
            raise ValueError("Uploaded image appears corrupted or unreadable.") from exc

        mime_type = "image/png" if ext == ".png" else "image/jpeg"
        return {
            "bytes": raw_bytes,
            "ext": ext,
            "original_name": original_name,
            "file_type": "image",
            "mime_type": mime_type,
        }

    if not raw_bytes.lstrip()[:8].startswith(b"%PDF-"):
        raise ValueError("Uploaded PDF file is invalid or corrupted.")

    return {
        "bytes": raw_bytes,
        "ext": ".pdf",
        "original_name": original_name,
        "file_type": "pdf",
        "mime_type": "application/pdf",
    }


def _prepare_storage_bytes(validated: dict[str, Any]) -> bytes:
    """Normalize image EXIF orientation into bytes using Pillow, or pass PDF bytes through."""
    if validated["file_type"] != "image":
        return validated["bytes"]

    ext = validated["ext"]
    out = io.BytesIO()
    with Image.open(io.BytesIO(validated["bytes"])) as img:
        normalized = ImageOps.exif_transpose(img)
        if ext in {".jpg", ".jpeg"}:
            if normalized.mode in ("RGBA", "LA", "P"):
                normalized = normalized.convert("RGB")
            normalized.save(out, format="JPEG", quality=92, optimize=True)
        else:
            normalized.save(out, format="PNG", optimize=True)
    return out.getvalue()


def _save_validated_file(validated: dict[str, Any]) -> tuple[str, str]:
    """Persist validated receipt bytes to Vercel Blob (when configured) or local uploads/."""
    ext = validated["ext"]
    unique_name = f"{uuid.uuid4().hex}{ext}"
    payload_bytes = _prepare_storage_bytes(validated)

    if _is_blob_configured():
        from vercel.blob import BlobAccessError
        from vercel.blob import sync as blob_sync

        pathname = f"receipts/{unique_name}"
        last_exc: Exception | None = None
        for access_mode in _get_blob_access_order():
            try:
                put_res = blob_sync.put_blob(
                    pathname,
                    payload_bytes,
                    access=access_mode,  # type: ignore[arg-type]
                    content_type=validated["mime_type"],
                    add_random_suffix=False,
                )
                return put_res.pathname, put_res.url
            except BlobAccessError as exc:
                last_exc = exc
                continue
        raise RuntimeError(f"Failed to upload receipt to Vercel Blob: {last_exc}")

    if IS_VERCEL:
        raise RuntimeError(
            "Vercel Blob is not configured. Connect a Vercel Blob store so BLOB_READ_WRITE_TOKEN is set."
        )

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    dest_path = UPLOAD_DIR / unique_name
    dest_path.write_bytes(payload_bytes)
    return unique_name, f"/uploads/{unique_name}"


def _delete_stored_file(file_name: str | None, stored_url: str | None) -> None:
    """Remove a stored receipt file from Vercel Blob or local uploads/."""
    if _is_blob_configured() and (stored_url or file_name):
        from vercel.blob import sync as blob_sync

        target = stored_url if (stored_url and stored_url.startswith("http")) else file_name
        if target:
            try:
                blob_sync.delete_blob(target)
            except Exception:
                pass
        return

    if file_name and not IS_VERCEL:
        file_path = UPLOAD_DIR / file_name
        if file_path.exists():
            try:
                file_path.unlink(missing_ok=True)
            except OSError:
                pass


def _build_extraction_schema() -> types.Schema:
    """Define strict structured JSON schema for Gemini receipt extraction."""
    item_schema = types.Schema(
        type=types.Type.OBJECT,
        properties={
            "product_name": types.Schema(type=types.Type.STRING, nullable=True),
            "quantity": types.Schema(type=types.Type.NUMBER, nullable=True),
            "unit_price": types.Schema(type=types.Type.NUMBER, nullable=True),
            "total_price": types.Schema(type=types.Type.NUMBER, nullable=True),
            "warranty_duration_text": types.Schema(type=types.Type.STRING, nullable=True),
            "warranty_duration_months": types.Schema(type=types.Type.INTEGER, nullable=True),
            "warranty_duration_days": types.Schema(type=types.Type.INTEGER, nullable=True),
            "warranty_expiry_date": types.Schema(type=types.Type.STRING, nullable=True),
            "warranty_notes": types.Schema(type=types.Type.STRING, nullable=True),
        },
        required=[
            "product_name",
            "quantity",
            "unit_price",
            "total_price",
            "warranty_duration_text",
            "warranty_duration_months",
            "warranty_duration_days",
            "warranty_expiry_date",
            "warranty_notes",
        ],
    )

    return types.Schema(
        type=types.Type.OBJECT,
        properties={
            "store_name": types.Schema(type=types.Type.STRING, nullable=True),
            "purchase_date": types.Schema(type=types.Type.STRING, nullable=True),
            "total_amount": types.Schema(type=types.Type.NUMBER, nullable=True),
            "currency": types.Schema(type=types.Type.STRING, nullable=True),
            "payment_method": types.Schema(type=types.Type.STRING, nullable=True),
            "warranty_summary": types.Schema(type=types.Type.STRING, nullable=True),
            "items": types.Schema(type=types.Type.ARRAY, items=item_schema),
        },
        required=[
            "store_name",
            "purchase_date",
            "total_amount",
            "currency",
            "payment_method",
            "warranty_summary",
            "items",
        ],
    )


EXTRACTION_PROMPT = """You are a precise receipt and warranty data extraction engine.
Analyze the attached receipt (image or PDF) and return ONLY structured JSON matching the schema.

STRICT RULES:
1. NEVER invent, guess, or assume missing information. If a field is not clearly visible or explicitly stated on the receipt, return null for that field.
2. store_name: Store or merchant name as printed on the receipt, or null.
3. purchase_date: Date of purchase formatted strictly as YYYY-MM-DD, or null if missing or ambiguous.
4. total_amount: Final total amount paid as a number (no currency symbols), or null.
5. currency: 3-letter ISO currency code (e.g., USD, INR, EUR, GBP) ONLY if clearly identifiable from symbols/text, else null.
6. payment_method: Payment method explicitly shown (e.g., "Visa", "Credit Card", "Debit Card", "Cash", "UPI", "Apple Pay"), or null.
7. warranty_summary: Any overall warranty/return/guarantee statement explicitly printed on the receipt, or null.
8. items: List every purchased line item visible on the receipt. For each item:
   - product_name: Product or item description (string or null).
   - quantity: Numeric quantity if shown (default null if not explicitly shown or inferable from receipt line).
   - unit_price: Individual product price (price per single unit) as a number, or null. If only line total and quantity are printed and unit price is clearly line_total/quantity, you may provide unit_price; otherwise null.
   - total_price: Line item total price as a number, or null.
   - warranty_duration_text: Explicit warranty duration text ONLY if explicitly mentioned on the receipt for this product or receipt (e.g., "1 Year Manufacturer Warranty", "24 Months", "90 Days"), else null.
   - warranty_duration_months: Integer number of months ONLY if an exact duration in months or years is explicitly stated (e.g., 1 year -> 12, 2 years -> 24), else null.
   - warranty_duration_days: Integer number of days ONLY if an exact duration in days is explicitly stated (e.g., "90 days" -> 90), else null.
   - warranty_expiry_date: YYYY-MM-DD ONLY if an exact expiry date is explicitly printed on the receipt OR reliably computable from an explicit purchase_date and explicit numeric warranty duration; otherwise null.
   - warranty_notes: Any additional explicit warranty terms/serial numbers mentioned on the receipt, else null.
"""


def _strip_code_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def _normalize_extracted_payload(raw: dict[str, Any]) -> dict[str, Any]:
    """Sanitize Gemini output so missing data stays null and expiry dates are strictly reliable."""
    purchase_date = parse_iso_date(raw.get("purchase_date"))
    currency = clean_text(raw.get("currency"))
    if currency:
        currency = currency.upper()[:10]

    normalized_items: list[dict[str, Any]] = []
    raw_items = raw.get("items")
    if isinstance(raw_items, list):
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            product_name = clean_text(entry.get("product_name"))
            quantity = to_float_or_none(entry.get("quantity"))
            unit_price = to_float_or_none(entry.get("unit_price"))
            total_price = to_float_or_none(entry.get("total_price"))

            duration_text = clean_text(entry.get("warranty_duration_text"))
            duration_months = to_int_or_none(entry.get("warranty_duration_months"))
            duration_days = to_int_or_none(entry.get("warranty_duration_days"))
            if duration_months is not None and duration_months <= 0:
                duration_months = None
            if duration_days is not None and duration_days <= 0:
                duration_days = None

            explicit_expiry = parse_iso_date(entry.get("warranty_expiry_date"))
            reliable_expiry = compute_warranty_expiry(
                start_date_str=purchase_date,
                duration_months=duration_months,
                duration_days=duration_days,
                explicit_expiry_str=explicit_expiry,
            )

            if not any([product_name, quantity, unit_price, total_price]):
                continue

            normalized_items.append(
                {
                    "product_name": product_name,
                    "quantity": quantity,
                    "unit_price": unit_price,
                    "total_price": total_price,
                    "warranty_duration_text": duration_text,
                    "warranty_duration_months": duration_months,
                    "warranty_duration_days": duration_days,
                    "warranty_start_date": purchase_date if (duration_text or duration_months or duration_days or reliable_expiry) else None,
                    "warranty_expiry_date": reliable_expiry,
                    "warranty_notes": clean_text(entry.get("warranty_notes")),
                }
            )

    return {
        "store_name": clean_text(raw.get("store_name")),
        "purchase_date": purchase_date,
        "total_amount": to_float_or_none(raw.get("total_amount")),
        "currency": currency,
        "payment_method": clean_text(raw.get("payment_method")),
        "warranty_summary": clean_text(raw.get("warranty_summary")),
        "items": normalized_items,
    }


def _get_candidate_models(primary_model: str) -> list[str]:
    """Return ordered list starting with primary_model followed by fallback models."""
    raw_fallbacks = (os.getenv("GEMINI_FALLBACK_MODELS") or "").strip()
    fallbacks = (
        [m.strip() for m in raw_fallbacks.split(",") if m.strip()]
        if raw_fallbacks
        else list(DEFAULT_GEMINI_FALLBACKS)
    )
    ordered: list[str] = []
    for m in [primary_model, *fallbacks]:
        if m and m not in ordered:
            ordered.append(m)
    return ordered


def _is_transient_gemini_error(exc: Exception) -> bool:
    """Return True for temporary overload, rate limit, or server errors."""
    code = getattr(exc, "code", None)
    if code in (429, 500, 502, 503, 504):
        return True
    msg = str(exc).lower()
    return any(
        token in msg
        for token in ("unavailable", "high demand", "overloaded", "resource exhausted", "try again")
    )


def _extract_with_gemini(file_bytes: bytes, mime_type: str) -> tuple[dict[str, Any], str]:
    """Call Google Gemini API server-side with retry + fallback on transient 503/429 spikes."""
    api_key, primary_model = _get_gemini_config()
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is not configured. "
            "Set it in your server-side .env file or Vercel Environment Variables."
        )

    client = genai.Client(api_key=api_key)
    file_part = types.Part.from_bytes(data=file_bytes, mime_type=mime_type)

    config = types.GenerateContentConfig(
        temperature=0.0,
        response_mime_type="application/json",
        response_schema=_build_extraction_schema(),
    )

    candidates = _get_candidate_models(primary_model)
    response = None
    model_used = primary_model
    last_exc: Exception | None = None

    for idx, candidate in enumerate(candidates):
        max_attempts = 2 if idx == 0 else 1
        for attempt in range(max_attempts):
            try:
                response = client.models.generate_content(
                    model=candidate,
                    contents=[file_part, EXTRACTION_PROMPT],
                    config=config,
                )
                model_used = candidate
                break
            except genai_errors.APIError as exc:
                last_exc = exc
                status_code = getattr(exc, "code", None)
                if status_code in (401, 403):
                    raise
                if status_code == 404 and idx == 0:
                    raise
                if _is_transient_gemini_error(exc):
                    if attempt + 1 < max_attempts:
                        time.sleep(1.0)
                        continue
                    break  # move to next fallback model
                if status_code == 404 and idx > 0:
                    break  # skip unavailable fallback model
                raise
        if response is not None:
            break

    if response is None:
        if last_exc is not None:
            raise last_exc
        raise ValueError("Gemini failed to produce a response.")

    raw_text = getattr(response, "text", None)
    if not raw_text:
        raise ValueError("Gemini returned an empty response for this receipt.")

    try:
        parsed = json.loads(_strip_code_fences(raw_text))
    except json.JSONDecodeError as exc:
        raise ValueError("Gemini returned malformed JSON that could not be parsed.") from exc

    if not isinstance(parsed, dict):
        raise ValueError("Unexpected response format from Gemini.")

    return _normalize_extracted_payload(parsed), model_used


# ---------------------------------------------------------------------------
# Error Handlers
# ---------------------------------------------------------------------------


@app.errorhandler(413)
def handle_file_too_large(_err):
    limit_mb = MAX_FILE_BYTES // (1024 * 1024)
    return jsonify({"error": f"File is too large. Maximum allowed size is {limit_mb} MB."}), 413


@app.errorhandler(RuntimeError)
def handle_runtime_config_error(err):
    return jsonify({"error": str(err), "code": "CONFIGURATION_ERROR"}), 503


# ---------------------------------------------------------------------------
# Page & Receipt File Routes
# ---------------------------------------------------------------------------


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/uploads/<path:filename>")
def serve_upload(filename: str):
    if _is_blob_configured():
        from vercel.blob import BlobAccessError, BlobNotFoundError
        from vercel.blob import sync as blob_sync

        for access_mode in _get_blob_access_order():
            try:
                res = blob_sync.get_blob(filename, access=access_mode)  # type: ignore[arg-type]
                return Response(
                    res.body,
                    mimetype=res.metadata.content_type or "application/octet-stream",
                    headers={"Cache-Control": "private, max-age=3600"},
                )
            except BlobAccessError:
                continue
            except BlobNotFoundError:
                return jsonify({"error": "Receipt file not found."}), 404
        return jsonify({"error": "Unable to access stored receipt file."}), 404

    return send_from_directory(UPLOAD_DIR, filename)


# ---------------------------------------------------------------------------
# REST API Routes
# ---------------------------------------------------------------------------


@app.route("/api/health", methods=["GET"])
def api_health():
    api_key, model_name = _get_gemini_config()
    return jsonify(
        {
            "status": "ok",
            "gemini_configured": bool(api_key),
            "gemini_model": model_name,
            "database_mode": "postgres" if is_postgres_mode() else "sqlite",
            "blob_configured": _is_blob_configured(),
            "max_file_bytes": MAX_FILE_BYTES,
        }
    )


@app.route("/api/dashboard", methods=["GET"])
def api_dashboard():
    summary = get_dashboard_summary()
    return jsonify(summary)


@app.route("/api/analyze", methods=["POST"])
def api_analyze_receipt():
    """Validate receipt and extract structured fields via Gemini WITHOUT saving."""
    file_storage = request.files.get("receipt")
    try:
        validated = _validate_receipt_file(file_storage)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        extracted, model_used = _extract_with_gemini(
            validated["bytes"], validated["mime_type"]
        )
        return jsonify(
            {
                "success": True,
                "model": model_used,
                "file_info": {
                    "original_file_name": validated["original_name"],
                    "file_type": validated["file_type"],
                    "mime_type": validated["mime_type"],
                    "size_bytes": len(validated["bytes"]),
                },
                "extraction": extracted,
            }
        )
    except RuntimeError as exc:
        return jsonify({"error": str(exc), "code": "GEMINI_NOT_CONFIGURED"}), 503
    except genai_errors.APIError as exc:
        status_code = getattr(exc, "code", None) or 502
        msg = str(exc)
        if status_code in (401, 403):
            friendly = "Gemini API authentication failed. Please check GEMINI_API_KEY."
            http_status = 502
        elif status_code == 429:
            friendly = "Gemini API rate limit or quota exceeded. Please try again shortly."
            http_status = 429
        elif status_code == 503 or _is_transient_gemini_error(exc):
            friendly = (
                "Gemini AI is temporarily experiencing high demand across fallback models. "
                "Please wait a few seconds and click Analyze Receipt again."
            )
            http_status = 503
        elif status_code == 404:
            _, current_model = _get_gemini_config()
            friendly = (
                f"Gemini model '{current_model}' was not found or is unavailable for this API key. "
                "Update GEMINI_MODEL (for example: gemini-3.5-flash-lite)."
            )
            http_status = 502
        else:
            friendly = f"Gemini API error: {msg}"
            http_status = 502
        return jsonify({"error": friendly, "code": "GEMINI_API_ERROR"}), http_status
    except ValueError as exc:
        return jsonify({"error": str(exc), "code": "EXTRACTION_PARSE_ERROR"}), 422
    except Exception as exc:
        return jsonify(
            {
                "error": f"Failed to analyze receipt with Gemini: {exc}",
                "code": "GEMINI_UNEXPECTED_ERROR",
            }
        ), 500


@app.route("/api/receipts", methods=["GET", "POST"])
def api_receipts():
    if request.method == "GET":
        q = request.args.get("q")
        payment_method = request.args.get("payment_method")
        date_from = request.args.get("date_from")
        date_to = request.args.get("date_to")
        warranty_only = request.args.get("warranty_only", "").lower() in ("1", "true", "yes")
        receipts = list_receipts(
            q=q,
            payment_method=payment_method,
            date_from=date_from,
            date_to=date_to,
            warranty_only=warranty_only,
        )
        return jsonify({"receipts": receipts})

    file_storage = request.files.get("receipt")
    payload_raw = request.form.get("payload")
    if not payload_raw:
        return jsonify({"error": "Confirmed receipt data payload is missing."}), 400

    try:
        payload = json.loads(payload_raw)
        if not isinstance(payload, dict):
            raise ValueError("Payload must be a JSON object.")
    except (json.JSONDecodeError, ValueError):
        return jsonify({"error": "Invalid JSON receipt payload."}), 400

    try:
        validated = _validate_receipt_file(file_storage)
        stored_name, stored_url = _save_validated_file(validated)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 503
    except Exception as exc:
        return jsonify({"error": f"Could not store receipt file: {exc}"}), 500

    try:
        receipt = create_receipt(
            data=payload,
            file_name=stored_name,
            original_file_name=validated["original_name"],
            file_type=validated["file_type"],
            mime_type=validated["mime_type"],
            stored_file_url=stored_url,
        )
    except Exception as exc:
        _delete_stored_file(stored_name, stored_url)
        return jsonify({"error": f"Database error while saving receipt: {exc}"}), 500

    return jsonify({"success": True, "receipt": receipt}), 201


@app.route("/api/receipts/<int:receipt_id>", methods=["GET", "PUT", "DELETE"])
def api_receipt_detail(receipt_id: int):
    if request.method == "GET":
        receipt = get_receipt(receipt_id)
        if not receipt:
            return jsonify({"error": "Receipt not found."}), 404
        return jsonify({"receipt": receipt})

    if request.method == "PUT":
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "Request body must be JSON."}), 400
        updated = update_receipt(receipt_id, data)
        if not updated:
            return jsonify({"error": "Receipt not found."}), 404
        return jsonify({"success": True, "receipt": updated})

    deleted_meta = delete_receipt(receipt_id)
    if deleted_meta is None:
        return jsonify({"error": "Receipt not found."}), 404

    _delete_stored_file(deleted_meta.get("file_name"), deleted_meta.get("file_url"))
    return jsonify({"success": True, "deleted_id": receipt_id})


@app.route("/api/warranties", methods=["GET", "POST"])
def api_warranties():
    if request.method == "GET":
        status_filter = request.args.get("status", "all")
        q = request.args.get("q")
        include_untracked = request.args.get("include_untracked", "").lower() in ("1", "true", "yes")
        warranties = list_warranties(
            status_filter=status_filter,
            q=q,
            include_untracked=include_untracked,
        )
        return jsonify({"warranties": warranties})

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Request body must be JSON."}), 400

    try:
        warranty = create_manual_warranty(data)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"error": f"Failed to create warranty entry: {exc}"}), 500

    return jsonify({"success": True, "warranty": warranty}), 201


@app.route("/api/warranties/<int:item_id>", methods=["PUT", "DELETE"])
def api_warranty_detail(item_id: int):
    if request.method == "PUT":
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "Request body must be JSON."}), 400
        updated = update_warranty_item(item_id, data)
        if not updated:
            return jsonify({"error": "Warranty item not found."}), 404
        return jsonify({"success": True, "warranty": updated})

    deleted = delete_warranty_item(item_id)
    if not deleted:
        return jsonify({"error": "Warranty item not found."}), 404
    return jsonify({"success": True, "deleted_id": item_id})


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    debug = os.getenv("FLASK_DEBUG", "true").lower() in ("1", "true", "yes")
    app.run(host="127.0.0.1", port=port, debug=debug)
