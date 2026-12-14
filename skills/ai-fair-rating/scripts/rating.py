#!/usr/bin/env python3
"""Build Intelligence and Coding Agent rankings from measured API results."""

import argparse
import csv
import gzip
import hashlib
import html
import json
import math
from pathlib import Path
import re
import sys
import textwrap
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from urllib.parse import urljoin
from urllib.request import Request, urlopen

SOURCE = "https://artificialanalysis.ai/models"
AGENT_SOURCE = "https://artificialanalysis.ai/agents/coding-agents"
REFERENCE_RELEASE = "qwen4-35b-a3b"
INTELLIGENCE_EXCLUDED_FAMILIES = ("Fable", "Carbon", "Astra")
SKILL_DIR = Path(__file__).resolve().parents[1]
FLAG_SOURCE = "https://cdn.jsdelivr.net/gh/twitter/twemoji@14.0.2/assets/72x72/"
INPUT_MODALITIES = (("text", "inputModalityText", "Текст"),
                    ("image", "inputModalityImage", "Фото"),
                    ("audio", "inputModalitySpeech", "Аудио"),
                    ("video", "inputModalityVideo", "Видео"))
API_PRICE_FIELDS = ("cacheHitPrice", "price1mInputTokens", "price1mOutputTokens")


def download(url):
    request = Request(url, headers={"User-Agent": "AI-Fair-Rating/1.0"})
    with urlopen(request, timeout=30) as response:
        return response.read()


def flight_text(page):
    """Read JSON-encoded Next.js flight strings without executing site code."""
    chunks = []
    for match in re.finditer(r"self\.__next_f\.push\((\[.*?\])\)</script>", page):
        item = json.loads(match.group(1))
        if len(item) > 1 and isinstance(item[1], str):
            chunks.append(item[1])
    return "".join(chunks)


def parse_page(page):
    flight = flight_text(page)
    manifests = []
    for match in re.finditer(r'"manifest"\s*:\s*(\{[^}]+\})', flight):
        item = json.loads(match.group(1))
        if item.get("path", "").startswith("/data/") and re.fullmatch(r"[0-9a-f]{64}", item.get("key", "")):
            if item not in manifests:
                manifests.append(item)
    if not manifests:
        raise ValueError("Full catalog manifest not found. The source page format may have changed.")
    version = re.search(r"Intelligence Index v(\d+(?:\.\d+)+)", html.unescape(page))
    plain = html.unescape(re.sub(r"<[^>]+>", " ", page))
    counts = [int(n) for n in re.findall(r"of\s+(\d+)\s+models", plain)]
    return manifests, version.group(1) if version else None, max(counts, default=0)


def parse_agents_page(page):
    """Read the complete benchmarkRows, including React Flight references."""
    records = {}
    decoder = json.JSONDecoder()
    for line in flight_text(page).splitlines():
        match = re.match(r"^([0-9a-f]+):([\[{])", line)
        if match:
            try:
                records[match[1]] = decoder.raw_decode(line[match.end() - 1:])[0]
            except ValueError:
                continue

    def resolve(value, seen=()):
        if isinstance(value, str) and re.fullmatch(r"\$[0-9a-f]+(?::[A-Za-z0-9_]+)*", value):
            if value in seen:
                raise ValueError("Cyclic Coding Agent source reference; update the parser.")
            parts = value[1:].split(":")
            try:
                target = records[parts[0]]
                for part in parts[1:]:
                    target = target[3] if part == "props" and isinstance(target, list) else (
                        target[int(part)] if isinstance(target, list) else target[part])
                return resolve(target, seen + (value,))
            except (KeyError, IndexError, TypeError, ValueError) as error:
                raise ValueError(f"Unresolved Coding Agent reference {value}; update the parser.") from error
        if isinstance(value, list):
            return [resolve(item, seen) for item in value]
        if isinstance(value, dict):
            return {key: resolve(item, seen) for key, item in value.items()}
        return value

    catalogs = []
    comparisons = []

    def find(value):
        if isinstance(value, dict):
            if "benchmarkRows" in value:
                catalogs.append(resolve(value["benchmarkRows"]))
            if "comparisons" in value:
                comparisons.append(resolve(value["comparisons"]))
            for item in value.values():
                find(item)
        elif isinstance(value, list):
            for item in value:
                find(item)

    for record in records.values():
        find(record)
    version = re.search(r"Coding Agent Index v(\d+(?:\.\d+)+)", html.unescape(page))
    counts = [int(n) for n in re.findall(r"of\s+(\d+)\s+models", html.unescape(re.sub(r"<[^>]+>", " ", page)))]
    if len(catalogs) != 1 or not isinstance(catalogs[0], list) or not version or not counts:
        raise ValueError("Complete Coding Agent benchmarkRows, version or model count missing; update the source parser.")
    rows = catalogs[0]
    if not rows or any(not isinstance(row, dict) or not row.get("id") for row in rows):
        raise ValueError("Invalid Coding Agent catalog rows; update the source parser.")
    # The page's selector counts models with its router toggle off.
    non_routers = sum(row.get("isRouter") is False for row in rows)
    if len({row['id'] for row in rows}) != len(rows) or non_routers != max(counts):
        raise ValueError(f"Incomplete Coding Agent catalog: {len(rows)} configurations, page declares {max(counts)} models.")
    if comparisons:
        if len(comparisons) != 1 or not isinstance(comparisons[0], list) or not comparisons[0]:
            raise ValueError("Invalid Coding Agent Harness Comparisons catalog; update the source parser.")
        record_harness_comparison_models(rows, comparisons[0])
    return rows, version.group(1)


