"""Local, bounded identity grammar for marketplace captures.

Traverse subject edges only. A URL in a publisher, author, review, ad or
recommendation is never a product identity. No context, graph or URL fetch.
"""
import math
import re
from urllib.parse import urlsplit
from .review_contract import loads, Problem

CONTRACT = "listing-subject/1"
HOSTS = {"bazaar": "cafebazaar.ir", "myket": "myket.ir"}
PACKAGE = re.compile(r"[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+\Z")
APP_TYPES = {"SoftwareApplication", "MobileApplication", "GameApplication"}
LOCALE = r"(?:fa|en)(?:[-_](?:IR|US|GB))?"
PATH = re.compile(r"/(?:" + LOCALE + r"/)?app/([^/]+)/?\Z", re.I)
LANG = re.compile(LOCALE + r"\Z", re.I)
PARAM = re.compile(r"(?:l|lang|locale|hl)=" + LOCALE + r"\Z", re.I)
URL = frozenset(("url", "@id", "mainEntityOfPage", "listingUrl", "listing_url", "sourceUrl", "canonicalUrl"))
PACKAGE_FIELDS = frozenset(("package", "packageName", "packageId", "applicationId", "bundleId",
                            "package_name", "package_id", "application_id", "bundle_id"))
SLOTS = {**dict.fromkeys(URL, "url"), **dict.fromkeys(PACKAGE_FIELDS, "package"),
         "@id": "identifier", "identifier": "identifier", "listingId": "listing", "listing_id": "listing",
         "store": "store", "provider": "store", "source": "store"}
LABELS = {re.sub(r"[-_ ]", "", k.casefold()): v for k, v in SLOTS.items()}
LABELS.update(packageidentifier="package", androidpackage="package", androidpackagename="package",
              appid="package", applicationidentifier="package", bundleidentifier="package")
SCHEMA = ("https://schema.org", "http://schema.org")
MAX_DEPTH, MAX_ITEMS, MAX_ATOMS = 48, 10000, 128


class Unresolved(ValueError):
    def __init__(self, code, path):
        self.code, self.path = code, path
        super().__init__(code)


def locator(store, value, *, base=None):
    detail = dict(url=value if isinstance(value,str) else None, package=None, trusted_origin=False, valid_pdp_url=False)
    if not isinstance(value, str) or not value or len(value) > 2048:
        return dict(detail, reason="missing_or_invalid_locator")
    if not value.isascii() or any(ord(c) <= 32 or ord(c) >= 127 or c in "\\%#" for c in value):
        return dict(detail, reason="ambiguous_url_characters")
    # Only a root-relative store path may inherit an origin. Never take a
    # package, page or query from the expected locator.
    if base and value.startswith("/") and not value.startswith("//"):
        value = "https://" + HOSTS[store] + value
    try:
        u = urlsplit(value)
    except ValueError:
        return dict(detail, reason="invalid_url")
    detail["resolved_url"] = value
    if u.scheme != "https" or u.netloc.lower() not in (HOSTS[store], "www." + HOSTS[store]):
        return dict(detail, reason="untrusted_or_non_https_origin")
    detail["trusted_origin"] = True
    m = PATH.fullmatch(u.path)
    if not m or not PACKAGE.fullmatch(m[1]) or (u.query and not PARAM.fullmatch(u.query)):
        return dict(detail, reason="invalid_app_route_or_parameters")
    return dict(detail, package=m[1], valid_pdp_url=True)


def type_names(node, path):
    val = node.get("@type", [])
    result = set()
    for name in val if type(val) is list else [val]:
        if type(name) is not str:
            raise Unresolved("invalid_subject_type", path)
        if "/" in name:
            if not any(name.startswith(base + "/") and name.count("/") == 3 for base in SCHEMA):
                raise Unresolved("unsupported_subject_type", path)
            name = name.rsplit("/", 1)[1]
        result.add(name)
    return result


def context(node, path):
    if "@context" in node:
        c = node["@context"]
        if type(c) is not str or c not in (*SCHEMA, *(x + "/" for x in SCHEMA)):
            raise Unresolved("unsupported_jsonld_context", path + ".@context")
    if any(k.startswith("@") and k not in {"@type", "@id", "@context", "@value", "@language"} for k in node):
        raise Unresolved("unsupported_jsonld_structure", path)


