"""Offline PDP evidence gate for Bazaar/Myket; no transport or mutable global state.

``validate`` accepts a captured response and returns an auditable JSON record. A
matching URL alone is not useful product evidence. Review count is independent
of validity, and a rating count is never substituted for a written review count.

``prior_profiles`` accepts earlier validation records (or registry wrappers with
``pdp_validation``). Copy conflicts return the previous listing IDs: callers
must revoke those earlier usable profiles too. ``reconcile`` does that for an
offline batch without changing its inputs. This is a conservative structural
and content gate, not independent semantic verification of publisher claims.

``audit_snapshot`` reads legacy summaries without reconstructing missing HTML.
It accepts optional retained response records with body/html, observed_url,
http_status and observed_at. A digest or a parsed summary is not a raw response.
"""

from collections import Counter, defaultdict
from copy import deepcopy
from hashlib import sha256
from html.parser import HTMLParser
import json
import math
from pathlib import Path
import re
import unicodedata
from urllib.parse import urlsplit
from . import listing_admission as subject
from .listing_admission import HOSTS, PACKAGE, APP_TYPES, locator as _url_identity


SCHEMA_VERSION = "pdp-validation-1.10-v1"
VALIDATOR_VERSION = "1.10.0-pdp.1"
PARSER_VERSION = subject.CONTRACT
NORMALIZATION_VERSION = "nfkc-fa-digits-words-v1"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك", "01234567890123456789یک")


