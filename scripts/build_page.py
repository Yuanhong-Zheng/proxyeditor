#!/usr/bin/env python3
"""Build both language editions of the ProxyEditor project page from one template."""

from html import escape
from hashlib import sha256
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"

ROLES = {
    "source": ("SOURCE", "INPUT_HINT", "source"),
    "proxy": ("PROXY", "PLAN_HINT", "proxy"),
    "h3-open": ("H3_OPEN", "NO_PROXY_HINT", "baseline"),
    "wan3": ("WAN3", "COMMERCIAL_HINT", "wan3"),
    "proxyeditor": ("PROXYEDITOR", "GUIDED_HINT", "guided"),
}

PLAY = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="m4 2 10 6-10 6Z"/></svg>'
RESTART = '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 4a6 6 0 1 1-1 6" fill="none"/><path d="M3 1v4h4" fill="none"/></svg>'

# Finalized Plan A v2 pure-vector rounded-hexagonal 3D proxy cube + centered video play icon for the "o" in ProxyEditor.
PROXY_GLYPH_O_SVG = (
    '<svg class="proxy-cube-svg" viewBox="0 0 64 64" aria-hidden="true" focusable="false">'
    '<polygon points="32.00,7.55 54.02,19.77 32.00,32.00 9.98,19.77" fill="currentColor" fill-opacity="0.22"/>'
    '<polygon points="9.98,19.77 32.00,32.00 32.00,56.45 9.98,44.23" fill="currentColor" fill-opacity="0.07"/>'
    '<path d="M 9.98,19.77 L 19.93,25.30 M 54.02,19.77 L 43.02,25.88 M 32.00,56.45 L 32.00,44.60" fill="none" stroke="currentColor" stroke-width="2.75" stroke-linecap="round" stroke-linejoin="round" stroke-opacity="0.78"/>'
    '<path d="M 27.45,8.52 Q 32.00,6.00 36.55,8.52 L 50.87,16.48 Q 55.42,19.00 55.42,24.20 L 55.42,39.80 Q 55.42,45.00 50.87,47.52 L 36.55,55.48 Q 32.00,58.00 27.45,55.48 L 13.13,47.52 Q 8.58,45.00 8.58,39.80 L 8.58,24.20 Q 8.58,19.00 13.13,16.48 Z" fill="none" stroke="currentColor" stroke-width="6.40" stroke-linejoin="round"/>'
    '<path d="M 27.49,24.01 Q 25.43,22.97 25.43,25.28 L 25.43,38.72 Q 25.43,41.03 27.49,39.99 L 41.22,33.04 Q 43.28,32.00 41.22,30.96 Z" fill="var(--pe-o-node, #f0c475)"/>'
    '</svg>'
)

# 4x4 checkerboard of existing local case posters alternating photorealistic renders and 3D proxies.
HERO_WALL_TILES = [
    ("ref-cube", "proxyeditor"),
    ("ref-starry", "proxy"),
    ("sp-petal", "proxyeditor"),
    ("re-knots", "proxy"),
    ("sp-sketch", "proxy"),
    ("te-delay", "proxyeditor"),
    ("ref-cube", "proxy"),
    ("ref-starry", "proxyeditor"),
    ("re-knots", "proxyeditor"),
    ("re-hourglass", "proxy"),
    ("te-trajectory", "proxyeditor"),
    ("ref-turtle", "proxy"),
    ("te-growth", "proxy"),
    ("sp-sketch", "proxyeditor"),
    ("re-bowling", "proxy"),
    ("sp-boat", "proxyeditor"),
]


def logo_lockup_inner():
    return (
        f'<span class="logo-proxy" aria-hidden="true">'
        f'Pr<span class="glyph-o" aria-hidden="true">{PROXY_GLYPH_O_SVG}</span>xy'
        f'</span><span class="logo-editor" aria-hidden="true">Editor</span>'
    )


def hero_wall():
    tiles = []
    for slug, role in HERO_WALL_TILES:
        kind = "proxy" if role == "proxy" else "render"
        src = f"assets/cases/{slug}/{role}.jpg"
        tiles.append(
            f'<div class="proxy-tile" data-kind="{kind}">'
            f'<img src="{src}" width="960" height="544" alt="" loading="eager" decoding="async">'
            f'</div>'
        )
    return "".join(tiles)


def text(ui, key, **values):
    return escape(ui[key].format(**values), quote=True)


