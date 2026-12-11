"""Build the public and full editions of the Regional Transit Funding Model.

Reads the vetted page in model/ and writes two files to editions/dist/, then copies the public
and full pages to the hosted folder named by publish_folder in config.yaml:
  - the public edition: the Existing funding snapshot page alone, fixed to the source data,
    with a link to the full model in the header
  - the full edition: the model page, with the same Existing funding snapshot heading and note

The main build, the template, and model/ are not changed.
Usage, from pipeline/:  propy editions/build_editions.py
"""
from __future__ import annotations

import html
import json
import re
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent


class EditionError(Exception):
    pass


def cut(s: str, start: str, end: str, what: str, keep_end: bool = True) -> str:
    """Remove the text from `start` up to `end`. Both markers must occur exactly once."""
    for m in (start, end):
        if s.count(m) != 1:
            raise EditionError(f"{what}: expected one match for {m[:70]!r}, found {s.count(m)}. The page layout changed; update build_editions.py.")
    a = s.index(start)
    b = s.index(end, a)
    return s[:a] + (s[b:] if keep_end else s[b + len(end):])


def swap(s: str, old: str, new: str, what: str) -> str:
    if s.count(old) != 1:
        raise EditionError(f"{what}: expected one match for {old[:70]!r}, found {s.count(old)}. The page layout changed; update build_editions.py.")
    return s.replace(old, new)


def existing_page_text(s: str, cfg: dict) -> str:
    """Heading and note on Existing funding snapshot. Used by both editions."""
    ex = cfg["existing_page"]
    s = swap(s, '<h2>Existing funding snapshot, FY 26-27 <span class="upd fixed">Source data</span></h2>',
             f'<h2>{html.escape(ex["heading"], quote=False)}</h2>', "page heading")
    # The script still fills #exAsOf, so keep it as an empty hidden element and show the fixed text beside it.
    s = swap(s, '<p class="today-note" id="exAsOf"></p>',
             f'<p class="today-note">{html.escape(ex["subtext"], quote=False)}</p><p id="exAsOf" hidden></p>', "page subtext")
    return s


def make_full(s: str, cfg: dict) -> str:
    s = existing_page_text(s, cfg)
    g = cfg["full"].get("gate")
    if g:
        s = add_gate(s, g, cfg["public"]["file"])
    return s


def add_gate(s: str, g: dict, public_file: str) -> str:
    """Inline the passphrase gate at the top of <head>, so it runs before the page shows."""
    if not str(g.get("hash") or "").strip():
        raise EditionError("No passphrase is set for the full page. Run set_passphrase.bat, then build again.")
    if not re.fullmatch(r"[0-9a-f]{64}", str(g["hash"]).strip()):
        raise EditionError("gate.hash in config.yaml is not a SHA-256 hash. Run set_passphrase.bat to set it.")
    settings = {"hash": str(g["hash"]).strip(), "salt": g["salt"], "key": g["key"], "ttlDays": int(g.get("ttl_days", 30)),
                "requestEmail": g["request_email"], "requestSubject": g.get("request_subject", "Passphrase request"),
                "title": g["title"], "message": g["message"], "logo": g["logo"],
                "publicPage": public_file, "publicLinkText": g.get("public_link_text", "Open the public page"),
                "agreement": g.get("agreement", ""), "disclaimer": g.get("disclaimer", "")}
    js = (HERE / "gate.js").read_text(encoding="utf-8")
    if js.count("__SETTINGS__") != 1:
        raise EditionError("gate.js must contain the __SETTINGS__ token once.")
    js = js.replace("__SETTINGS__", json.dumps(settings, ensure_ascii=False).replace("</", "<\\/"))
    block = '<meta name="robots" content="noindex" />\n<!-- Passphrase gate (pipeline/editions/gate.js) -->\n<script>\n' + js + '\n</script>\n'
    return swap(s, '<meta charset="UTF-8" />\n', '<meta charset="UTF-8" />\n' + block, "gate placement")