def _json_bytes(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(value):
    return sha256(value).hexdigest()


def _normal(value):
    text = unicodedata.normalize("NFKC", value).translate(DIGITS)
    text = "".join(" " if unicodedata.category(c) == "Cf" else c
                   for c in text if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^\w\s]", " ", text).casefold().split())


class _Plain(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden.append(tag)

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _plain(value):
    if not isinstance(value, str):
        return ""
    doc = _Plain()
    doc.feed(value)
    doc.close()
    return " ".join(" ".join(doc.parts).split())


class _Page(HTMLParser):
    """Capture JSON-LD, page identity and visible store-specific counter fields."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.scripts = []
        self.active_script = None
        self.title_parts = []
        self.in_title = False
        self.in_style = False
        self.visible = []
        self.canonicals = []
        self.ambiguous_markup = False
        self.meta = {}
        self.saw_html = self.closed_html = False
        self.saw_body = self.closed_body = False
        self.challenge_marker = False
        self.stat = None
        self.stats = []
        self.detail_depth = 0
        self.detail_table = False
        self.row = self.cell = None
        self.detail_pairs = {}

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "link", "meta") and len(a) != len(attrs):
            self.ambiguous_markup = True
        if tag == "base" and a.get("href"):
            self.ambiguous_markup = True
        if tag == "html":
            self.saw_html = True
        elif tag == "body":
            self.saw_body = True
        elif tag == "title":
            self.in_title = True
        elif tag == "style":
            self.in_style = True
        elif tag == "script":
            self.active_script = {"attrs": a, "parts": []}
        elif tag == "link" and "canonical" in (a.get("rel") or "").lower().split():
            self.canonicals.append({"source": "link:canonical", "url": a.get("href")})
        elif tag == "meta":
            if a.get("name") and a.get("property") and a["name"].lower()!=a["property"].lower():
                self.ambiguous_markup = True
            name = (a.get("property") or a.get("name") or "").lower()
            self.meta[name] = a.get("content") or ""
            if name in ("og:url", "twitter:url") or a.get("itemprop") == "url":
                self.canonicals.append({"source": "meta:"+(name or "url"), "url": a.get("content")})
        marker = (a.get("id") or "").lower()
        if marker in {"cf-challenge-running", "challenge-form", "cf-chl-widget"}:
            self.challenge_marker = True
        if tag == "dl" and "stat" in (a.get("class") or "").lower():
            self.stat = {"key": [], "value": [], "capture": None}
        if self.stat is not None and tag in ("dt", "dd"):
            self.stat["capture"] = "key" if tag == "dt" else "value"
        if tag == "div":
            if self.detail_depth:
                self.detail_depth += 1
            elif "tbl-app-detail" in (a.get("class") or "").split():
                self.detail_depth = 1
        if self.detail_depth and tag == "table":
            self.detail_table = True
        if self.detail_table and tag == "tr":
            self.row = []
        if self.row is not None and tag == "td":
            self.cell = []

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        if self.active_script is not None:
            self.active_script["parts"].append(data)
            return
        if self.in_title:
            self.title_parts.append(data)
        if not self.in_style:
            self.visible.append(data)
        if self.stat is not None and self.stat["capture"]:
            self.stat[self.stat["capture"]].append(data)
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag == "script" and self.active_script is not None:
            script = self.active_script
            self.scripts.append((script["attrs"], "".join(script["parts"])))
            self.active_script = None
        elif tag == "html":
            self.closed_html = True
        elif tag == "body":
            self.closed_body = True
        elif tag == "title":
            self.in_title = False
        elif tag == "style":
            self.in_style = False
        if self.stat is not None:
            if tag in ("dt", "dd"):
                self.stat["capture"] = None
            if tag == "dl":
                self.stats.append(("".join(self.stat["key"]).strip(),
                                   "".join(self.stat["value"]).strip()))
                self.stat = None
        if tag == "td" and self.cell is not None and self.row is not None:
            self.row.append(" ".join(self.cell).strip())
            self.cell = None
        if tag == "tr" and self.row is not None:
            if len(self.row) == 2:
                self.detail_pairs[_normal(self.row[0])] = self.row[1]
            self.row = None
        if tag == "table":
            self.detail_table = False
        if tag == "div" and self.detail_depth:
            self.detail_depth -= 1

    @property
    def title(self):
        return " ".join(" ".join(self.title_parts).split())


def _types(node):
    return subject.type_names(node, "$")

def _number(value, *, integer=False):
    if isinstance(value, str):
        value = value.strip().translate(DIGITS).replace("٬", ",").replace("٫", ".")
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", value):
            value = value.replace(",", "")
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
            return None
        try:
            value = float(value) if "." in value else int(value)
        except (ValueError, OverflowError):
            return None
    if type(value) not in (int, float):
        return None
    try:
        if not math.isfinite(value) or value < 0:
            return None
    except OverflowError:
        return None
    if integer:
        return int(value) if value == int(value) else None
    return value


def _profile(store, package, item, doc, observed_at):
    ag = item.get("aggregateRating")
    ag = ag if isinstance(ag, dict) else {}
    offer = item.get("offers")
    offer = offer if isinstance(offer, dict) else {}
    author = item.get("publisher") or item.get("author")
    publisher = author if isinstance(author, dict) else {}
    pub_url = publisher.get("url")
    pub_domain = None
    try:
        parsed_pub = urlsplit(pub_url) if isinstance(pub_url, str) else None
        if parsed_pub and parsed_pub.scheme == "https" and not parsed_pub.username and not parsed_pub.password:
            pub_domain = parsed_pub.hostname
    except ValueError:
        pass
    installs = next((v for k, v in doc.stats
                     if _normal(k) in {"نصب", "نصب فعال", "تعداد نصب"}), None)
    category = item.get("applicationCategory")
    if not isinstance(category, str):
        category = next(iter(sorted(_types(item) & APP_TYPES)), None)
    rating = _number(ag.get("ratingValue"))
    if rating is not None and rating > 5:
        rating = None
    return {
        "store": store, "market": "IR", "package": package,
        "url": "https://" + HOSTS[store] + "/app/" + package,
        "observed_at": observed_at, "name": _plain(item.get("name")),
        "description": _plain(item.get("description")), "category": category,
        "version": item.get("softwareVersion") if isinstance(item.get("softwareVersion"), str) else None,
        "published_at": item.get("datePublished") if isinstance(item.get("datePublished"), str) else None,
        "updated_at": item.get("dateModified") if isinstance(item.get("dateModified"), str) else None,
        "publisher_name": _plain(publisher.get("name")) or None,
        "publisher_domain": pub_domain, "rating": rating,
        "rating_count": _number(ag.get("ratingCount"), integer=True),
        "review_count": _number(ag.get("reviewCount"), integer=True),
        "install_label": installs,
        "download_label": doc.detail_pairs.get("تعداد دانلود") if store == "myket" else None,
        "price": _number(offer.get("price")),
        "currency": offer.get("priceCurrency") if isinstance(offer.get("priceCurrency"), str) else None,
    }


_PRODUCT_REF = re.compile(r"https?://(?:www\.)?(?:cafebazaar\.ir|myket\.ir)/app/([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+)")
_REPLACEMENT = re.compile(r"(?:جایگزین (?:این|همین) (?:نرم افزار|برنامه|اپلیکیشن) (?:خواهد(?: شد| بود)?|شده است|است|می شود)|"
                          r"(?:will replace|replaces|has replaced) this (?:app|application))\b")


def _successor_notice(profile, observed):
    """Separate a labelled successor link from an identity claim. No navigation."""
    if not observed:return False
    primary=profile['package']
    urls=observed['page_urls']
    if not ({'link:canonical','meta:og:url'}<={r['source'] for r in urls} and
            all(r.get('valid_pdp_url') and r.get('package')==primary for r in urls) and
            any(not r.get('related') and r.get('kind')=='locator' and r.get('valid_pdp_url')
                and r.get('package')==primary for r in observed['payload_identities']) and
            _normal(profile['name']) in _normal(observed.get('page_title') or '')):
        return False
    raw=profile['description']
    links=[m for m in _PRODUCT_REF.finditer(raw) if m[1]!=primary]
    if len(links)!=1:return False
    ref=links[0]
    if ref.end()<len(raw) and not raw[ref.end()].isspace():return False
    start=_normal(raw[max(0,ref.start()-240):ref.start()])
    replace=_REPLACEMENT.search(start)
    if not replace:return False
    context=start[replace.end():]
    # The same short notice must announce a replacement and label the link.
    # No exception for a generic cross-link, negation, ownership or package ID.
    if re.search(r'\b(?:نیست|نخواهد|نمی|نشده|نشد|نه|هرگز|مگر|not|never|unless|cannot|no)\b',start):return False
    return bool(len(context)<=140 and re.search(
        r'(?:محصول|برنامه|نسخه|اپلیکیشن) جدید.{0,55}(?:لینک|پیوند)(?: در)? (?:بازار|مایکت)$|'
        r'(?:new|replacement) (?:app|application|version).{0,55}(?:link|download)$', context))


def _content_reasons(profile, *, successor=False):
    name = _normal(profile.get("name") or "")
    desc = _normal(profile.get("description") or "")
    raw = profile.get("description") or ""
    reasons = []
    if name in {"app name", "application name", "untitled", "عنوان برنامه", "نام برنامه", "placeholder"}:
        reasons.append("placeholder_title")
    placeholders = ("lorem ipsum", "description goes here", "description coming soon",
                    "placeholder description", "توضیحات برنامه به زودی", "توضیحات به زودی",
                    "متن نمونه", "در حال بارگذاری", "توضیحات آزمایشی")
    if any(x in desc for x in placeholders) or desc in {"loading", "coming soon", "description", "app description", "توضیحات"}:
        reasons.append("placeholder_description")
    if re.search(r"\{\{[^}]+\}\}|<%[^%]+%>", raw):
        reasons.append("unrendered_description_template")
    if desc == name or desc == _normal(profile.get("package") or ""):
        reasons.append("description_repeats_identity_only")
    if len(desc) < 12 or len(desc.split()) < 3:
        reasons.append("description_too_thin")
    if len(desc.split()) > 10 and len(set(desc.split())) < 4:
        reasons.append("description_repetitive")
    generic_english = (("welcome to our website" in desc and
                        ("contact us" in desc or "our company" in desc)) or
                       ("apps and games" in desc and
                        ("thousands" in desc or "latest versions" in desc)) or
                       "the best app for everyone" in desc)
    generic_persian = (("دانلود هزاران برنامه" in desc or "دانلود هزاران بازی" in desc) and
                       ("فروشگاه" in desc or "جدیدترین نسخه" in desc))
    if generic_english or generic_persian:
        reasons.append("generic_storefront_or_website_description")
    # Only explicit ownership/package statements and app routes count here.
    # A domain in a support address is not proof of an Android package mismatch.
    claimed = re.findall(r"(?:belongs\s+to|for\s+package|package(?:\s+name)?\s*[:=]?|شناسه\s+بسته\s*[:=]?)\s+([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+)", raw, flags=re.I)
    if not successor:
        claimed.extend(_PRODUCT_REF.findall(raw))
    if any(x.rstrip(".") != profile.get("package") for x in claimed):
        reasons.append("description_identity_conflict")
    return list(dict.fromkeys(reasons))


def _finish(result, disposition, *reasons):
    result["disposition"] = result["status"] = disposition
    result["usable"] = disposition == "usable_matching_profile"
    result["reasons"] = list(dict.fromkeys(result["reasons"] + list(reasons)))
    result["reason_codes"] = list(result["reasons"])
    if result["usable"]:
        result["profile"] = deepcopy(result["parsed_profile"])
        count = result["profile"]["review_count"]
        result["review_count"] = count
        result["rating_count"] = result["profile"]["rating_count"]
        result["review_count_state"] = ("unknown_review_count" if count is None else
                                        "explicit_zero_reviews" if count == 0 else
                                        "known_positive_reviews")
    else:
        result["profile"] = None
        result["review_count"] = result["rating_count"] = None
        result["review_count_state"] = "unknown_review_count"
    return result


def _records(prior_profiles):
    if prior_profiles is None:
        return []
    if isinstance(prior_profiles, dict):
        if any(k in prior_profiles for k in ("pdp_validation", "parsed_profile", "description", "profile")):
            return [prior_profiles]
        return list(prior_profiles.values())
    return list(prior_profiles)


def _prior_info(value):
    if not isinstance(value, dict):
        return None
    wrapper = value
    value = value.get("pdp_validation") or value
    profile = value.get("parsed_profile") or value.get("profile") or value
    if not isinstance(profile, dict):
        return None
    store = profile.get("store") or value.get("store") or wrapper.get("provider")
    package = profile.get("package") or value.get("package") or wrapper.get("package")
    description = profile.get("description")
    if store not in HOSTS or not isinstance(package, str) or not PACKAGE.fullmatch(package):
        return None
    if not isinstance(description, str) or not description.strip():
        return None
    provenance = value.get("provenance") or {}
    # Preserve the full-description fingerprint even if a future serializer
    # keeps only a bounded preview in parsed_profile.
    desc_hash = provenance.get("description_sha256") or _digest(_normal(description).encode("utf-8"))
    return {"listing_id": store + ":" + package, "store": store, "package": package,
            "description_sha256": desc_hash,
            "response_sha256": provenance.get("response_sha256"),
            "source_url": provenance.get("source_url") or profile.get("url"),
            "observed_at": provenance.get("observed_at") or profile.get("observed_at"),
            "evidence_kind": "captured_response" if provenance.get("response_sha256") else "legacy_summary_only"}


def _duplicate_evidence(current, others):
    own = _prior_info(current)
    if own is None:
        return []
    conflicts = {}
    for value in _records(others):
        other = _prior_info(value)
        if (other is None or other["package"] == own["package"] or
                other["description_sha256"] != own["description_sha256"]):
            continue
        conflicts[other["listing_id"]] = {
            "method": "exact_normalized_description", "normalization_version": NORMALIZATION_VERSION,
            "current_listing_id": own["listing_id"], "other_listing_id": other["listing_id"],
            "other_package": other["package"], "description_sha256": own["description_sha256"],
            "other_response_sha256": other["response_sha256"],
            "other_source_url": other["source_url"], "other_observed_at": other["observed_at"],
            "evidence_kind": other["evidence_kind"],
        }
    return [conflicts[key] for key in sorted(conflicts)]


def _apply_duplicates(result, evidence):
    if not evidence:
        return result
    if result.get("usable"):
        result["previous_disposition"] = result["disposition"]
    result["duplicate_evidence"] = evidence
    ids = sorted({x["other_listing_id"] for x in evidence})
    result["conflicting_listing_ids"] = ids
    result["conflicting_profile_ids"] = list(ids)
    result["useful_fields"] = [x for x in result["useful_fields"] if x != "description"]
    result["field_quality"]["description"] = "cross_package_identity_uncertain"
    return _finish(result, "uncertain_payload", "cross_package_duplicate_description")


def validate(store, package, html, *, expected_url, observed_url, http_status,
             observed_at, prior_profiles=(), url_observation_method="supplied_observed_url",
             transport_status=None, transport_reason=None, complete_page=False):
    """Validate one retained response, with explicit transport provenance.

    The caller supplies the actual final URL when recorded by its transport.
    If only the requested URL is available, the caller must identify that basis
    in ``url_observation_method``; it must not claim redirect observation. No
    request is performed here. ``html`` may be str, bytes, or None.
    """
    if store not in HOSTS or not isinstance(package, str) or not PACKAGE.fullmatch(package):
        raise ValueError("supported store and valid package required")
    if not isinstance(html, (str, bytes, type(None))):
        raise ValueError("html must be response text, bytes or None")
    if not isinstance(observed_at, str) or not observed_at.strip():
        raise ValueError("recorded observed_at required")
    if not isinstance(url_observation_method, str) or not url_observation_method.strip():
        raise ValueError("URL observation method required")
    raw = html if isinstance(html, bytes) else html.encode("utf-8") if html is not None else None
    decode_error = False
    if isinstance(html, bytes):
        try:
            text = html.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = html.decode("utf-8", errors="replace")
            decode_error = True
    else:
        text = html or ""
    requested = _url_identity(store, expected_url)
    observed = _url_identity(store, observed_url)
    result = {
        "schema_version": SCHEMA_VERSION, "validator_version": VALIDATOR_VERSION,
        "store": store, "package": package, "listing_id": store + ":" + package,
        "disposition": None, "status": None, "usable": False, "profile": None,
        "parsed_profile": None, "review_count_state": "unknown_review_count",
        "review_count": None, "rating_count": None, "http_status": http_status,
        "parse_status": "not_attempted", "extracted_fields": [], "useful_fields": [],
        "field_provenance": {}, "field_quality": {},
        "expected_identity": {"store": store, "package": package, **requested},
        "observed_identity": {"final_url": observed, "page_urls": [], "payload_identities": []},
        "provenance": {"parser_version": PARSER_VERSION, "store": store,
                       "source_url": observed_url, "expected_url": expected_url,
                       "url_observation_method": url_observation_method,
                       "transport_status": transport_status, "transport_reason": transport_reason,
                       "observed_at": observed_at,
                       "response_sha256": _digest(raw) if raw is not None else None,
                       "response_byte_length": len(raw) if raw is not None else None,
                       "response_hash_basis": "raw_bytes" if isinstance(html, bytes) else "utf8_response_text",
                       "selected_fragment_sha256": None, "selected_script_sha256": None,
                       "selected_path": None, "description_sha256": None,
                       "description_normalization_version": NORMALIZATION_VERSION},
        "reasons": [], "reason_codes": [], "warnings": [],
        "conflicting_listing_ids": [], "conflicting_profile_ids": [], "duplicate_evidence": [],
        "assurance": "structural_and_content_controls_only; independent_semantic_review_not_performed",
    }
    # Source blocks remain blocks even when a cached-looking body contains JSON.
    # A transport may detect a challenge before retaining a body with HTTP 200.
    if transport_status == "blocked":
        return _finish(result, "access_blocked", "transport_access_blocked")
    if type(http_status) is int and http_status in (401, 403, 429, 490):
        return _finish(result, "access_blocked", "http_access_blocked")
    if transport_status is not None and transport_status != "ok":
        return _finish(result, "unavailable", "transport_response_not_available")
    if type(http_status) is not int or http_status not in (200, 206):
        return _finish(result, "unavailable", "http_response_not_available")
    if requested.get("package") != package or not requested["valid_pdp_url"]:
        return _finish(result, "identity_mismatch", "expected_url_package_mismatch")
    if observed.get("package") != package or not observed["valid_pdp_url"]:
        return _finish(result, "identity_mismatch", "observed_url_package_or_origin_mismatch")
    if raw is not None and len(raw) > MAX_RESPONSE_BYTES:
        result["parse_status"] = "response_limit_exceeded"
        return _finish(result, "uncertain_payload", "response_limit_exceeded")
    if not text.strip():
        result["parse_status"] = "empty_response"
        return _finish(result, "empty_shell", "empty_response_body")
    doc = _Page()
    try:
        doc.feed(text)
        pending = doc.rawdata
        incomplete = (doc.active_script is not None or
                      (doc.saw_html and not doc.closed_html) or
                      (doc.saw_body and not doc.closed_body) or
                      bool(pending.lstrip().startswith("<")))
        doc.close()
    except (ValueError, AssertionError, RecursionError):
        result["parse_status"] = "html_parse_error"
        return _finish(result, "uncertain_payload", "html_parse_error")
    result["parse_status"] = "html_parsed"
    result["observed_identity"]["page_title"] = doc.title
    visible = _normal(" ".join(doc.visible))
    if doc.challenge_marker or (_normal(doc.title) in {"just a moment", "access denied", "verify you are human", "checking your browser"}
                                and any(x in visible for x in ("verify", "access", "browser", "captcha", "human"))):
        return _finish(result, "access_blocked", "access_challenge_document")
    if doc.ambiguous_markup:
        result["parse_status"] = "ambiguous_markup"
        return _finish(result, "uncertain_payload", "duplicate_attribute_or_unsupported_base")
    for canonical in doc.canonicals:
        identity = {"source": canonical["source"],
                    **_url_identity(store, canonical["url"], base=expected_url)}
        result["observed_identity"]["page_urls"].append(identity)
    if any(x.get("package") != package or not x["valid_pdp_url"]
           for x in result["observed_identity"]["page_urls"]):
        return _finish(result, "identity_mismatch", "page_canonical_identity_mismatch")
    found = []
    script_count = 0
    try:
        for index, (attrs, script) in enumerate(doc.scripts):
            kind = (attrs.get("type") or "").split(";", 1)[0].strip().lower()
            if kind != "application/ld+json":
                continue
            script_count += 1
            pointer = f"script[{index}]"
            blob = subject.decode(script, pointer)
            if isinstance(blob,dict) and blob.get("@type")=="ItemList":
                # Retain provenance of a non-subject. It cannot bind or authorize a PDP.
                result["observed_identity"]["payload_identities"].append(
                    {"path":pointer+"$.itemListElement","related":True,"kind":"non_subject"})
            for item, path, parents in subject.subjects(blob, pointer + "$"):
                identities = subject.atoms(store, item, path, parents)
                result["observed_identity"]["payload_identities"].extend(
                    {"path": path, "related": False, **identity} for identity in identities)
                found.append({"item": item, "path": path, "script": script,
                              "identities": identities,
                              "binding": subject.agreement(store, package, identities)})
    except subject.Unresolved as exc:
        result["parse_status"] = exc.code
        result["identity_problem_path"] = exc.path
        result["provenance"]["malformed_jsonld_scripts"] = 1
        return _finish(result, "uncertain_payload", exc.code)
    except (ValueError, RecursionError):
        result["parse_status"] = "jsonld_structure_limit"
        return _finish(result, "uncertain_payload", "jsonld_structure_limit")
    result["provenance"]["jsonld_scripts"] = script_count
    result["provenance"]["app_nodes"] = len(found)
    result["provenance"]["malformed_jsonld_scripts"] = 0
    if incomplete or http_status == 206 or decode_error:
        result["parse_status"] = "incomplete_response" if incomplete or http_status == 206 else "decode_error"
        reasons = []
        if incomplete:
            reasons.append("incomplete_html_or_script")
        if http_status == 206:
            reasons.append("partial_http_response")
        if decode_error:
            reasons.append("response_decode_error")
        return _finish(result, "uncertain_payload", *reasons)
    if any(x["binding"] == "conflict" for x in found):
        result["parse_status"] = "jsonld_conflicting_identity"
        return _finish(result, "identity_mismatch", "conflicting_payload_identity")
    if any(x["binding"] != "bound" for x in found):
        result["parse_status"] = "jsonld_identity_missing"
        return _finish(result, "uncertain_payload", "payload_identity_missing")
    matching = found
    if not matching:
        result["parse_status"] = "no_app_payload"
        if doc.title or doc.meta.get("og:title") or doc.meta.get("description"):
            return _finish(result, "indexed_only", "indexed_metadata_without_app_profile")
        return _finish(result, "empty_shell" if not visible else "uncertain_payload",
                       "no_useful_app_payload")
    versions = [x["item"]["softwareVersion"] for x in matching if "softwareVersion" in x["item"]]
    if any(type(v) is not str or not v.strip() for v in versions) or len(set(versions)) > 1:
        result["parse_status"] = "jsonld_ambiguous_version"
        return _finish(result, "uncertain_payload", "conflicting_or_invalid_listing_version")
    signatures = {(_normal(_plain(x["item"].get("name"))),
                   _normal(_plain(x["item"].get("description")))) for x in matching
                  if _plain(x["item"].get("name")) and _plain(x["item"].get("description"))}
    if len(signatures) > 1:
        result["parse_status"] = "jsonld_ambiguous"
        return _finish(result, "uncertain_payload", "conflicting_primary_app_payloads")
    selected = max(matching, key=lambda x: (bool(_plain(x["item"].get("description"))),
                                            bool(_plain(x["item"].get("name"))),
                                            len(_plain(x["item"].get("description")))))
    # Agreement above proves one observed package. The target has no vote.
    observed_package, = {a["package"] for a in selected["identities"] if "package" in a}
    profile = _profile(store, observed_package, selected["item"], doc, observed_at)
    subject.bind_profile(store, package, profile["url"], result["listing_id"], profile)
    if complete_page:
        from .public_page import description
        full = description(html,store,observed_package)
        result["provenance"]["description_basis"] = "public_pdp_dom" if full else "missing_complete_description"
        if full:
            profile["description"] = full
        else:
            # A teaser, metadata summary or title must not be used as a complete description.
            profile["description"] = None
    result["parsed_profile"] = profile
    result["parse_status"] = "jsonld_parsed_matching"
    result["provenance"].update({
        "selected_path": selected["path"],
        "selected_fragment_sha256": _digest(_json_bytes(selected["item"])),
        "selected_fragment_hash_basis": "canonical_json_utf8_sorted_keys_v1",
        "selected_script_sha256": _digest(selected["script"].encode("utf-8")),
        "description_sha256": _digest(_normal(profile["description"]).encode("utf-8")) if profile["description"] else None,
    })
    field_map = {"name": "name", "description": "description", "category": "applicationCategory",
                 "version": "softwareVersion", "published_at": "datePublished", "updated_at": "dateModified",
                 "rating": "aggregateRating.ratingValue", "rating_count": "aggregateRating.ratingCount",
                 "review_count": "aggregateRating.reviewCount", "publisher_name": "publisher/author.name",
                 "publisher_domain": "publisher/author.url", "price": "offers.price", "currency": "offers.priceCurrency"}
    for field, json_path in field_map.items():
        value = profile.get(field)
        if value is not None and value != "":
            result["extracted_fields"].append(field)
            if field == "category" and not isinstance(selected["item"].get("applicationCategory"), str):
                json_path = "@type"
                result["field_quality"][field] = "schema_type_only"
            else:
                result["useful_fields"].append(field)
                result["field_quality"][field] = "present_subject_to_profile_gate"
            pointer = selected["path"] + "." + json_path
            if field == 'description' and complete_page:
                pointer = 'main/section.descriptionCard/#app-description' if store=='bazaar' else 'main/.description-wrapper'
            proof = (_digest(value.encode("utf-8")) if field=="description" and complete_page
                     else result["provenance"]["selected_fragment_sha256"])
            result["field_provenance"][field] = {"source": pointer, "fragment_sha256": proof}
    for field in ("install_label", "download_label"):
        if profile[field] is not None:
            result["extracted_fields"].append(field)
            result["useful_fields"].append(field)
            result["field_quality"][field] = "visible_counter"
            result["field_provenance"][field] = {"source": "visible_app_stats" if field == "install_label" else "myket:tbl-app-detail",
                                                "response_sha256": result["provenance"]["response_sha256"]}
    if not profile["name"] and not profile["description"]:
        return _finish(result, "empty_shell", "matching_identity_without_useful_fields")
    if not profile["description"]:
        if selected["item"].get("description") is not None:
            return _finish(result, "uncertain_payload", "unusable_description_type_or_markup")
        return _finish(result, "indexed_only", "title_without_useful_description")
    if not profile["name"]:
        _finish(result, "uncertain_payload", "missing_app_name")
        return _apply_duplicates(result, _duplicate_evidence(result, prior_profiles))
    successor = (complete_page and result["provenance"].get("description_basis")=="public_pdp_dom" and
                 _successor_notice(profile, result["observed_identity"]))
    reasons = _content_reasons(profile, successor=successor)
    if successor and not reasons:
        result["warnings"].append("linked_successor_not_followed")
        result["provenance"]["linked_product_policy"]="corroborated_migration_notice/1"
    if reasons:
        if "placeholder_title" in reasons:
            result["useful_fields"] = [x for x in result["useful_fields"] if x != "name"]
            result["field_quality"]["name"] = "placeholder"
        if any(reason != "placeholder_title" for reason in reasons):
            result["useful_fields"] = [x for x in result["useful_fields"] if x != "description"]
            result["field_quality"]["description"] = "content_quality_uncertain"
        _finish(result, "uncertain_payload", *reasons)
        return _apply_duplicates(result, _duplicate_evidence(result, prior_profiles))
    # A malformed optional aggregateRating does not erase useful app evidence.
    # Only contradictory explicitly parsed counts prevent a known count claim.
    for field, key in (("review_count", "reviewCount"), ("rating_count", "ratingCount")):
        values = set()
        for candidate in matching:
            rating = candidate["item"].get("aggregateRating")
            n = _number(rating.get(key), integer=True) if isinstance(rating, dict) else None
            if n is not None:
                values.add(n)
        if len(values) > 1:
            profile[field] = None
            result["warnings"].append("conflicting_" + field)
            result["useful_fields"] = [x for x in result["useful_fields"] if x != field]
            result["field_provenance"].pop(field, None)
    _finish(result, "usable_matching_profile", "matching_identity_and_useful_product_description")
    return _apply_duplicates(result, _duplicate_evidence(result, prior_profiles))


def reconcile(results):
    """Return copied records with all sides of cross-package copies revoked.

    Identity mismatches, blocked pages and other prior failure dispositions stay
    intact. Previously usable records and duplicate-only uncertainty records
    retain their parsed evidence and become uncertain; nothing is deleted.
    """
    copies = deepcopy(list(results))
    eligible = [r for r in copies if isinstance(r, dict) and
                r.get("disposition") in {"usable_matching_profile", "uncertain_payload"} and
                r.get("parsed_profile")]
    groups = defaultdict(list)
    for result in eligible:
        info = _prior_info(result)
        if info:
            groups[info["description_sha256"]].append(result)
    for group in groups.values():
        if len({r["package"] for r in group}) < 2:
            continue
        for result in group:
            _apply_duplicates(result, _duplicate_evidence(result, group))
            result["duplicate_reconciled"] = True
    return copies


def audit_snapshot(snapshot, *, raw_responses=None):
    """Read-only bridge from historical profile marks to replay-verified PDPs.

    ``raw_responses`` maps ``store:package`` to retained capture dictionaries.
    None means no retained raw evidence was supplied; legacy descriptions are
    not used to invent a successful response. Missing transport metadata also
    stays unverified. Returned zero is a verified lower bound, not an estimate
    of how many historical profiles were actually usable.
    """
    if not isinstance(snapshot, dict):
        raise ValueError("snapshot object required")
    registry = snapshot.get("registry", {})
    if isinstance(registry, dict):
        entries = [(key, value) for key, value in registry.items() if isinstance(value, dict)]
    elif isinstance(registry, list):
        entries = [(value.get("listing_id"), value) for value in registry if isinstance(value, dict)]
    else:
        raise ValueError("snapshot registry must be an object or array")
    retained = raw_responses if raw_responses is not None else snapshot.get("raw_responses", {})
    if not isinstance(retained, dict):
        raise ValueError("raw_responses must map listing IDs to captures")
    records = []
    replay = []
    for key, entry in entries:
        profile = entry.get("profile")
        marked = isinstance(profile, dict) or entry.get("profiled") is True
        if not marked:
            continue
        summary = profile if isinstance(profile, dict) else {}
        store = entry.get("provider") or entry.get("store") or summary.get("store")
        package = entry.get("package") or summary.get("package")
        listing_id = entry.get("listing_id") or key or str(store) + ":" + str(package)
        capture = retained.get(listing_id)
        body = capture.get("body", capture.get("html")) if isinstance(capture, dict) else None
        row = {"listing_id": listing_id, "store": store, "package": package,
               "historically_profile_marked": True,
               "historical_name_present": bool(isinstance(summary.get("name"), str) and summary["name"].strip()),
               "historical_description_present": bool(isinstance(summary.get("description"), str) and summary["description"].strip()),
               "raw_available": isinstance(body, (str, bytes)), "usable": False,
               "verification_status": None, "validation": None}
        if not row["raw_available"]:
            row["verification_status"] = "unverified_raw_missing"
        else:
            requested_url = capture.get("expected_url") or entry.get("url") or summary.get("url")
            required = (store in HOSTS and isinstance(package, str) and PACKAGE.fullmatch(package) and
                        isinstance(requested_url, str) and bool(requested_url) and
                        isinstance(capture.get("observed_url"), str) and bool(capture["observed_url"]) and
                        type(capture.get("http_status")) is int and
                        isinstance(capture.get("observed_at"), str) and bool(capture["observed_at"].strip()))
            claimed = capture.get("response_sha256") or capture.get("body_sha256")
            actual = _digest(body if isinstance(body, bytes) else body.encode("utf-8"))
            if claimed is not None and claimed != actual:
                row["verification_status"] = "unverified_hash_mismatch"
            elif not required:
                row["verification_status"] = "unverified_provenance"
            else:
                check = validate(store, package, body, expected_url=requested_url,
                                 observed_url=capture["observed_url"], http_status=capture["http_status"],
                                 observed_at=capture["observed_at"],
                                 url_observation_method=capture.get("url_observation_method", "retained_capture_final_url"),
                                 transport_status=capture.get("transport_status", capture.get("status")),
                                 transport_reason=capture.get("transport_reason", capture.get("reason")))
                replay.append((len(records), check))
                row["verification_status"] = "replayed"
        records.append(row)
    checked = reconcile([value for _, value in replay])
    for (index, _), check in zip(replay, checked):
        records[index]["validation"] = check
        records[index]["usable"] = check["usable"]
        records[index]["verification_status"] = ("verified_usable" if check["usable"] else "replayed_not_usable")
    counts = Counter(row["verification_status"] for row in records)
    per_store = {}
    for store in sorted({str(r["store"]) for r in records}):
        group = [r for r in records if str(r["store"]) == store]
        per_store[store] = {"profile_marked": len(group), "verified_usable": sum(r["usable"] for r in group),
                            "verification_statuses": dict(sorted(Counter(r["verification_status"] for r in group).items()))}
    revisions = (snapshot.get("research19") or {}).get("workload_revisions") or []
    declared_gap = revisions[-1].get("pdp_remaining_lower_bound") if revisions and isinstance(revisions[-1], dict) else None
    sample = (snapshot.get("research18") or {}).get("sample") or {}
    return {
        "schema_version": "pdp-legacy-audit-1.10-v1", "validator_version": VALIDATOR_VERSION,
        "read_only": True, "external_contacts": 0,
        "snapshot_content_sha256": _digest(_json_bytes(snapshot)),
        "snapshot_hash_basis": "canonical_json_utf8_sorted_keys_v1",
        "registry_listing_count": len(entries), "profile_marked_count": len(records),
        "listings_without_marked_profile_count": len(entries) - len(records),
        "profile_marked_with_name_and_description_count": sum(r["historical_name_present"] and r["historical_description_present"] for r in records),
        "retained_raw_count": sum(r["raw_available"] for r in records),
        "replayed_count": len(replay), "usable_matching_profile_count": counts["verified_usable"],
        "unverified_raw_missing_count": counts["unverified_raw_missing"],
        "unverified_provenance_count": counts["unverified_provenance"],
        "unverified_hash_mismatch_count": counts["unverified_hash_mismatch"],
        "replayed_not_usable_count": counts["replayed_not_usable"],
        "historical_recorded_pdp_gap": {"count": declared_gap,
            "source": "research19.workload_revisions[-1].pdp_remaining_lower_bound" if declared_gap is not None else None},
        "historical_pre_pdp_sample": {"eligible_at_freeze": sample.get("eligible_at_freeze"),
            "registry_size_at_freeze": sample.get("registry_size_at_freeze"),
            "source": "research18.sample", "is_final_initial_run_denominator": False},
        "per_store": per_store, "records": records,
        "conclusion": "Verified usable is a lower bound. Missing raw evidence is unverified, not proof of an invalid profile. Parsed historical summaries are not replayed HTML.",
        "assurance": "offline_read_only_model_implemented_audit; no_human_or_independent_semantic_accuracy_claim",
    }


def audit_snapshot_file(path, *, raw_responses=None):
    """Read a JSON file without modifying it; include its exact-byte digest."""
    data = Path(path).read_bytes()
    snapshot = json.loads(data.decode("utf-8-sig"))
    result = audit_snapshot(snapshot, raw_responses=raw_responses)
    result["snapshot_file_sha256"] = _digest(data)
    result["snapshot_file_bytes"] = len(data)
    return result