def panel(item, title, ui):
    label_key, hint_key, class_name = ROLES[item["role"]]
    label = ui[label_key]
    hint = ui[hint_key]
    src, poster = escape(item["src"], quote=True), escape(item["poster"], quote=True)
    aria = f"{label}: {title}"
    width, height = item.get("width", 960), item.get("height", 544)
    if item.get("score") is not None:
        right_badge = f'<span class="view-score" title="Gemini-3.1-Pro (0–5)">{item["score"]:.2f} / 5</span>'
    else:
        right_badge = f'<span class="view-tag">{escape(hint)}</span>'
    return f'''<figure class="video-panel {class_name}" data-role="{item["role"]}">
      <figcaption class="view-label"><span>{escape(label)}</span>{right_badge}</figcaption>
      <div class="video-frame" style="aspect-ratio:{width}/{height}">
        <img class="video-poster" src="{poster}" alt="{escape(aria, quote=True)}" width="{width}" height="{height}" loading="lazy" decoding="async">
        <video muted playsinline loop preload="none" data-src="{src}" aria-label="{escape(aria, quote=True)}" tabindex="-1"></video>
        <a class="open-video" href="{src}" target="_blank" rel="noopener" aria-label="{text(ui, "OPEN_VIDEO_LABEL", label=aria)}" title="{text(ui, "OPEN_VIDEO")}">↗</a>
      </div>
    </figure>'''


def card(case, media, ui):
    cid = escape(case["id"])
    bench_id = escape(case["benchmark_id"])
    title = escape(case["title"])
    duration = media["duration"]
    fps = media.get("fps", 24)
    views = "\n".join(panel(item, case["title"], ui) for item in media["media"])
    ref_html = ""
    if media.get("reference"):
        ref_src = escape(media["reference"]["src"], quote=True)
        ref_html = f'''<a class="ref-pill" href="{ref_src}" target="_blank" rel="noopener" title="{text(ui, "REF_OPEN")}">
          <img src="{ref_src}" width="46" height="32" loading="lazy" decoding="async" alt="{text(ui, "REF_LABEL")}: {title}">
          <span>{text(ui, "REF_LABEL")}<small>{text(ui, "REF_OPEN")} ↗</small></span>
        </a>'''
    return f'''<article class="case-card" id="case-{cid}" data-case-id="{cid}" data-benchmark-id="{bench_id}" data-duration="{duration:.8f}" data-fps="{fps}" aria-labelledby="title-{cid}">
    <div class="case-heading">
      <h3 id="title-{cid}">{title}</h3>
    </div>
    <div class="case-prompt-bar">
      <p class="edit-request"><b>{text(ui, "EDIT_REQUEST")}</b>{escape(case["edit"])}</p>
      {ref_html}
    </div>
    <div class="video-grid">{views}</div>
    <div class="case-controls" role="group" aria-label="{text(ui, "CONTROLS_LABEL", id=cid)}">
      <button class="transport" data-action="play" type="button" aria-label="{text(ui, "PLAY_ALL")}" aria-pressed="false">{PLAY}<span>{text(ui, "PLAY")}</span></button>
      <button class="transport" data-action="restart" type="button" aria-label="{text(ui, "RESTART_ALL")}">{RESTART}<span>{text(ui, "RESTART")}</span></button>
      <input class="seek" type="range" min="0" max="{duration:.8f}" value="0" step="{1/fps:.8f}" aria-label="{text(ui, "SEEK_ALL", id=cid)}">
      <span class="time-label">0.0 / {duration:.1f} {text(ui, "TIME_UNIT")}</span><span class="loop-note">{text(ui, "LOOP_NOTE")}</span><span class="case-status" role="status">{text(ui, "LOADING")}</span>
    </div>
    <p class="case-observation">{escape(case["observation"])}</p>
    <div class="case-error" role="status"><span>{text(ui, "VIDEO_ERROR")}</span><button type="button" data-action="retry">{text(ui, "RETRY")}</button></div>
  </article>'''


def language_switch(lang, ui):
    links = []
    for code, page, label, aria in [
        ("en", "index.html", "EN", "Switch to English"),
        ("zh-CN", "zh.html", "中文", "切换为中文"),
    ]:
        active = ' aria-current="page"' if code == lang else ""
        links.append(f'<a href="{page}" data-language-page="{page}" hreflang="{code}" lang="{code}" aria-label="{aria}"{active}>{label}</a>')
    return f'<div class="language-switch" role="group" aria-label="{text(ui, "LANGUAGE_LABEL")}">{"".join(links)}</div>'