def decode(script, path):
    try:
        data = loads(script)
    except Problem as exc:
        raise Unresolved("duplicate_json_key", path) from exc
    except (ValueError, RecursionError) as exc:
        raise Unresolved("malformed_app_payload", path) from exc
    # Count even opaque fields against limits. Never interpret their names.
    stack = [(data, 0)]
    count = 0
    while stack:
        v, depth = stack.pop()
        count += 1
        if count > MAX_ITEMS or depth > MAX_DEPTH:
            raise Unresolved("jsonld_structure_limit", path)
        if type(v) in (list, dict):
            stack.extend((a, depth + 1) for a in (v.values() if isinstance(v, dict) else v))
        if type(v) is float and not math.isfinite(v):
            raise Unresolved("invalid_number", path)
        if isinstance(v, str):
            try:
                v.encode("utf-8")
            except UnicodeError as exc:
                raise Unresolved("invalid_unicode", path) from exc
    return data


def _slot(k):
    for base in SCHEMA:
        if k.startswith(base + "/"):
            k = k[len(base)+1:]
            break
    return SLOTS.get(k) or LABELS.get(re.sub(r"[-_ ]", "", k.casefold()))


def subjects(node, path="$", parents=()):
    """Only an application or an explicitly designated mainEntity is focal."""
    if type(node) is list:
        for i, value in enumerate(node):
            yield from subjects(value, f"{path}[{i}]", parents)
    elif type(node) is dict:
        types = type_names(node, path)
        if types & APP_TYPES:
            context(node, path)
            if types - APP_TYPES - {"Thing"}:
                raise Unresolved("ambiguous_application_type", path)
            yield node, path, parents
        elif "mainEntity" in node and (not types or types <= {"WebPage","ItemPage","WebSite"}):
            context(node, path)
            yield from subjects(node["mainEntity"], path + ".mainEntity", parents + ((node, path),))
        elif "@graph" in node and set(node)<={"@graph","@context"}:
            # Only one inline mainEntity in a closed graph. Never follow a reference.
            context({k:v for k,v in node.items() if k!="@graph"},path)
            graph=node["@graph"]
            if not isinstance(graph,list) or not all(type(x) is dict for x in graph):
                raise Unresolved("unsupported_jsonld_graph",path)
            pages=[]
            for i,child in enumerate(graph):
                kind=type_names(child,path)
                if kind=={"WebSite"} and set(child)<={"@type","url","name","@context"}:
                    context(child,path)
                    continue
                if kind not in ({"WebPage"},{"ItemPage"}) or not isinstance(child.get("mainEntity"),dict):
                    raise Unresolved("unsupported_jsonld_graph",path)
                pages.append((i,child))
            if len(pages)!=1:
                raise Unresolved("ambiguous_graph",path)
            i,child=pages[0]
            yield from subjects(child,f"{path}.@graph[{i}]",parents)
        elif "@graph" in node or "@included" in node:
            raise Unresolved("unsupported_jsonld_graph", path)
        elif not types and any(_slot(k) for k in node):
            raise Unresolved("untyped_identity_subject", path)


