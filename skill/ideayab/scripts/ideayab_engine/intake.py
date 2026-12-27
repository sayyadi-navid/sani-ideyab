"""Pure intake router for the chat host. No network, scheduler, or file mutation."""
from .models import IDENTIFIER
from .open_mode import MODELS, prepare_open
from .workflow import validate_brief

DEPTHS = {
    "quick": (2, 1, 2, 1),
    "comprehensive": (4, 2, 3, 2),
    "specialist": (6, 3, 5, 3),
}
PLATFORMS = {"android", "ios", "web", "saas", "desktop", "mixed"}
OPTIONS = {
    "mode": ("بررسی ایده، کشف آزاد یا به‌روزرسانی؟", ["feasibility", "discovery", "refresh"]),
    "idea": ("ایده‌ای که می‌خواهی بررسی شود چیست؟", []),
    "scope": ("در چه محدوده‌ای دنبال ایده بگردیم؟", []),
    "reference": ("کدام پروندهٔ قبلی را به‌روزرسانی کنیم؟", []),
    "refresh_target": ("کدام قسمت را به‌روزرسانی کنیم؟", ["research", "growth"]),
    "market": ("بازار هدف؟", ["IR", "GLOBAL", "both"]),
    "kind": ("نوع محصول؟", ["utility", "game", "both"]),
    "platform": ("پلتفرم؟", sorted(PLATFORMS)),
    "depth": ("عمق تحقیق؟", list(DEPTHS)),
}
FIELDS = {"schema_version", "mode", "idea", "scope", "reference", "refresh_target",
          "market", "kind", "platform", "depth", "audience", "team",
          "budget", "timeline", "business_models", "exclusions", "objective",
          "run_id", "use_defaults", "area_definitions", "areas", "dataset",
          "business_plan", "desired_count"}