def benchmark_highlights(benchmark, ui):
    cards = []
    for item in benchmark["highlights"]:
        hid = item["id"]
        tag = item["tag"]
        cls = " is-ood" if tag == "zero_shot" else " is-compiler" if tag == "compiler" else ""
        label = ui["HL_" + hid.upper() + "_LABEL"]
        note = ui["HL_VS_FULL"] if tag == "compiler" else ui["HL_VS_H3"]
        cards.append(f'''<div class="benchmark-highlight{cls}" role="listitem" data-highlight="{hid}">
          <span class="benchmark-highlight-label">{escape(label)}</span>
          <div class="benchmark-highlight-gain"><strong>{escape(item["value"])}</strong></div>
          <span class="benchmark-highlight-delta">{escape(item["delta"])}</span>
          <span class="benchmark-highlight-note">{escape(note)}</span>
        </div>''')
    return "".join(cards)


def format_ranked_cell(value, best, second):
    if value is None:
        return "<td>–</td>"
    formatted = f"{value:.2f}"
    if best is not None and abs(value - best) < 1e-9:
        return f"<td><strong>{formatted}</strong></td>"
    if second is not None and abs(value - second) < 1e-9:
        return f"<td><u>{formatted}</u></td>"
    return f"<td>{formatted}</td>"


def benchmark_main_table(benchmark, ui):
    cols = ["overall", "spatial", "temporal", "reasoning", "reference"]
    all_rows = [row for grp in benchmark["main_table"] for row in grp["rows"]]
    best, second = {}, {}
    for col in cols:
        vals = sorted({r[col] for r in all_rows if r[col] is not None}, reverse=True)
        best[col] = vals[0] if vals else None
        second[col] = vals[1] if len(vals) > 1 else None

    body = []
    for grp in benchmark["main_table"]:
        glabel = ui["GROUP_" + grp["group"].upper()]
        body.append(f'<tr class="group-row"><td colspan="6">{escape(glabel)}</td></tr>')
        for r in grp["rows"]:
            row_cls = ' class="ours-row"' if r.get("ours") else ""
            cells = "".join(format_ranked_cell(r[col], best[col], second[col]) for col in cols)
            body.append(f'<tr{row_cls} data-method="{escape(r["id"])}"><th scope="row">{escape(r["name"])}</th>{cells}</tr>')

    headers = "".join(
        f'<th scope="col">{text(ui, key)}</th>'
        for key in ["COL_METHOD", "COL_OVERALL", "COL_SPATIAL", "COL_TEMPORAL", "COL_REASONING", "COL_REFERENCE"]
    )
    return (
        f'<table class="benchmark-table">'
        f'<caption>{text(ui, "TABLE_MAIN_CAPTION")}</caption>'
        f'<thead><tr>{headers}</tr></thead>'
        f'<tbody>{"".join(body)}</tbody></table>'
    )


def benchmark_ablation_table(benchmark, ui):
    cols = ["overall", "spatial", "temporal", "reasoning", "reference"]
    body = []
    for grp in benchmark["ablations"]:
        glabel = ui["GROUP_" + grp["group"].upper()]
        body.append(f'<tr class="group-row"><td colspan="7">{escape(glabel)}</td></tr>')
        for r in grp["rows"]:
            row_cls = ' class="ours-row"' if r.get("ours") else ""
            cells = "".join(f'<td>{r[col]:.2f}</td>' for col in cols)
            body.append(
                f'<tr{row_cls} data-ablation="{escape(r["id"])}">'
                f'<th scope="row">{escape(r["name"])}</th>{cells}<td>{escape(r["cost"])}</td></tr>'
            )
    headers = "".join(
        f'<th scope="col">{text(ui, key)}</th>'
        for key in ["COL_METHOD", "COL_OVERALL", "COL_SPATIAL", "COL_TEMPORAL", "COL_REASONING", "COL_REFERENCE", "COL_COST"]
    )
    return (
        f'<table class="benchmark-table">'
        f'<caption>{text(ui, "TABLE_ABLATION_CAPTION")}</caption>'
        f'<thead><tr>{headers}</tr></thead>'
        f'<tbody>{"".join(body)}</tbody></table>'
    )