def record_harness_comparison_models(rows, groups):
    """Keep the exact variant AA assigns to runs in its same-model comparison groups."""
    by_id = {row["id"]: row for row in rows}
    for group in groups:
        if not isinstance(group, dict) or not all(
                isinstance(group.get(key), str) and group[key] for key in ("modelSlug", "modelName")):
            raise ValueError("Missing model identity in Coding Agent Harness Comparisons; update the source parser.")
        entries = group.get("rows")
        if not isinstance(entries, list) or not entries:
            raise ValueError("Missing runs in Coding Agent Harness Comparisons; update the source parser.")
        members = [entry.get("row", entry) if isinstance(entry, dict) else None for entry in entries]
        if any(not isinstance(member, dict) or not isinstance(member.get("id"), str)
               or not member["id"] or "model" not in member for member in members):
            raise ValueError("Invalid run reference in Coding Agent Harness Comparisons; update the source parser.")
        # Comparison-only runs can identify a model variant. Only benchmarkRows enter the ranking.
        members = [by_id.get(member["id"], member) for member in members]
        unnamed = [row for row in members if row["id"] in by_id and "model" in row and row["model"] is None]
        if not unnamed:
            continue
        variants = set()
        release_labels = {group["modelName"]}
        for row in members:
            variant = row.get("model")
            if variant is None:
                continue
            name = variant.get("name") if isinstance(variant, dict) else None
            setting = variant.get("effort") if isinstance(variant, dict) else None
            effort = setting.get("slug") if isinstance(setting, dict) else None
            if not isinstance(name, str) or not name or not isinstance(effort, str) or not effort:
                raise ValueError(f"Missing exact model variant in Harness Comparisons for {group['modelSlug']!r}.")
            variants.add((name, effort))
            release = variant.get("release")
            if isinstance(release, dict) and isinstance(release.get("shortName"), str):
                release_labels.add(release["shortName"])
        if len(variants) != 1:
            raise ValueError(f"Cannot uniquely identify the Harness Comparisons variant for {group['modelSlug']!r}.")
        name, effort = variants.pop()
        match = {"release_slug": group["modelSlug"], "name": name, "effort": effort}
        for row in unnamed:
            label = row.get("display", {}).get("model")
            if not isinstance(label, str) or label == name or label not in release_labels:
                continue
            if "aa_harness_comparison_model" in row:
                raise ValueError(f"Multiple Harness Comparisons model assignments for {row['id']}.")
            row["aa_harness_comparison_model"] = match


def fetch_agents_snapshot():
    rows, version = parse_agents_page(download(AGENT_SOURCE).decode("utf-8"))
    return {"source_url": AGENT_SOURCE, "fetched_at": datetime.now(timezone.utc).isoformat(),
            "index_version": version, "agents": rows}