def _text(value, field, limit=2000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{field}: nonempty text up to {limit} characters required")
    return value.strip()


def _list(value, field):
    if not isinstance(value, list) or len(value) > 20:
        raise ValueError(f"{field}: bounded list required")
    items = [_text(x, field, 200) for x in value]
    if len(set(items)) != len(items):
        raise ValueError(f"{field}: duplicate values")
    return items


def intake(data):
    """Validate host-normalized answers; ask only about missing required information.

    A ready result is a routing contract, not execution or authorization.
    """
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != 1:
        raise ValueError("intake schema_version=1 required")
    if set(data) - FIELDS:
        raise ValueError("unknown intake fields")
    answers = dict(data)
    if type(answers.get("use_defaults", False)) is not bool:
        raise ValueError("use_defaults must be boolean")
    if answers.get("business_plan") is not None and type(answers["business_plan"]) is not bool:
        raise ValueError("business_plan must be boolean")
    if answers.get("desired_count") is not None and (type(answers["desired_count"]) is not int or not 1 <= answers["desired_count"] <= 50):
        raise ValueError("desired_count must be 1..50; never guarantee that many validated ideas")
    for field in ("idea", "scope", "reference", "market", "kind", "platform", "depth",
                  "audience", "team", "budget", "timeline", "objective", "run_id"):
        if answers.get(field) is not None:
            answers[field] = _text(answers[field], field)
    for field in ("mode", "refresh_target"):
        if answers.get(field) is not None:
            answers[field] = _text(answers[field], field)
    for field in ("mode", "refresh_target", "kind", "platform", "depth"):
        if answers.get(field) is not None and answers[field] not in OPTIONS[field][1]:
            raise ValueError(f"unsupported {field}")
    if answers.get("market") is not None:
        import re
        if not re.fullmatch(r"[A-Z]{2}|GLOBAL|both", answers["market"]):
            raise ValueError("market: country code, GLOBAL or both")
    if answers.get("run_id") and not IDENTIFIER.fullmatch(answers["run_id"]):
        raise ValueError("invalid run_id")
    dataset = answers.get("dataset", "real")
    if dataset not in ("real", "synthetic"):
        raise ValueError("invalid dataset")
    models = _list(answers.get("business_models", ["unknown"]), "business_models")
    if not models or set(models) - MODELS:
        raise ValueError("unsupported business_models")
    exclusions = _list(answers.get("exclusions", []), "exclusions")
    if answers.get("mode") is None:
        # Exact structured inputs; natural language interpretation belongs to host.
        given = [mode for field, mode in (("idea", "feasibility"), ("scope", "discovery"), ("reference", "refresh"))
                 if answers.get(field)]
        if len(given) == 1:
            answers["mode"] = given[0]
    mode = answers.get("mode")
    contradictions = {
        "feasibility": ("scope", "reference", "refresh_target", "area_definitions", "areas"),
        "discovery": ("idea", "reference", "refresh_target"),
        "refresh": ("idea", "scope", "area_definitions", "areas"),
    }
    if mode and any(answers.get(x) is not None for x in contradictions[mode]):
        raise ValueError("conflicting mode inputs: clarify the requested task")
    applied = {}
    if answers.get("use_defaults") and mode in ("feasibility", "discovery"):
        for field, value in (("market", "IR"), ("kind", "utility"), ("platform", "mixed"),
                             ("depth", "comprehensive")):
            if answers.get(field) is None:
                answers[field] = value
                applied[field] = value
    required = (["mode"] if mode is None else
                ["reference", "refresh_target"] if mode == "refresh" else
                ["idea" if mode == "feasibility" else "scope", "market", "kind", "platform", "depth"])
    missing = [{"field": field, "question": OPTIONS[field][0], "options": OPTIONS[field][1]}
               for field in required if answers.get(field) is None]
    result = {"schema_version": 1, "status": "needs_input" if missing else "ready",
              "answers": answers, "questions": missing, "defaults_applied": applied,
              "unknown_optional": [f for f in ("audience", "team", "budget", "timeline") if not answers.get(f)],
              "execution": "not_started", "scheduler_authorized": False, "routes": []}
    if missing:
        return result
    if mode == "refresh":
        result["routes"] = [{"action": "resolve_previous_workspace",
                             "reference": answers["reference"],
                             "refresh_target": answers["refresh_target"],
                             "requires_verified_previous_artifacts": True,
                             "execution_policy":{"first_collection":"market-plan","live_monitor":False,"scheduler_authorized":False},
                             "next": "Verify the previous checkpoint and due time, then approve a separate scoped refresh. No scheduler."}]
        return result
    depth = answers["depth"]
    area_count, queries, details, reviews = DEPTHS[depth]
    markets = ["IR", "GLOBAL"] if answers["market"] == "both" else [answers["market"]]
    for market in markets:
        context = {k: answers.get(k) for k in ("kind", "platform", "depth", "budget", "timeline", "team")}
        context.update(business_models=models, exclusions=exclusions,
                       desired_count=answers.get("desired_count"),
                       business_plan=answers.get("business_plan"))
        route = {"market": market, "context": context,
                 "depth_policy": {"max_areas": area_count, "queries_per_area": queries,
                                  "detail_budget_per_area": details, "review_packages_per_area": reviews,
                                  "quality_gates": "unchanged"},
                 "host_source_selection_required": not (market == "IR" and answers["platform"] == "android")}
        if mode == "feasibility":
            run_id = answers.get("run_id", "intake") + ("-" + market.lower() if len(markets) > 1 else "")
            brief = {"schema_version": 1, "run_id": run_id, "market": market, "dataset": dataset,
                     "idea": answers["idea"], "audience": answers.get("audience") or "نامشخص؛ نیازمند پژوهش",
                     "objective": answers.get("objective") or "امکان‌سنجی و پروندهٔ تصمیم‌گیری",
                     "business_plan": answers["business_plan"] if answers.get("business_plan") is not None else depth != "quick",
                     "intake_context": context}
            route.update(action="research-init", input=validate_brief(brief))
        else:
            scope = {"schema_version": 1, "market": market, "dataset": dataset,
                     "platform": answers["platform"], "audience": answers.get("audience") or "نامشخص؛ نیازمند پژوهش",
                     "team": answers.get("team") or "نامشخص", "budget": answers.get("budget"),
                     "objective": answers["scope"], "include_games": answers["kind"] in ("game", "both"),
                     "business_models": models, "exclusions": exclusions,
                     "max_areas": area_count, "queries_per_area": queries,
                     "detail_budget_per_area": details, "review_packages_per_area": reviews,
                     "intake_context": context}
            # A broad default catalog is inappropriate for a specific scope; host must
            # supply scope-specific families (including local language for each market).
            custom = answers.get("area_definitions")
            if custom is not None:
                if not isinstance(custom, list) or any(not isinstance(d, dict) for d in custom):
                    raise ValueError("area_definitions must be a list of objects")
                kinds = {d.get("kind") for d in custom}
                if answers["kind"] == "game" and kinds != {"game"} or answers["kind"] == "utility" and kinds != {"utility"}:
                    raise ValueError("area definitions conflict with product kind")
                if len(markets) > 1:
                    raise ValueError("supply market-specific area definitions separately")
                scope["area_definitions"] = custom
                if answers.get("areas") is not None:
                    scope["areas"] = answers["areas"]
                plan = prepare_open(scope)
                selected = {a["scan_brief"]["expected_kind"] for a in plan["areas"]}
                if answers["kind"] == "both" and selected != {"game", "utility"}:
                    raise ValueError("mixed scope must include both kinds")
                route.update(action="open-init", input=scope)
            else:
                if answers.get("areas") is not None:
                    raise ValueError("areas require scope-specific area_definitions")
                route.update(action="prepare_scope", input=scope,
                             next="host generates >=2 relevant area_definitions; run intake again")
        # Additive route policy: preserve legacy research-init/open-init contract.
        direct = market == "IR" and answers["platform"] in ("android", "mixed") and mode in ("feasibility","discovery")
        route["execution_policy"] = {"first_collection": "market-plan",
            "direct_store_attempts_required": direct,
            "providers": ["bazaar", "myket"] if direct else ["host"],
            "indexed_snippets_are_not_direct_reviews": True,
            "publisher_and_job_review_required": True,
            "user_followup_required_for_depth": False,
            "status_without_execution": "not_started",
            "preferred_research_schema": 5, "preferred_collection": "market-research", "budget_choice_required": True}
        result["routes"].append(route)
    return result
