"""Script-free, offline reading view of an exported Director project."""
from html import escape

STYLE = """
*{box-sizing:border-box}body{background:#121619;color:#e9ece8;font:16px/1.55 system-ui;margin:0}
main{width:min(1190px,93%);margin:40px auto 80px}h1,h2,h3,p{margin:0 0 .65em}h1{font-size:clamp(32px,5vw,62px);
line-height:1.05;letter-spacing:-.03em}h2{font-size:26px;margin-top:1.4em}h3{font-size:19px}
small,.meta{color:#a7b5bc}small{font-size:13px}a{color:#91d6f1;text-underline-offset:3px}
nav{display:flex;flex-wrap:wrap;gap:18px;border-block:1px solid #394046;margin:24px 0;padding:13px 0}
details,article{background:#1b2125;border:1px solid #343e45;border-radius:10px;padding:18px;overflow-wrap:anywhere}
details{margin:9px 0}summary{cursor:pointer;font-weight:600}pre{font:inherit;white-space:pre-wrap;max-width:84ch}
section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(345px,100%),1fr));gap:16px}
article{display:flex;flex-direction:column;gap:10px}img{width:100%;aspect-ratio:16/9;object-fit:contain;background:#101316}
b{color:#e4be7c;font-variant-numeric:tabular-nums}article div{border-top:1px solid #394046;padding-top:10px}
article a{margin-right:12px}.approved{color:#94dbb5}.rejected{color:#f3a89d}details p{margin:12px 0}
@media print{body,main,article,details{color:black;background:white}article{break-inside:avoid}a,b,small{color:#333}}
"""


def text(value):
    return escape(str(value if value is not None else ""))