def atoms(store, item, path, parents=()):
    result = []

    def visit(val, mode, source, depth):
        if depth > 12 or len(result) >= MAX_ATOMS:
            raise Unresolved("identity_structure_limit", source)
        if type(val) is list and val:
            for i, x in enumerate(val):
                visit(x, mode, f"{source}[{i}]", depth+1)
            return
        if type(val) is dict:
            if set(val) in ({"@list"}, {"@set"}):
                key = next(iter(val))
                if not isinstance(val[key],list):
                    raise Unresolved("invalid_identity_collection", source)
                visit(val[key],mode,source+"."+key,depth+1)
                return
            context(val, source)
            kinds = type_names(val, source)
            if kinds - (APP_TYPES | {"PropertyValue", "WebPage", "ItemPage", "URL", "Text", "Thing"}):
                raise Unresolved("unsupported_identity_type", source)
            if "@language" in val and not (type(val["@language"]) is str and LANG.fullmatch(val["@language"])):
                raise Unresolved("invalid_identity_language", source)
            if "propertyID" in val:
                label = val["propertyID"]
                declared = _slot(label) if type(label) is str else None
                if not declared or mode not in (declared, "identifier"):
                    raise Unresolved("unsupported_property_identifier", source)
                mode = declared
            if ("PropertyValue" in kinds or "propertyID" in val) and not set(val).intersection(("value", "@value")):
                raise Unresolved("identity_value_missing", source)
            seen = False
            for k, x in val.items():
                if k in {"@type", "@language", "@context", "propertyID", "name", "description", "inLanguage"}:
                    if k in ("name", "description", "inLanguage") and type(x) is not str:
                        raise Unresolved("invalid_identity_annotation", source)
                    continue
                child = mode if k in ("value", "@value") or LANG.fullmatch(k) else _slot(k)
                if k == "mainEntity":
                    child = "identifier"
                if not child:
                    raise Unresolved("unsupported_identity_shape", source + "." + k)
                visit(x, child, source + "." + k, depth+1)
                seen = True
            if not seen:
                raise Unresolved("empty_identity", source)
            return
        if type(val) is not str or not val or len(val) > 2048:
            raise Unresolved("unsupported_identity_value", source)
        if mode == "store":
            result.append(dict(source=source, store=val, kind="store"))
            return
        if mode == "listing":
            prefix, sep, value = val.partition(":")
            if not sep or not PACKAGE.fullmatch(value):
                raise Unresolved("invalid_listing_id", source)
            result.append(dict(source=source, store=prefix, package=value, kind=mode))
            return
        if mode in ("package", "identifier") and PACKAGE.fullmatch(val):
            result.append(dict(source=source, package=val, trusted_origin=None, valid_pdp_url=None, kind="package"))
        elif mode in ("url", "identifier"):
            result.append(dict(source=source, kind="locator", **locator(store, val, base=True)))
        else:
            raise Unresolved("invalid_package", source)

    for node, origin in ((item, path), *parents):
        for k, value in node.items():
            slot = _slot(k)
            if slot:
                visit(value, slot, origin+"."+k, 0)
            elif k in ("additionalProperty", "propertyValue", "listing", "binding", "product", "source_identity", "identity", "itemReviewed", "target"):
                visit(value, "identifier", origin+"."+k, 0)
            elif k == "mainEntity" and node is item:
                visit(value, "identifier", origin+".mainEntity", 0)
            elif (k in ("@value", "@language", "propertyID", "id", "sameAs", "productID", "sku",
                       "metadata", "provenance", "targetUrl") or ":" in k
                  or re.search(r"(?:package|identifier|listing|applicationid|bundleid|storeid|appurl|productid|canonicalurl|version)", k.replace("_","").casefold())
                     and k != "softwareVersion"):
                raise Unresolved("unsupported_subject_identifier", origin+"."+k)
    return result


def agreement(store, package, facts):
    """All identity observations must agree. Store metadata alone is insufficient."""
    if any(f.get("store",store) != store for f in facts):
        return "conflict"
    if not any("package" in f for f in facts):
        return "unknown"
    if any("package" in f and f["package"] != package for f in facts):
        return "conflict"
    return "bound"


def bind_profile(store, package, url, listing, profile):
    """Final typed handoff shared by flat host attestations and native pages."""
    if not isinstance(profile,dict) or listing != store+":"+package:
        raise ValueError("listing identity not established")
    if (profile.get("package") != package or profile.get("url") != url or
            profile.get("store",store) != store):
        raise ValueError("profile target mismatch")
    if store in HOSTS:
        if locator(store, url)["package"] != package:
            raise ValueError("native locator mismatch")
    else:
        from .host_catalog import exact
        if not exact(store, package, url):
            raise ValueError("host locator mismatch")
    return profile


def replay_profile(record):
    """Re-read the retained page. Neither a stored summary nor a digest alone
    establishes a product. Shared-description revocation is applied separately.
    """
    from . import pdp_validity as pv
    from hashlib import sha256
    task = record["task"]
    s, pkg = task["provider"], task["package"]
    raw = record.get("pdp_capture")
    if not isinstance(raw, str) or sha256(raw.encode()).hexdigest() != record["body_sha256"]:
        raise ValueError("missing or altered product capture")
    from .transport import verify_response
    verify_response(record,raw)
    meta = record["pdp_validation"]
    prov = meta["provenance"]
    if (prov.get("parser_version") != CONTRACT or prov.get("response_byte_length") != len(raw.encode())
            or record["resource_used"].get("retain_bytes") != len(raw.encode())
            or record["http_status"] != 200 or prov["transport_status"] != "ok"
            or record["url"] != "https://" + HOSTS[s] + "/app/" + pkg
            or task["listing_id"] != s + ":" + pkg):
        raise ValueError("unbound product page")
    got = pv.validate(s, pkg, raw, expected_url=record["url"],
                      observed_url=record["pdp_observed_url"], http_status=record["http_status"],
                      observed_at=record["finished_at"], transport_status="ok",
                      transport_reason=prov.get("transport_reason"),
                      url_observation_method=prov["url_observation_method"], complete_page="description_basis" in prov)
    if not got["usable"] or any(got[k] != meta.get(k) for k in
            ("parsed_profile","provenance","observed_identity","field_provenance","expected_identity")):
        raise ValueError("product source re-admission failed")
    return got


