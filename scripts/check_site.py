#!/usr/bin/env python3
"""Verify ProxyEditor bilingual pages, 5-way OmniEdit-Bench videos, benchmark tables, and privacy hygiene."""

from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.elements = []

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))


def require(value, message):
    if not value:
        raise AssertionError(message)


def main():
    source = (DIST / "index.html").read_text()
    page = Page()
    page.feed(source)
    content = json.loads((ROOT / "content.json").read_text())
    media = json.loads((DIST / "data/media.json").read_text())
    provenance = json.loads((DIST / "data/media-provenance.json").read_text())
    benchmark = json.loads((ROOT / "benchmark.json").read_text())

    categories = content["categories"]
    cases = [case for category in categories for case in category["cases"]]
    ids = [attrs["id"] for _, attrs in page.elements if "id" in attrs]
    require(len(ids) == len(set(ids)), "Duplicate HTML IDs")
    require(len(categories) == 4 and len(cases) == 12, "Expected 4 OmniEdit-Bench tracks and 12 curated cases")
    require(len({case["id"] for case in cases}) == len(cases), "Duplicate selected cases")
    require(set(media["cases"]) == {case["id"] for case in cases}, "Media case mismatch")
    require(set(provenance["cases"]) == set(media["cases"]), "Provenance selection mismatch")

    for category in categories:
        require(len(category["cases"]) == 3, f"Expected 3 cases in track {category['id']}")
        require(category["id"] in ids, f"Track section missing: {category['id']}")
        for case in category["cases"]:
            require(f"case-{case['id']}" in ids, f"Expanded case missing: {case['id']}")

    videos = [attrs for tag, attrs in page.elements if tag == "video"]
    require(len(videos) == 5 * len(cases), "Expected five video elements per case")
    expected_videos = {item["src"] for case in media["cases"].values() for item in case["media"]}
    actual_videos = {path.relative_to(DIST).as_posix() for path in (DIST / "assets/cases").rglob("*.mp4")}
    require(actual_videos == expected_videos, "Unselected or missing published video files")

    for attrs in videos:
        require("src" not in attrs, "Video eagerly acquires a source")
        require(all(key in attrs for key in ["muted", "playsinline", "loop", "data-src"]), "Playback attributes missing")
        require(attrs.get("preload") == "none", "Video preload must be none before activation")

    for _, attrs in page.elements:
        for key in ["href", "src", "data-src"]:
            value = attrs.get(key)
            if not value:
                continue
            url = urlsplit(value)
            if url.scheme or url.netloc:
                require(url.scheme == "https", f"Unexpected external URL scheme: {url.scheme}")
                continue
            if url.path:
                path = (DIST / unquote(url.path)).resolve()
                require(path.is_relative_to(DIST), "Asset escapes published directory")
                require(path.is_file(), f"Missing published file: {url.path}")
            elif url.fragment:
                require(url.fragment in ids, f"Unresolved page anchor: {url.fragment}")

    # Bilingual parity checks
    require(source.index('id="method"') < source.index('id="results"'), "Method must precede results")
    chinese_source = (DIST / "zh.html").read_text()
    chinese_page = Page()
    chinese_page.feed(chinese_source)
    require('<html lang="zh-CN">' in chinese_source, "Chinese document language missing")
    require(chinese_source.index('id="method"') < chinese_source.index('id="results"'), "Chinese method must precede results")
    chinese_ids = [attrs["id"] for _, attrs in chinese_page.elements if "id" in attrs]
    require(set(chinese_ids) == set(ids) and len(chinese_ids) == len(set(chinese_ids)), "Language anchors differ")
    chinese_videos = [attrs for tag, attrs in chinese_page.elements if tag == "video"]
    require({v["data-src"] for v in chinese_videos} == {v["data-src"] for v in videos}, "Language media differs")
    require(len(chinese_videos) == len(videos), "Chinese comparison views missing")
    require(all("src" not in v and v.get("preload") == "none" for v in chinese_videos), "Chinese videos load eagerly")
    require("{{" not in source and "{{" not in chinese_source, "Unresolved template token")

    for document, parsed, current_language in [(source, page, "en"), (chinese_source, chinese_page, "zh-CN")]:
        links = [a for tag, a in parsed.elements if tag == "a" and "data-language-page" in a]
        require({a["href"] for a in links} == {"index.html", "zh.html"}, "Language switch missing")
        require([a["hreflang"] for a in links if a.get("aria-current") == "page"] == [current_language], "Wrong active language")
        for _, attrs in parsed.elements:
            for key in ["href", "src", "data-src"]:
                url = urlsplit(attrs.get(key, ""))
                if url.scheme or url.netloc or not url.path:
                    continue
                path = (DIST / unquote(url.path)).resolve()
                require(path.is_relative_to(DIST) and path.is_file(), f"Missing language asset: {url.path}")
        require(document.index('id="benchmark"') > max(document.index(f'id="{c["id"]}"') for c in categories), "Benchmark must follow showcases")
        require(document.index('id="benchmark"') < document.index('class="citation-section'), "Benchmark must precede citation")
        # Ensure deprecated OpenVE prototype labels are gone and ProxyEditor key markers exist
        require("OpenVE-Bench" not in document, "Deprecated OpenVE-Bench copy still present")
        require("ProxyEditor" in document and "Wan 3.0" in document and "H3-Open" in document, "Core ProxyEditor entities missing")
        require("INT8" not in document, "Raw INT8 label should be replaced with quantized wording")
        require("3.34" in document and "3.06" in document and "3.02" in document and "2.62" in document, "Core Table 1 numbers missing")
        # Navbar & Hero arXiv and GitHub links are live without Coming soon (no separate PDF button)
        nav_paper = re.search(r'<a class="nav-paper"[^>]*href="https://arxiv\.org/abs/2612\.10888"[^>]*>(.*?)</a>', document, re.S)
        arxiv_btn = re.search(r'<a class="button button-paper"[^>]*href="https://arxiv\.org/abs/2612\.10888"[^>]*>(.*?)</a>', document, re.S)
        pdf_btn = re.search(r'<a class="button button-paper"[^>]*href="https://arxiv\.org/pdf/2612\.10888"[^>]*>(.*?)</a>', document, re.S)
        github_btn = re.search(r'<a class="button button-github"[^>]*>(.*?)</a>', document, re.S)
        require(nav_paper and "Coming soon" not in nav_paper.group(1), "Navbar paper link must point to arXiv:2612.10888 without Coming soon")
        require(arxiv_btn and "Coming soon" not in arxiv_btn.group(1), "Hero arXiv button must link to arXiv:2612.10888 without Coming soon")
        require(pdf_btn is None, "Hero PDF button should be removed since arXiv already provides the PDF")
        require("is-coming-soon" not in document, "Stale is-coming-soon class still present on paper links")
        require("assets/paper.pdf" not in document, "Paper links should point to arXiv rather than local assets/paper.pdf")
        require(github_btn and "Coming soon" not in github_btn.group(1), "GitHub hero button must not contain Coming soon pill")
        require('name="citation_arxiv_id" content="2612.10888"' in document, "Citation arXiv meta tag missing")
        require('name="citation_pdf_url" content="https://arxiv.org/pdf/2612.10888"' in document, "Citation PDF meta tag missing")
        require("https://github.com/Yuanhong-Zheng/proxyeditor" in document, "GitHub URL must point to proxyeditor repo")
        require("https://huggingface.co/zyh200727/ProxyEditor" in document, "Hugging Face URL must point to zyh200727/ProxyEditor")
        require("https://www.modelscope.cn/models/YuanhongZheng/ProxyEditor" in document, "ModelScope URL must point to YuanhongZheng/ProxyEditor")
        require("https://yuanhong-zheng.github.io/proxyeditor/" in document, "Canonical URL must point to proxyeditor page")
        require("code-guided-video-editing" not in document, "Old code-guided-video-editing URL still present")

    # Benchmark JSON sync
    require(benchmark == json.loads((DIST / "data/benchmark.json").read_text()), "Published benchmark differs from source")
    require(benchmark["benchmark"] == "OmniEdit-Bench" and benchmark["tasks_total"] == 690, "Wrong benchmark metadata")

    # BibTeX clipboard sync
    app_js = (DIST / "app.js").read_text()
    require("arXiv preprint arXiv:2612.10888" in app_js and "https://arxiv.org/abs/2612.10888" in app_js, "app.js BibTeX must reference arXiv:2612.10888")

    # Media provenance integrity
    expected_roles = ["source", "proxy", "h3-open", "wan3", "proxyeditor"]
    for cid, case in provenance["cases"].items():
        roles = [m["role"] for m in case["media"]]
        require(roles == expected_roles, f"Wrong view roles for {cid}: {roles}")
        sched = case["proxy_schedule"]
        require(sched["proxy_condition_steps"] == list(range(1, 6)), f"Wrong proxy schedule: {cid}")
        require(sched["source_condition_steps"] == list(range(1, 21)), f"Wrong source schedule: {cid}")
        for item in case["media"]:
            video = DIST / item["src"]
            require(sha256(video.read_bytes()).hexdigest() == item["published_file_sha256"], f"Video hash mismatch: {item['src']}")
            require(item["width"] == 960 and item["height"] == 544 and item["fps"] == 24, f"Unexpected video geometry: {item['src']}")
            require(item["faststart"], f"Missing faststart: {item['src']}")
            poster = item["poster"]
            require(sha256((DIST / poster["src"]).read_bytes()).hexdigest() == poster["sha256"], f"Poster hash mismatch: {poster['src']}")
        if case["track"] == "reference":
            ref = case.get("reference")
            require(ref and sha256((DIST / ref["src"]).read_bytes()).hexdigest() == ref["sha256"], f"Missing or changed reference image: {cid}")

    # Privacy & GitHub size guards
    private_patterns = [
        r"/ytech[^\s\"']+",
        r"\b(?:olp_|gho_)[A-Za-z0-9]{12,}",
        r"\b(?:sk-|AIza)[A-Za-z0-9_-]{16,}",
        r"https?://(?:10\.|127\.|localhost)",
        r"2987061232@qq\.com",
    ]
    for path in DIST.rglob("*"):
        if path.is_file():
            require(path.stat().st_size < 50 * 1024 * 1024, f"File exceeds 50MB GitHub limit: {path.relative_to(DIST)}")
        if path.suffix in {".html", ".js", ".css", ".json", ".svg"}:
            body = path.read_text()
            require(not any(re.search(pattern, body) for pattern in private_patterns), f"Private data leak in {path.relative_to(DIST)}")

    size = sum(path.stat().st_size for path in DIST.rglob("*") if path.is_file())
    print(json.dumps({
        "project": "ProxyEditor",
        "languages": ["en", "zh-CN"],
        "tracks": len(categories),
        "cases": len(cases),
        "videos": len(videos),
        "paper_pdf_bytes": (DIST / "assets/paper.pdf").stat().st_size,
        "published_mb": round(size / (1024 * 1024), 2),
        "verified_media": True,
        "privacy_clean": True,
    }, indent=2))


if __name__ == "__main__":
    main()