def decode_catalog(payload, key_hex):
    """Decode the same public catalog payload used by the site's client."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    key = bytes.fromhex(key_hex)
    iv = hashlib.sha256(key).digest()[:12]
    return json.loads(gzip.decompress(AESGCM(key).decrypt(iv, payload, None)))


def parse_unavailable_api_ids(script):
    """Read the public client's checkered-pattern list, without executing JavaScript."""
    identifier = r"[A-Za-z_$][\w$]*"
    pattern = (r"new Set\((\[[^\]]*\])\),(" + identifier + r')="No publicly available API",(' + identifier +
               r')="checkered",' + identifier + r"=\{\[\3\]:\2\}")
    matches = [match[1] for match in re.finditer(pattern, script)]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError("Ambiguous No publicly available API marker lists; update the source parser.")
    ids = json.loads(matches[0])
    if not isinstance(ids, list) or any(not isinstance(item, str) or not re.fullmatch(
            r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", item) for item in ids) or len(set(ids)) != len(ids):
        raise ValueError("Invalid No publicly available API model IDs; update the source parser.")
    return ids


def fetch_api_markers(page):
    scripts = list(dict.fromkeys(urljoin(SOURCE, path) for path in re.findall(
        r'<script[^>]+src="([^"]+\.js[^"]*)"', page)))
    scripts = [url for url in scripts if url.startswith("https://artificialanalysis.ai/_next/static/")]

    def inspect(url):
        script = download(url).decode("utf-8")
        ids = parse_unavailable_api_ids(script)
        if ids is None and "No publicly available API" in script:
            raise ValueError(f"No publicly available API marker format changed in {url}. "
                             "Update the source parser; do not ignore an unrecognized marker source.")
        if ids is not None:
            return {"label": "No publicly available API", "source_url": url,
                    "source_sha256": hashlib.sha256(script.encode("utf-8")).hexdigest(),
                    "unavailable_model_ids": ids}
        return None

    with ThreadPoolExecutor(max_workers=6) as pool:
        matches = [result for result in pool.map(inspect, scripts) if result is not None]
    if not matches:
        raise ValueError("No unique No publicly available API marker catalog found in the public client. "
                         "Update the source parser; do not rely on hostModelCount alone.")
    # The same availability module can be bundled into several public chunks.
    # Accept copies only when their exact model-ID sets agree.
    ids = set(matches[0]["unavailable_model_ids"])
    if any(set(match["unavailable_model_ids"]) != ids for match in matches[1:]):
        raise ValueError("Conflicting No publicly available API marker catalogs in the public client. "
                         "Update the source parser; do not choose one list or rely on hostModelCount alone.")
    return {**matches[0], "sources": [
        {key: match[key] for key in ("source_url", "source_sha256")} for match in matches]}


def fetch_snapshot():
    page = download(SOURCE).decode("utf-8")
    manifests, version, declared_count = parse_page(page)
    catalogs = []
    for manifest in manifests:
        data = decode_catalog(download(urljoin(SOURCE, manifest["path"])), manifest["key"])
        if isinstance(data, dict) and isinstance(data.get("models"), list):
            catalogs.append(data["models"])
    if not catalogs:
        raise ValueError("The public payload contains no model catalog.")
    models = max(catalogs, key=len)
    if not models or len(models) < declared_count:
        raise ValueError(f"Incomplete catalog: received {len(models)}, page declares {declared_count}.")
    if version is None:
        raise ValueError("Intelligence Index version not found; check the source page format.")
    markers = fetch_api_markers(page)
    unavailable = set(markers["unavailable_model_ids"])
    for model in models:
        if not isinstance(model.get("id"), str) or not model["id"]:
            raise ValueError("Missing model ID for public API marker matching; update the source parser.")
        hosts = model.get("hosts")
        if not isinstance(hosts, list) or any(
                not isinstance(host, dict) or not all(isinstance(host.get(key), str) and host[key].strip()
                                                     for key in ("slug", "name")) for host in hosts):
            raise ValueError(f"Missing or invalid API provider list (hosts) for {model.get('slug', '?')}. "
                             "Update the source parser; do not infer API availability.")
        if len({host["slug"] for host in hosts}) != len(hosts):
            raise ValueError(f"Duplicate API providers in hosts for {model.get('slug', '?')}; check the source.")
        if "hostModelCount" in model and (type(model["hostModelCount"]) is not int or
                                         model["hostModelCount"] != len(hosts)):
            raise ValueError(f"API provider count disagrees with hosts for {model.get('slug', '?')}; check the source.")
        # Current catalogs publish the explicit provider list instead of a count.
        # Normalize fresh fetches only; old snapshots still require recorded availability.
        model["hostModelCount"] = len(hosts)
        model["aa_public_api_unavailable"] = model["id"] in unavailable
    return {"source_url": SOURCE, "fetched_at": datetime.now(timezone.utc).isoformat(),
            "index_version": version, "models": models, "public_api_markers": markers}


def finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def model_details(model):
    hosts = model.get("hostModelCount")
    if type(hosts) is not int or hosts < 0:
        raise ValueError(f"Missing or invalid API availability (hostModelCount) for {model.get('slug', '?')}. "
                         "Refresh the source snapshot or update the fetcher; do not infer API availability.")
    if type(model.get("aa_public_api_unavailable")) is not bool:
        raise ValueError(f"Missing or invalid AA public API marker for {model.get('slug', '?')}. "
                         "Fetch a fresh model snapshot including No publicly available API markers; "
                         "do not rely on hostModelCount alone.")
    if model["aa_public_api_unavailable"] or hosts == 0:
        return None
    creator = model.get("creator") or {}
    if not all(creator.get(key) for key in ("id", "slug", "name")):
        raise ValueError(f"Missing developer identity for model {model.get('slug', '?')}.")
    if type(model.get("isOpenWeights")) is not bool:
        raise ValueError(f"Missing or invalid isOpenWeights for {model.get('slug', '?')}. "
                         "Refresh the snapshot or update the source parser; do not infer weight availability.")
    modalities = []
    for kind, field, _ in INPUT_MODALITIES:
        if type(model.get(field)) is not bool:
            raise ValueError(f"Missing or invalid input modality {field} for {model.get('slug', '?')}. "
                             "Refresh the snapshot or update the source parser; do not infer support.")
        if model[field]:
            modalities.append(kind)
    return {"company": creator["name"], "creator_id": creator["id"],
            "company_slug": creator["slug"], "country": creator.get("country"),
            "color": creator.get("color") or "#626a75", "model": model["name"],
            "short_name": model.get("shortName") or model["name"],
            "effort": (model.get("effort") or {}).get("slug"), "api_provider_count": hosts,
            "slug": model["slug"], "input_modalities": modalities, "open_weights": model["isOpenWeights"],
            "url": "https://artificialanalysis.ai/models/" + model["slug"]}


def best_per_developer(candidates, min_score=None):
    best = {}
    for candidate in candidates:
        previous = best.get(candidate["creator_id"])
        if previous is None or (-candidate["score"], candidate["slug"], candidate.get("agent_id", "")) < (
                -previous["score"], previous["slug"], previous.get("agent_id", "")):
            best[candidate["creator_id"]] = candidate
    rows = sorted((m for m in best.values() if min_score is None or m["score"] >= min_score),
                  key=lambda m: (-m["score"], m["company"], m["slug"]))
    for rank, row in enumerate(rows, 1):
        row["rank"] = rank
    return rows


def reference_model(models):
    """Use the best measured API setting of the named reference release."""
    eligible = []
    for model in models:
        if (model.get("release") or {}).get("slug") != REFERENCE_RELEASE:
            continue
        score = model.get("intelligenceIndex")
        if not finite_number(score):
            continue
        details = model_details(model)
        if details:
            eligible.append({"slug": model["slug"], "name": model["name"], "score": score,
                             "effort": details["effort"], "url": details["url"], "release_slug": REFERENCE_RELEASE})
    if not eligible:
        raise ValueError(f"No numeric API score for reference release {REFERENCE_RELEASE}. "
                         "Refresh the model catalog or check the source; do not substitute a fixed threshold.")
    return min(eligible, key=lambda m: (-m["score"], m["slug"]))


def excluded_intelligence_family(model):
    """Apply the requested family exclusions to Intelligence only, across all settings."""
    return next((family for family in INTELLIGENCE_EXCLUDED_FAMILIES
                 if re.search(r"\b" + re.escape(family) + r"\b", model["name"], re.IGNORECASE)), None)


def select_models(models, min_score=None, *, reference=None):
    if min_score is None:
        if reference is None:
            reference = reference_model(models)
        min_score = reference["score"]
    candidates = []
    reference_row = None
    for model in models:
        score = model.get("intelligenceIndex")
        if not finite_number(score) or excluded_intelligence_family(model):
            continue
        candidate = model_details(model)
        if candidate:
            candidate.update({field: model.get(field) for field in API_PRICE_FIELDS})
            candidate["score"] = score
            candidate["is_reference"] = reference is not None and candidate["slug"] == reference["slug"]
            if candidate["is_reference"]:
                reference_row = candidate
            candidates.append(candidate)
    rows = best_per_developer(candidates, min_score)
    if reference_row is not None and reference_row not in rows:
        rows.append(reference_row)
    return rows


def model_name_key(name):
    return name.casefold().strip()


def select_agents(agents, models):
    names = {}
    for model in models:
        for name in {model.get("name"), model.get("shortName")} - {None}:
            key = (model.get("creator", {}).get("slug"), model_name_key(name))
            names.setdefault(key, {})[model["slug"]] = model
    candidates = []
    excluded = []
    for agent in agents:
        score = agent.get("indexScore")
        reason = None
        if not finite_number(score):
            reason = "missing_score"
        elif not 0 <= score <= 1:
            raise ValueError(f"Invalid Coding Agent indexScore for {agent.get('id')}; expected 0..1.")
        for field in ("isRouter", "isUnavailable"):
            if type(agent.get(field)) is not bool:
                raise ValueError(f"Missing Coding Agent {field} for {agent.get('id')}; update the parser.")
        if agent["isRouter"]:
            reason = "mixed_model_router"
        elif agent["isUnavailable"]:
            reason = "unavailable_configuration"
        if reason:
            excluded.append({"id": agent.get("id"), "label": agent.get("displayLabel"), "reason": reason})
            continue
        creators = agent.get("modelCreators")
        if not isinstance(creators, list) or len(creators) != 1:
            raise ValueError(f"Ambiguous model developer for Coding Agent {agent.get('id')}.")
        label = agent.get("display", {}).get("model")
        if not isinstance(label, str):
            raise ValueError(f"Missing Coding Agent model label for {agent.get('id')}.")
        creator_slug = creators[0].get("slug")
        if "aa_harness_comparison_model" in agent:
            variant = agent["aa_harness_comparison_model"]
            if not isinstance(variant, dict) or not all(
                    isinstance(variant.get(key), str) and variant[key] for key in ("name", "release_slug", "effort")):
                raise ValueError(f"Invalid recorded Harness Comparisons model for {agent['id']}; refresh the snapshot.")
            matches = {slug: model for slug, model in names.get((creator_slug, model_name_key(variant["name"])), {}).items()
                       if (model.get("release") or {}).get("slug") == variant["release_slug"]
                       and (model.get("effort") or {}).get("slug") == variant["effort"]}
        else:
            matches = names.get((creator_slug, model_name_key(label)), {})
        if len(matches) != 1:
            raise ValueError(f"Cannot uniquely match Coding Agent model {label!r} to API catalog "
                             f"({len(matches)} matches). Refresh both sources or update name matching.")
        candidate = model_details(next(iter(matches.values())))
        if candidate is None:
            excluded.append({"id": agent["id"], "label": agent.get("displayLabel"), "reason": "no_public_api"})
            continue
        agent_name = agent.get("display", {}).get("agent")
        if not isinstance(agent_name, str) or not agent_name:
            raise ValueError(f"Missing agent name for {agent['id']}.")
        candidates.append({**candidate, "score": score * 100, "agent_id": agent["id"], "agent": agent_name,
                           "agent_model_label": label, "agent_url": AGENT_SOURCE + "#coding-agents-index"})
    return best_per_developer(candidates), excluded


def flag_path(country, output):
    if not isinstance(country, str) or not re.fullmatch(r"[a-z]{2}", country):
        raise ValueError(f"Missing or unsupported source country code: {country!r}. Do not infer a country.")
    bundled = SKILL_DIR / "assets" / "flags" / f"{country}.png"
    if bundled.exists():
        return bundled
    cached = output / ".flags" / f"{country}.png"
    if not cached.exists():
        code = "-".join(f"{0x1F1E6 + ord(char) - ord('a'):x}" for char in country)
        payload = download(FLAG_SOURCE + code + ".png")
        cached.parent.mkdir(exist_ok=True)
        cached.write_bytes(payload)
    return cached


def company_label(name):
    lines = textwrap.wrap(name, 24)
    escaped = [re.sub(r"([_{}$%&#])", r"\\\1", line).replace(" ", r"\ ") for line in lines]
    return "\n".join(r"$\mathbf{" + line + "}$" for line in escaped)


def format_api_price(row, field):
    price = row.get(field)
    if price is None:
        return "—"
    if not finite_number(price) or price < 0:
        raise ValueError(f"Invalid API price {field} for {row['short_name']}; check the model catalog.")
    dollars, _, fraction = format(Decimal(str(price)), "f").partition(".")
    return f"${dollars}.{fraction.rstrip('0').ljust(2, '0')}"


def input_icon(kind, scale=.64):
    """Small vector pictograms, shared by the bars and their legend."""
    from matplotlib.lines import Line2D
    from matplotlib.offsetbox import DrawingArea
    from matplotlib.patches import Arc, Circle, FancyBboxPatch, Polygon, Rectangle
    from matplotlib.transforms import Affine2D

    icon = DrawingArea(24 * scale, 24 * scale)
    icon.add_artist(FancyBboxPatch((.5, .5), 23, 23, boxstyle="round,pad=0,rounding_size=4",
                                  facecolor="white", edgecolor="#cbd1da", linewidth=.6))
    stroke = {"edgecolor": "#263342", "facecolor": "none", "linewidth": 1.25}

    def line(xs, ys):
        icon.add_artist(Line2D(xs, ys, color="#263342", linewidth=1.25, solid_capstyle="round"))

    if kind == "text":
        icon.add_artist(Rectangle((7, 5.5), 10, 13, **stroke))
        for y in (9, 12, 15):
            line([9.5, 14.5], [y, y])
    elif kind == "image":
        icon.add_artist(Rectangle((5.5, 6.5), 13, 11, **stroke))
        icon.add_artist(Circle((14.7, 14), 1.1, color="#263342"))
        line([6.5, 10, 13, 15, 17.5], [8, 12, 9, 11, 8])
    elif kind == "audio":
        icon.add_artist(FancyBboxPatch((10, 10), 4, 8, boxstyle="round,pad=0,rounding_size=2", **stroke))
        icon.add_artist(Arc((12, 13), 10, 12, theta1=180, theta2=360,
                            edgecolor="#263342", linewidth=1.25))
        line([12, 12], [7, 5])
        line([9, 15], [5, 5])
    elif kind == "video":
        icon.add_artist(Rectangle((5, 7), 10, 10, **stroke))
        icon.add_artist(Polygon([(15, 10), (19, 7), (19, 17), (15, 14)], closed=True, **stroke))
    else:
        raise ValueError(f"Unknown input icon: {kind}")
    if scale != 1:
        for artist in icon.get_children():
            artist.set_transform(Affine2D().scale(scale) + icon.get_transform())
            artist.set_linewidth(artist.get_linewidth() * scale)
    return icon


def render_chart(rows, snapshot, output, reference, telegram, website, coding=False):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import is_color_like
    from matplotlib.font_manager import FontProperties
    from matplotlib.offsetbox import AnnotationBbox, DrawingArea, HPacker, OffsetImage, TextArea
    from matplotlib.patches import Rectangle
    from matplotlib.transforms import ScaledTranslation
    from PIL import Image

    if not rows:
        raise ValueError("No eligible measured developer scores; existing output preserved.")
    font_dir = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
    regular = FontProperties(fname=str(font_dir / "DejaVuSans.ttf"))
    bold = FontProperties(fname=str(font_dir / "DejaVuSans-Bold.ttf"))
    plt.rcParams.update({"font.family": "DejaVu Sans", "svg.fonttype": "none",
                         "mathtext.fontset": "dejavusans", "savefig.facecolor": "white",
                         "hatch.linewidth": .6})
    width = max(14.5, 3 + len(rows) * .98)
    fig, ax = plt.subplots(figsize=(width, 9.4), dpi=180)
    fig.subplots_adjust(left=.062, right=.985, bottom=.36, top=.78)
    colors = [m["color"] if is_color_like(m["color"]) else "#626a75" for m in rows]
    bars = ax.bar(range(len(rows)), [m["score"] for m in rows], width=.70, color=colors, zorder=3)
    for bar, row in zip(bars, rows):
        if row["open_weights"]:
            bar.set_hatch("///")
            bar.set_edgecolor((1, 1, 1, .65))
            bar.set_linewidth(0)
    values = []
    for bar, row in zip(bars, rows):
        center = bar.get_x() + bar.get_width() / 2
        values.append(ax.annotate(f"{row['score']:.2f}", (center, row["score"]),
                                 xytext=(0, 7), textcoords="offset points", ha="center", va="bottom",
                                 fontproperties=regular, fontsize=12.5, color="#1b2027", zorder=4))
    rotation = 58
    companies = [company_label(row["company"]) for row in rows]
    ax.set_xticks(range(len(rows)), companies, rotation=rotation, ha="right", rotation_mode="anchor", fontsize=12)
    ax.tick_params(axis="x", length=0, pad=14)
    shift = ScaledTranslation(-5 / fig.dpi, 0, fig.dpi_scale_trans)
    angle = math.radians(rotation)
    tick_labels = ax.get_xticklabels()
    extra_labels = []
    for tick, row in zip(tick_labels, rows):
        tick.set_transform(tick.get_transform() + shift)
        model_lines = textwrap.wrap(row["short_name"].replace(" with fallback", "; fallback"), 32)
        if row.get("is_reference"):
            model_lines.append("Опорная модель")
        detail = ("\n".join(textwrap.wrap(row["agent"], 37)) if coding else
                  " | ".join(format_api_price(row, field) for field in API_PRICE_FIELDS))
        model_offset = 14 * len(tick.get_text().splitlines())
        lines = (("\n".join(model_lines), 10, model_offset),
                 (detail, 8, model_offset + 13 * len(model_lines)))
        for label, size, offset in lines:
            line_shift = ScaledTranslation(offset * math.sin(angle) / 72,
                                           -offset * math.cos(angle) / 72, fig.dpi_scale_trans)
            extra_labels.append(ax.text(*tick.get_position(), label, transform=tick.get_transform() + line_shift,
                                        rotation=rotation, rotation_mode="anchor", ha="right", va="top",
                                        fontsize=size, fontweight="normal", parse_math=False))
    ax.tick_params(axis="y", length=0, pad=9, labelsize=12)
    ax.set_ylim(0, max(1, max(m["score"] for m in rows)) * 1.24)
    ax.set_xlim(-.65, len(rows) - .35)
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#d7dce2", linestyle=(0, (2, 4)), linewidth=.8)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_ylabel("Coding Agent Index, баллы" if coding else "Intelligence Index, баллы", fontsize=12.5, labelpad=11)
    fig.text(.062, .948, "Artificial Analysis Coding Agent Index" if coding else "Artificial Analysis Intelligence Index",
             fontproperties=bold, fontsize=22)
    fig.text(.062, .902, "Рейтинг разработчиков AI по лучшей модели в coding-агенте" if coding else
             "Рейтинг лучших разработчиков AI по их лучшей модели",
             fontproperties=regular, fontsize=15, color="#414a56")
    rule = ("Одна конфигурация на разработчика модели · без роутеров · API · без порога по баллам" if coding else
            f"Лучшие модели разработчиков · API · порог {reference['score']:.2f} · {reference['name']}")
    fig.text(.062, .862, rule,
             fontproperties=regular, fontsize=11.5, color="#515965")
    if not coding:
        fig.text(.062, .837, "Исключены семейства: " + ", ".join(INTELLIGENCE_EXCLUDED_FAMILIES),
                 fontproperties=regular, fontsize=10.5, color="#515965")
    for y, url in ((.954, telegram), (.925, website)):
        fig.text(.985, y, url, ha="right", fontproperties=regular, fontsize=11,
                 color="#414a56", url=url)
    legend_text = {"fontproperties": regular, "fontsize": 10.5, "color": "#515965"}
    legend_items = [TextArea("Ввод модели:", textprops=legend_text)]
    for kind, _, label in INPUT_MODALITIES:
        legend_items.append(HPacker(children=[input_icon(kind), TextArea(label, textprops=legend_text)],
                                    align="center", pad=0, sep=5))
    weights_icon = DrawingArea(19.2, 15.36)
    weights_icon.add_artist(Rectangle((0, 1.92), 19.2, 11.52, facecolor="#697586",
                                      edgecolor=(1, 1, 1, .65), linewidth=0, hatch="///"))
    legend_items.append(HPacker(children=[weights_icon, TextArea("Открытые веса модели", textprops=legend_text)],
                                align="center", pad=0, sep=5))
    legend = AnnotationBbox(HPacker(children=legend_items, align="center", pad=0, sep=14),
                            (.062, .811), xycoords=fig.transFigure, box_alignment=(0, .5),
                            frameon=False, pad=0)
    fig.add_artist(legend)
    data_date = datetime.fromisoformat(snapshot["fetched_at"]).strftime("%d.%m.%Y")
    developers_shown = len({row["creator_id"] for row in rows})
    footer_label = fig.text(.062, .064, f"{developers_shown} разработчиков · индекс v{snapshot['index_version']} · данные AA: {data_date} (UTC)",
                            fontproperties=regular, fontsize=11, color="#515965")
    if not coding:
        footer_label = fig.text(.062, .085,
                               "Цены API, USD · 1M INPUT TOKENS (CACHE HIT) | "
                               "1M INPUT TOKENS (CACHE MISS) | 1M OUTPUT TOKENS",
                               fontproperties=regular, fontsize=10.5, color="#515965")
    fig.text(.062, .039, "Флаги: страна разработчика по данным Artificial Analysis. Отбор и сортировка — по исходным точным баллам.",
             fontproperties=regular, fontsize=10.5, color="#515965")
    source_label = snapshot["source_url"].removeprefix("https://")
    fig.text(.062, .015, f"Источник: {source_label} · Флаги: Twemoji 14.0.2, CC BY 4.0.",
             fontproperties=regular, fontsize=10.5, color="#515965")

    # Use the rendered number's top edge, not a fixed distance in score units.
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    input_icons = []
    icon_size, icon_gap, icon_bottom = 15.36, 3.92, 9
    step = icon_size + icon_gap
    for bar, row, value in zip(bars, rows, values):
        center = bar.get_x() + bar.get_width() / 2
        count = len(row["input_modalities"])
        height_points = bar.get_window_extent(renderer).height * 72 / fig.dpi
        stack_height = count * icon_size + max(0, count - 1) * icon_gap
        inside = height_points >= icon_bottom + stack_height + 3
        if not inside and count:
            value.set_position((0, icon_bottom + stack_height + 7))
        anchor = (center, 0 if inside else row["score"])
        for index, kind in enumerate(row["input_modalities"]):
            icon_box = AnnotationBbox(input_icon(kind), anchor, xybox=(0, icon_bottom + index * step),
                                       boxcoords="offset points", box_alignment=(.5, 0),
                                       frameon=False, pad=0, zorder=4)
            ax.add_artist(icon_box)
            input_icons.append((bar, icon_box, inside, value))
    flags = []
    for row, value in zip(rows, values):
        bbox = value.get_window_extent(renderer)
        anchor_y = ax.transData.transform((0, row["score"]))[1]
        offset = (bbox.y1 - anchor_y) * 72 / fig.dpi + 7
        with Image.open(flag_path(row["country"], output)) as image:
            image = image.convert("RGBA")
            flag = OffsetImage(image, zoom=.33)
        flag_box = AnnotationBbox(flag, value.xy, xybox=(0, offset),
                                  boxcoords="offset points", box_alignment=(.5, 0), frameon=False, pad=0, zorder=5)
        ax.add_artist(flag_box)
        flags.append(flag_box)
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    gaps = [(flag.get_window_extent(renderer).y0 - value.get_window_extent(renderer).y1) * 72 / fig.dpi
            for flag, value in zip(flags, values)]
    label_gap = min(label.get_window_extent(renderer).y0 for label in [*tick_labels, *extra_labels])
    label_gap = (label_gap - footer_label.get_window_extent(renderer).y1) * 72 / fig.dpi
    if label_gap < 8:
        plt.close(fig)
        raise ValueError("Layout check failed: model labels are too close to the footer.")
    if min(gaps) < 6:
        plt.close(fig)
        raise ValueError("Layout check failed: country flags are too close to score labels.")
    clearances, icon_gaps = [], []
    previous_bar = previous_badge = None
    for bar, icon, inside, value in input_icons:
        bounds, badge = bar.get_window_extent(renderer), icon.get_window_extent(renderer)
        if bar is previous_bar:
            icon_gaps.append((badge.y0 - previous_badge.y1) * 72 / fig.dpi)
        previous_bar, previous_badge = bar, badge
        if inside:
            clearances.append(min(badge.x0 - bounds.x0, bounds.x1 - badge.x1,
                                  badge.y0 - bounds.y0, bounds.y1 - badge.y1) * 72 / fig.dpi)
        elif badge.y1 > value.get_window_extent(renderer).y0:
            plt.close(fig)
            raise ValueError("Layout check failed: short-bar input icons overlap the score.")
    if clearances and min(clearances) < 0:
        plt.close(fig)
        raise ValueError("Layout check failed: input icons do not fit inside the bars.")
    if icon_gaps and min(icon_gaps) < 3:
        plt.close(fig)
        raise ValueError("Layout check failed: input icons are too close to each other.")
    for extension in ("png", "svg"):
        target = output / f"rating.{extension}"
        fig.savefig(target, dpi=180)
        if extension == "svg":
            clean = "\n".join(line.rstrip() for line in target.read_text(encoding="utf-8").splitlines()) + "\n"
            target.write_text(clean, encoding="utf-8", newline="\n")
    plt.close(fig)
    return {"minimum_flag_value_gap_points": round(min(gaps), 2),
            "minimum_label_footer_gap_points": round(label_gap, 2),
            "open_weight_bars_hatched": sum(row["open_weights"] for row in rows),
            "input_icons_shown": len(input_icons),
            "input_icons_above_short_bars": sum(not inside for _, _, inside, _ in input_icons),
            "minimum_input_icon_gap_points": round(min(icon_gaps), 2) if icon_gaps else None,
            "minimum_input_icon_bar_clearance_points": round(min(clearances), 2) if clearances else None}


def write_result(rows, snapshot, output, args, coding=False, model_snapshot=None, excluded=None, reference=None):
    output.mkdir(parents=True, exist_ok=True)
    layout = render_chart(rows, snapshot, output, reference, args.telegram, args.website, coding=coding)
    fields = ["rank", "company", "country", "model", "score", "effort", "api_provider_count",
              "input_modalities", "open_weights", "url"]
    if coding:
        fields += ["agent", "agent_id", "agent_model_label", "agent_url"]
    else:
        fields += ["is_reference"]
    with (output / "rating.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows({**row, "input_modalities": ";".join(row["input_modalities"])} for row in rows)
    (output / "snapshot.json").write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    metadata = {key: snapshot[key] for key in ("source_url", "fetched_at", "index_version")}
    developers_shown = len({row["creator_id"] for row in rows})
    metadata.update({"catalog_entries": len(snapshot["agents" if coding else "models"]), "developers_shown": developers_shown,
                     "minimum_score_inclusive": reference["score"] if reference else None,
                     "score_filter": "at_least_reference_model" if reference else "none",
                     "score_status_filter": "any_finite_numeric",
                     "public_api_required": True,
                     "api_availability_field": "hostModelCount > 0 and aa_public_api_unavailable is False",
                     "restricted_effort": {},
                     "snapshot_sha256": hashlib.sha256(json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
                     "layout": layout})
    if reference:
        metadata["reference_model"] = reference
        metadata["bars_shown"] = len(rows)
    if not coding:
        metadata["excluded_model_families"] = list(INTELLIGENCE_EXCLUDED_FAMILIES)
    catalog = model_snapshot if coding else snapshot
    if "public_api_markers" in catalog:
        metadata["public_api_markers"] = catalog["public_api_markers"]
    if coding:
        metadata.update({"grouped_by": "model_creator.id", "routers_included": False,
                         "score_scale": "indexScore * 100",
                         "model_catalog_fetched_at": model_snapshot["fetched_at"],
                         "model_catalog_source_url": model_snapshot["source_url"],
                         "model_catalog_sha256": hashlib.sha256(json.dumps(model_snapshot, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
                         "excluded_configurations": excluded})
        comparison_models = {row["id"]: row["aa_harness_comparison_model"] for row in snapshot["agents"]
                             if "aa_harness_comparison_model" in row}
        if comparison_models:
            metadata["harness_comparison_model_matches"] = {
                "source_url": AGENT_SOURCE + "#harness-comparisons", "models_by_configuration": comparison_models}
    (output / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{'Coding agents' if coding else 'Intelligence'}: {developers_shown} developers from {metadata['catalog_entries']} entries; "
          f"AA v{snapshot['index_version']}; data {snapshot['fetched_at']}")
    print(f"Chart: {output / 'rating.png'}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("output"))
    parser.add_argument("--snapshot", type=Path, help="Reuse a saved model catalog; no model source refresh")
    parser.add_argument("--agents-snapshot", type=Path, help="Reuse a saved Coding Agent catalog")
    parser.add_argument("--only", choices=("models", "coding-agents", "both"), default="both")
    parser.add_argument("--telegram", default="https://t.me/warlocksu")
    parser.add_argument("--website", default="https://warlock.su")
    args = parser.parse_args(argv)
    snapshot = json.loads(args.snapshot.read_text(encoding="utf-8")) if args.snapshot else fetch_snapshot()
    if not isinstance(snapshot, dict) or not all(key in snapshot for key in ("models", "fetched_at", "index_version", "source_url")):
        raise ValueError("Snapshot must contain models, fetched_at, index_version, and source_url.")
    datetime.fromisoformat(snapshot["fetched_at"])
    reference = reference_model(snapshot["models"]) if args.only != "coding-agents" else None
    rows = select_models(snapshot["models"], reference=reference) if reference else None
    agents_snapshot = None
    if args.only != "models":
        agents_snapshot = json.loads(args.agents_snapshot.read_text(encoding="utf-8")) if args.agents_snapshot else fetch_agents_snapshot()
        if not isinstance(agents_snapshot, dict) or not all(key in agents_snapshot for key in ("agents", "fetched_at", "index_version", "source_url")):
            raise ValueError("Agent snapshot must contain agents, fetched_at, index_version, and source_url.")
        datetime.fromisoformat(agents_snapshot["fetched_at"])
        agents, excluded = select_agents(agents_snapshot["agents"], snapshot["models"])
        if not agents:
            raise ValueError("No eligible measured Coding Agent configurations; existing output preserved.")
    if rows is not None:
        write_result(rows, snapshot, args.output, args, reference=reference)
    if agents_snapshot is not None:
        write_result(agents, agents_snapshot, args.output / "coding-agents", args, coding=True,
                     model_snapshot=snapshot, excluded=excluded)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Rating failed: {error}", file=sys.stderr)
        sys.exit(1)