def audit_catalog(entries, records, plan):
    """Reconstruct both source families on reload and before ledger projection."""
    from . import native_identity, host_catalog
    from .execution import require
    from .discovery_frontier import classify
    if plan["native"]:
        native_identity.audit(entries, records, plan["critical_jobs"])
    else:
        require(not any(e.get("native_identity") for e in entries), "foreign native identity")
        host_catalog.audit_profiles(entries, records)
    profiles = {}
    used_sources = set()
    for rec in records:
        if rec.get("execution_kind")=="host_attested" and rec["status"]=="ok" and rec["task"]["stage"]!="analysis":
            token=rec.get("source_receipt")
            require(isinstance(token,str) and token.strip() and token not in used_sources,
                    "missing or reused host source receipt")
            used_sources.add(token)
        task = rec["task"]
        kind = task["stage"]
        if kind in ("profile","exploration") and plan.get("page_contract") and rec["status"]=="ok":
            require(rec.get("pdp_validation",{}).get("provenance",{}).get("description_basis")=="public_pdp_dom",
                    "verified full description required")
        if kind in ("profile","exploration") and "pdp_capture" in rec and rec["status"]!="ok":
            from .transport import verify_response
            verify_response(rec,rec["pdp_capture"])
        if kind not in ("profile","exploration","host_profile"):
            continue
        if rec["status"] != "ok" and not rec.get("pdp_validation",{}).get("usable"):
            continue
        require((kind != "host_profile") == bool(plan["native"]), "wrong admission route")
        if kind == "host_profile":
            from .models import fingerprint
            payload=rec["host_payload"]
            require(fingerprint(payload)==rec["response_sha256"] and
                    payload["permit_sha256"]==fingerprint(rec["execution_permit"]) and
                    payload["source_receipt"]==rec["source_receipt"] and payload["task_id"]==task["id"]
                    and set(payload)<={"task_id","checkpoint_sha256","permit_sha256","status","tool_calls",
                                       "source_receipt","seconds","model_seconds","profile"},
                    "host profile grant or envelope changed")
            source = payload["profile"]
        else:
            source = replay_profile(rec)["profile"]
        profiles[task["id"]] = (task["listing_id"], source)
    for e in entries:
        p = e.get("profile")
        if not p:
            continue
        meta = e.get("pdp_validation") or {}
        lid, source = profiles.get(e.get("profile_receipt_id"), (None,None))
        if e.get("identity_only") and e.get("native_identity"):
            # A later copy can be held even though its identity is independently valid.
            if source is None:
                rec = next((r for r in records if r["task"]["id"]==e.get("profile_receipt_id")),None)
                require(rec and rec["status"]=="uncertain_payload","unbound copy")
                source = replay_profile(rec)["profile"]
                lid = rec["task"]["listing_id"]
        require(lid == e["listing_id"] and source, "unbound active listing")
        bind_profile(e["provider"], e["package"], e["url"], lid, source)
        if e.get("identity_only"):
            require("description" not in p and all(source.get(k)==v for k,v in p.items()),
                    "invalid shared-copy projection")
            continue
        require(meta.get("usable") and p == source == meta.get("profile"), "profile source drift")
        a = classify(plan["frontier_scope"], {"title":p["name"],"url":e["url"],"package":e["package"]}, evidence=p)
        # Never authorize a role on the strength of stale card text or a stale assessment.
        if e["assessment"].get("classification") == "direct" or e["assessment"].get("role") == "direct_candidate":
            require(direct(a) and direct(e["assessment"]) and
                    a["scope_concept_evidence"] == e["assessment"]["scope_concept_evidence"] and
                    a["job_matches"] == e["assessment"]["job_matches"] and
                    a["audience_matches"] == e["assessment"]["audience_matches"], "unsupported audience or job attribution")


def direct(a):
    from .scope_relevance import VERSION
    relation = a.get("scope_concept_evidence") or {}
    witnessed=any(trace.get("rule_version")==VERSION and
                  any(w.get("polarity")=="positive" and (w.get("operator") or w.get("role_context"))
                      and w.get("job") in a.get("job_matches",()) and w.get("audience") in a.get("audience_matches",())
                      for w in trace.get("spans",())) for trace in relation.get("traces",()))
    return bool(witnessed and a.get("classification") == "direct" and relation.get("together")
                and not relation.get("conflict") and a.get("audience_matches") and a.get("job_matches"))