def render_index(export, totals):
    title = text(export.project["name"])
    story = export.story
    out = [f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
           f'<title>{title} · Director</title><style>{STYLE}</style><main>',
           f'<p class="meta">DIRECTOR &nbsp; / &nbsp; {text(export.created)}</p><h1>{title}</h1>',
           f'<p>{text(story["logline"])}</p><p class="meta">{totals["shots"]} shots · {totals["takes"]} takes · '
           f'{totals["versions"]} script versions</p>',
           '<nav><a href="#story">Story</a><a href="#scripts">Script history</a><a href="#notes">Questions and decisions</a>'
           '<a href="#board">Storyboard</a><a href="library/REFERENCE_LIBRARY.json">Library</a>'
           '<a href="story/form-drafts.json">Field drafts</a><a href="manifest.json">Manifest</a></nav>']
    if export.warnings:
        out.append(f'<details open><summary>Export notes · {len(export.warnings)}</summary><ul>')
        out.extend(f'<li>{text(item)}</li>' for item in export.warnings)
        out.append('</ul></details>')
    out += ['<h2 id="story">Story</h2>', f'<p class="meta">{text(story["format"])} · {text(story["length"])} · '
            f'{text(story["genre"])}</p>', f'<details open><summary>Earliest saved idea</summary><pre>{text(export.initial)}</pre></details>']
    if story["idea"] != export.initial:
        out.append(f'<details><summary>Current idea</summary><pre>{text(story["idea"])}</pre></details>')
    out.append(f'<details><summary>Working script</summary><pre>{text(story["script"])}</pre></details>')
    if story.get("trailer_outline"):
        out.append(f'<details><summary>Trailer outline</summary><pre>{text(story["trailer_outline"])}</pre></details>')
    out.append('<h2 id="scripts">Script history</h2>')
    for v in reversed(export.versions):
        root = f'story/versions/v{v["id"]:03d}'
        origin = f' ← v{v["parent"]}' if v["parent"] else ""
        out.append(f'<details><summary>v{v["id"]}{origin} · {text(v["provider"])} · {text(v["model"])} · '
                   f'{text(v["effort"])} · {text(v["created"])}</summary><pre>{text(v["answer"]["script"])}</pre>'
                   f'<a href="{root}/brief.md">Original brief</a> · <a href="{root}/version.json">Version data</a>')
        if v["answer"].get("trailer_outline"):
            out.append(f'<h4>Trailer outline</h4><pre>{text(v["answer"]["trailer_outline"])}</pre>')
        if v["parent"] and any(parent["id"] == v["parent"] for parent in export.versions):
            out.append(f' · <a href="{root}/reconstructed-review-request.md">Reconstructed review request</a>')
        for item in v["answer"].get("notes", []) + v["answer"].get("questions", []):
            out.append(f'<p>{text(item)}</p>')
        out.append('</details>')
    out.append('<h2 id="notes">Questions and decisions</h2>')
    if export.requests:
        out.append('<details><summary>Assistant requests and replies</summary>')
        for request in export.requests:
            path = f'story/requests/{request["id"]:03d}.json'
            out.append(f'<p><a href="{path}">{text(request["created"])} · {text(request["kind"])} · '
                       f'{text(request["provider"])}</a></p>')
        out.append('</details>')
    for stage, heading in (("idea", "Idea"), ("split", "Shot split"), ("review", "Story review")):
        out.append(f'<details><summary>{heading}</summary>')
        for r in story["rounds"]:
            if r["stage"] == stage:
                out.append(f'<p><b>{text(r["provider"])} · {text(r["at"])}</b></p><pre>{text(r["verdict"])}</pre>')
        for answer in story["answers"]:
            if answer.get("stage", "idea") == stage:
                out.append(f'<p><strong>{text(answer["q"])}</strong></p><pre>{text(answer["a"]) or "Unanswered"}</pre>')
        for item in story["findings"]:
            if item["stage"] == stage:
                out.append(f'<hr><p><b>{text(item["id"])} · {text(item["state"])}</b> {text(item.get("area"))}</p>'
                           f'<p>{text(item["issue"])}</p><p class="meta">{text(item.get("suggestion"))}</p>'
                           f'<pre>{text(item.get("note"))}</pre>')
        out.append('</details>')
    out.append('<h2 id="board">Storyboard</h2><section>')
    for shot in export.shots:
        folder = shot["folder"]
        duration = f' · {text(shot["seconds"])} s' if shot["seconds"] is not None else ""
        out.append(f'<article><b>{text(shot["number"])}{duration}</b><h3>{text(shot["name"])}</h3>')
        if shot["preview"]:
            out.append(f'<img loading="lazy" src="{folder}/{shot["preview"]}" alt="First frame">')
        out.append(f'<p>{text(shot["action"])}</p>')
        if shot["purpose"] or shot["framing"] or shot["join"]:
            out.append('<details><summary>Direction</summary>')
            for key, label in (("purpose", "Purpose"), ("framing", "Camera"), ("join", "Transition")):
                if shot[key]:
                    out.append(f'<p><b>{label}</b></p><p>{text(shot[key])}</p>')
            out.append('</details>')
        out.append(f'<p><a href="{folder}/shot.md">Shot</a>'
                   f'<a href="{folder}/shot.json">Details</a><a href="{folder}/inputs.json">Inputs</a>')
        if shot["id"]:
            out.append(f'<a href="{folder}/plan.json">Plan</a><a href="{folder}/setup.json">Setup</a>')
        out.append('</p>')
        for take in shot["takes"]:
            root = take["folder"]
            out.append(f'<div><strong class="{text(take["decision"])}">Take {take["number"]} · '
                       f'{text(take["decision"])}</strong> {" · hidden" if take["hidden"] else ""}</div>')
            if take["preview"]:
                out.append(f'<img loading="lazy" src="{root}/{take["preview"]}" alt="Take thumbnail">')
            if take["note"]:
                out.append(f'<p>{text(take["note"])}</p>')
            out.append(f'<small>{text(take["model"])} · Seed {text(take["seed"])}</small><p>')
            if take["video"]:
                out.append(f'<a href="{root}/{take["video"]}">Video</a>')
            if take["review"]:
                out.append(f'<a href="{root}/review/review.json">Review</a>')
            out.append(f'<a href="{root}/take.json">Attributes</a><a href="{root}/prompt.txt">Prompt</a></p>')
        out.append('</article>')
    return "".join(out) + "</section></main>"