def make_public(s: str, cfg: dict, full_file: str) -> str:
    pub = cfg["public"]

    # Header: add a link to the full model. Drop the scenario bar.
    link = f'<a class="linkbtn hdr-full" href="{html.escape(full_file)}">{html.escape(pub["full_link_text"])}</a>\n'
    s = swap(s, "  </div>\n</header>", "    " + link + "  </div>\n</header>", "header link")
    s = swap(s, '">Beta</span>', f'">{html.escape(pub["status_label"], quote=False)}</span>', "status chip")
    s = cut(s, '<div class="scenario-bar">', '<main class="wrap">', "scenario bar")

    # Keep only Existing funding snapshot: no tab bar, no Overview, no other panels, no editing dialogs.
    s = cut(s, '<nav class="tabbar"', "  <!-- ═════════ EXISTING FUNDING CONDITIONS ═════════ -->", "tab bar and overview")
    s = cut(s, "  <!-- ═════════ INPUTS AND ASSUMPTIONS ═════════ -->", "</main>", "other panels")
    s = cut(s, "<!-- Funding source editor -->", "<!-- Source data", "editing dialogs")
    s = swap(s, 'id="panel-existing" data-panel="existing" aria-labelledby="tab-existing" hidden>',
             'id="panel-existing" data-panel="existing" aria-label="Existing funding snapshot">', "existing panel")

    s = existing_page_text(s, cfg)

    # Citations point to the Sources and notes tab, which this page does not have. Remove the superscripts.
    s, n = re.subn(r'<sup class="cn">.*?</sup>', "", s)
    if n == 0:
        raise EditionError("citations: no superscripts found. The page layout changed; update build_editions.py.")
    s = swap(s, "const supHtml = ns => (ns = [...new Set(ns.filter(Boolean))]).length ?", "const supHtml = ns => false ?", "citation helper")

    # Source lines: name the study, not workbook tabs (config.yaml public.source_text).
    for i, r in enumerate(pub.get("source_text") or []):
        s = swap(s, r["find"], r["replace"], f"public source text {i + 1}")

    # Text that refers to editing or to other tabs.
    s = swap(s, " Edit these on Service and funding inputs.", "", "inventory note")
    s = swap(s, "User edits change the One-year outlook and Five-year outlook tabs. ", "", "existing conditions note")

    s = swap(s, "</head>", "<style>\n  /* public edition */\n"
             "  .hdr-full { display: inline-block; text-decoration: none; }\n"
             "  .beta-chip { font-size: 1.1rem; padding: 0.15rem 0.75rem; color: var(--ct-red-text); border-color: var(--ct-red-text); background: var(--ct-red-light); }\n"
             "</style>\n</head>", "page head")

    # Script: open on Existing funding snapshot, controls removed above resolve to a no-op,
    # and nothing is read from or saved to browser storage.
    s = swap(s, "let CURRENT_TAB = 'overview';", "let CURRENT_TAB = 'existing';", "start tab")
    s = swap(s, "  renderTab('overview');\n", "  renderTab('existing');\n", "start tab")
    s = swap(s, "const $ = id => document.getElementById(id);",
             "/* Public edition: controls removed from this page resolve to a no-op object. */\n"
             "const NOOP = new Proxy(function () {}, { get: (t, k) => k === Symbol.toPrimitive ? () => '' : k === Symbol.iterator ? function* () {} : NOOP, set: () => true, apply: () => NOOP });\n"
             "const $ = id => document.getElementById(id) || NOOP;", "element lookup")
    s = swap(s, "  try { const raw = localStorage.getItem(STORE_KEY); if (raw) p = JSON.parse(raw); } catch (e) { p = null; }",
             "  p = null; /* public edition: always the source data */", "load state")
    s = swap(s, "  try { localStorage.setItem(STORE_KEY, JSON.stringify(S)); saveOk = true; } catch (e) { saveOk = false; }",
             "  saveOk = true; /* public edition: nothing is saved */", "save state")
    s = swap(s, "function scenWrite(list) { try { localStorage.setItem(SCEN_KEY, JSON.stringify(list)); return true; } catch (e) { return false; } }",
             "function scenWrite(list) { return false; /* public edition: no saved scenarios */ }", "saved scenarios")
    s = swap(s, "function scenAll() { try { const v = JSON.parse(localStorage.getItem(SCEN_KEY) || '[]'); return Array.isArray(v) ? v : []; } catch (e) { return []; } }",
             "function scenAll() { return []; /* public edition */ }", "saved scenarios list")

    for gone in ('id="panel-overview"', 'id="panel-inputs"', 'id="panel-assumptions"', 'class="tabbar"', 'id="btnExport"',
                 'id="btnReset"', 'id="dlgLine"', '<sup class="cn">', 'localStorage.setItem'):
        if gone in s:
            raise EditionError(f"public edition still contains {gone}.")
    return s


def main() -> int:
    cfg = yaml.safe_load((HERE / "config.yaml").read_text(encoding="utf-8"))
    src = (HERE / cfg["source_page"]).resolve()
    out = (HERE / cfg["output_folder"]).resolve()
    if not src.is_file():
        print(f"Source page not found: {src}")
        return 1
    out.mkdir(parents=True, exist_ok=True)
    page = src.read_text(encoding="utf-8")
    full_file = cfg["full"]["file"]
    try:
        public = make_public(page, cfg, full_file)
    except EditionError as e:
        print(f"Build stopped: {e}")
        return 1
    (out / cfg["public"]["file"]).write_text(public, encoding="utf-8", newline="\n")
    try:
        full = make_full(page, cfg)
    except EditionError as e:
        print(f"Build stopped: {e}")
        return 1
    (out / full_file).write_text(full, encoding="utf-8", newline="\n")
    print(f"Read {src}")
    print(f"  wrote {out / cfg['public']['file']} (public edition, {len(public):,} bytes)")
    print(f"  wrote {out / full_file} (full edition, model page with the Existing funding snapshot wording)")
    # Hosted copies in the site's docs folder. The public page links to the full page by file name, so both sit together.
    if cfg.get("publish_folder"):
        pub = (HERE / cfg["publish_folder"]).resolve()
        if not pub.parent.is_dir():
            print(f"Publish folder's parent not found: {pub.parent}. Check publish_folder in config.yaml.")
            return 1
        pub.mkdir(exist_ok=True)
        for name, text in ((cfg["public"]["file"], public), (full_file, full)):
            (pub / name).write_text(text, encoding="utf-8", newline="\n")
        print(f"  published the public and full pages to {pub}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