def edition(content, media, benchmark, ui, lang, output):
    sections = []
    for i, category in enumerate(content["categories"], 1):
        cards = "\n".join(card(case, media["cases"][case["id"]], ui) for case in category["cases"])
        if not cards:
            cards = f'<div class="empty-showcase">{escape(category.get("empty_message", ui["EMPTY_MESSAGE"]))}</div>'
        badge_cls = " is-ood" if category["id"] != "temporal" else ""
        badge_html = f'<span class="track-badge{badge_cls}">{escape(category["badge"])}</span>' if category.get("badge") else ""
        sections.append(f'''<section class="task-section container" id="{category["id"]}" aria-labelledby="task-{category["id"]}">
          <div class="task-heading">
            <span class="task-number" aria-hidden="true">{i:02}</span>
            <div>
              <div class="task-title-row"><h2 id="task-{category["id"]}">{escape(category["title"])}</h2>{badge_html}</div>
              <p>{escape(category["description"])}</p>
            </div>
          </div>
          {cards}
        </section>''')

    case_count = sum(len(c["cases"]) for c in content["categories"])
    values = {key: value for key, value in ui.items()}
    values["META_DESCRIPTION"] = ui["META_DESCRIPTION"].format(case_count=case_count)
    values.update({
        "LANG": lang,
        "TITLE": content["title"],
        "AUTHOR": content["author"],
        "AFFILIATION": content["affiliation"],
        "CANONICAL": content["canonical"] + (output if lang != "en" else ""),
        "EN_CANONICAL": content["canonical"],
        "ZH_CANONICAL": content["canonical"] + "zh.html",
        "REPO_URL": content["repository"],
        "ARXIV_URL": content["arxiv"],
        "HF_URL": content["huggingface"],
        "MODELSCOPE_URL": content["modelscope"],
        "CATEGORY_COUNT": str(len(content["categories"])),
        "CASE_COUNT": str(case_count),
        "SHOWCASES": "\n".join(sections),
        "LOGO_LOCKUP_INNER": logo_lockup_inner(),
        "HERO_WALL": hero_wall(),
        "LANGUAGE_SWITCH": language_switch(lang, ui),
        "BENCHMARK_HIGHLIGHTS": benchmark_highlights(benchmark, ui),
        "BENCHMARK_MAIN_TABLE": benchmark_main_table(benchmark, ui),
        "BENCHMARK_ABLATION_TABLE": benchmark_ablation_table(benchmark, ui),
        "RUNTIME_COPY": json.dumps({
            "play": ui["PLAY"],
            "pause": ui["PAUSE"],
            "loading": ui["LOADING"],
            "playAll": ui["PLAY_ALL"],
            "pauseAll": ui["PAUSE_ALL"],
            "timeUnit": ui["TIME_UNIT"],
            "clipboardSuccess": ui["CLIPBOARD_SUCCESS"],
            "clipboardError": ui["CLIPBOARD_ERROR"],
        }, ensure_ascii=False).replace("<", "\\u003c"),
    })
    raw = {
        "SHOWCASES",
        "LOGO_LOCKUP_INNER",
        "HERO_WALL",
        "LANGUAGE_SWITCH",
        "RUNTIME_COPY",
        "BENCHMARK_HIGHLIGHTS",
        "BENCHMARK_MAIN_TABLE",
        "BENCHMARK_ABLATION_TABLE",
    }

    def replace(match):
        key = match.group(1)
        value = values[key]
        return value if key in raw or key.endswith("_HTML") else escape(value, quote=True)

    html = re.sub(r"\{\{([A-Z0-9_]+)\}\}", replace, (ROOT / "index.template.html").read_text())
    if "{{" in html:
        raise ValueError("Unresolved template token")

    for name, attribute in [
        ("assets/paper.pdf", "href"),
        ("assets/method-overview.pdf", "href"),
        ("assets/method-overview.webp", "src"),
        ("assets/scaling.pdf", "href"),
        ("assets/scaling.webp", "src"),
        ("styles.css", "href"),
        ("app.js", "src"),
        ("assets/project-logo.svg", "src"),
        ("assets/hf-logo.svg", "src"),
        ("assets/modelscope-logo.svg", "src"),
        ("assets/favicon.svg", "href"),
    ]:
        version = sha256((DIST / name).read_bytes()).hexdigest()[:12]
        html = html.replace(f'{attribute}="{name}"', f'{attribute}="{name}?v={version}"')

    (DIST / output).write_text(html)
    print(f"Built {output}: {len(sections)} tracks, {case_count} five-way comparisons ({lang}).")


def main():
    media = json.loads((DIST / "data/media.json").read_text())
    benchmark = json.loads((ROOT / "benchmark.json").read_text())
    (DIST / "data/benchmark.json").write_text(json.dumps(benchmark, ensure_ascii=False, indent=2) + "\n")
    contents = [json.loads((ROOT / name).read_text()) for name in ["content.json", "content.zh.json"]]
    selection = lambda c: [(g["id"], [x["id"] for x in g["cases"]]) for g in c["categories"]]
    assert selection(contents[0]) == selection(contents[1]), "Language editions must show the same selected cases"
    for content, code, lang, output in zip(contents, ["en", "zh"], ["en", "zh-CN"], ["index.html", "zh.html"]):
        ui = json.loads((ROOT / "locales" / f"{code}.json").read_text())
        edition(content, media, benchmark, ui, lang, output)


if __name__ == "__main__":
    main()
