"""Transcribe the final report to the site's section layout using the matching TeX source.

PDF destinations and rendered captions verify the source's structure and numbering.
This offline editorial tool needs PyMuPDF and latex2mathml. It never reads
analytical records or runs a notebook.
"""
import html
import json
import re
import unicodedata
from pathlib import Path

import fitz
from latex2mathml.converter import convert

ROOT = Path(__file__).resolve().parents[1]
ROUTES = ["/introduction", "/data-cleaning", "/visualization", "/feature-engineering", "/model-fitting", "/conclusion"]
FIGURE = re.compile(r"\\fig\[[^\]]+\]\{v7_figures/([^}]+)\.png\}\s*\{([^{}]+)\}\s*\{([^}]+)\}")
# Literal TeX commands are kept as raw patterns to make them easy to compare with the source.
HEADINGS = re.compile(r"\\(chapter|section|subsection)(\*)?\{([^{}]*)\}(?:\s*\\label\{([^}]+)\})?")
CAPTION = re.compile(r"\\caption\{([^{}]+)\}\s*\\label\{([^}]+)\}")


def normalize(value):
    value = unicodedata.normalize("NFKC", value).replace("−", "-").replace("’", "'")
    value = re.sub(r"-\s*\n\s*(?=\w)", "", value)
    return re.sub(r"\s+", "", value)


def math_markup(source, display="inline"):
    return convert(source.strip(), display=display)


def inline(source, references, citations):
    source = source.replace(r"\allowbreak{}", "").replace("~", " ")
    # Protect MathML and links from prose formatting.
    tokens = []
    def keep(markup):
        tokens.append(markup)
        return f"@@{len(tokens)-1}@@"
    source = re.sub(r"(?<!\\)\$(.*?)(?<!\\)\$", lambda m: keep(math_markup(m[1])), source, flags=re.S)
    source = re.sub(r"\\href\{([^{}]+)\}\{(?:\\textbf\{([^{}]+)\}|([^{}]+))\}",
                    lambda m: keep(html.escape(m[2] or m[3])) if 'colab.research.google.com' in m[1] else
                    keep(f'<a href="{html.escape(m[1].replace(chr(92), ""), quote=True)}">{html.escape(m[2] or m[3])}</a>'), source)
    for tag, element in (("texttt", "code"), ("nolinkurl", "code"),
                         ("textbf", "strong"), ("textit", "em"), ("emph", "em"), ("url", "a")):
        def replace(match):
            inner = match[1]
            if element == "a":
                return keep(f'<a href="{html.escape(inner, quote=True)}">{html.escape(inner)}</a>')
            text = inner if element == "code" else inner.replace("---", "—").replace("--", "–")
            return keep(f"<{element}>{html.escape(re.sub(r'\\([_%#&])', r'\1', text))}</{element}>")
        source = re.sub(r"\\" + tag + r"\{([^{}]*)\}", replace, source)
    source = re.sub(r"\\footnote\{([^{}]*)\}", lambda m: keep(f' <small class="text-ink-soft">({html.escape(m[1])})</small>'), source)
    source = re.sub(r"\\ref\{([^}]+)\}", lambda m: keep(f'<a href="{references[m[1]][1]}">{references[m[1]][0]}</a>'), source)
    source = re.sub(r"\\cite(?:\[([^\]]+)\])?\{([^}]+)\}",
                    lambda m: keep(f'<a href="/report?page=68">[{citations[m[2]]}{", " + m[1].replace("~", " ") if m[1] else ""}]</a>'), source)
    source = re.sub(r"\\\\(?:\[[^\]]*\])?", lambda _: keep("<br />"), source)
    source = re.sub(r"\\(?:small|large|centering)\b|[{}]", "", source)
    source = re.sub(r"\\([_%#&$])", r"\1", source).replace("---", "—").replace("--", "–")
    source = html.escape(" ".join(source.split()), quote=False)
    def insert(match):
        return re.sub(r"@@(\d+)@@", lambda item: insert(item) if int(item[1]) < int(match[1]) else item[0], tokens[int(match[1])])
    return re.sub(r"@@(\d+)@@", insert, source)


def prose(source, references, citations):
    source = re.sub(r"\\(?:begin|end)\{center\}|\\(?:clearpage|medskip|small|centering)\b", "\n\n", source)
    source = re.sub(r"(?m)^\\\s*$", "", source)
    out = []
    blocks = re.split(r"(\\begin\{enumerate\}.*?\\end\{enumerate\}|(?<!\\)\\\[.*?\\\])", source, flags=re.S)
    for block in blocks:
        if block.startswith(r"\begin{enumerate}"):
            items = re.split(r"\\item\s+", block.removesuffix(r"\end{enumerate}"))[1:]
            out.append("<ol>" + "".join(f"<li>{inline(item, references, citations)}</li>" for item in items) + "</ol>")
        elif block.startswith(r"\["):
            if r"\begin{gathered}" in block:
                labels = re.findall(r"\\text\{([^}]+)\}", block)
                out.append("<ol>" + "".join(f"<li>{html.escape(label)}</li>" for label in labels) + "</ol>")
            else:
                out.append(f'<div class="report-equation">{math_markup(block[2:-2], "block")}</div>')
        else:
            out.extend(f"<p>{inline(p, references, citations)}</p>" for p in re.split(r"\n\s*\n", block) if p.strip())
    return "".join(out)


def table_rows(source, references, citations):
    if r"\endhead" in source:
        source = re.sub(r"\\endfirsthead.*?\\endhead", "", source, flags=re.S)
    source = re.sub(r"\\(?:toprule|midrule|bottomrule)\b", "", source)
    rows = [row.strip() for row in re.split(r"\\\\(?:\[[^\]]+\])?", source) if row.strip()]
    parsed = [[inline(cell, references, citations) for cell in re.split(r"(?<!\\)&", row)] for row in rows]
    if not parsed or any(len(row) != len(parsed[0]) for row in parsed):
        raise ValueError(f"Invalid table near {source[:140]}")
    return parsed


def transcribe(tex, pdf):
    start = tex.index(r"\begin{abstract}")
    split = tex.index(r"\chapter*{Appendices}", start)
    end = tex.index(r"\chapter*{Group Contribution}", split)
    chunks = list(re.finditer(r"\\chapter\{([^{}]+)\}", tex[start:end]))
    offsets = [start + m.start() for m in chunks] + [end]
    references, chapters = {}, {}
    body = "\n".join(p.get_text() for p in pdf[11:65])
    body_normalized = normalize(body)
    bookmarks = dict((title, page) for level, title, page in pdf.get_toc() if level == 1)
    citations = {key: i for i, key in enumerate(re.findall(r"\\bibitem\{([^}]+)\}", tex), 1)}
    # The bibliography and abstract live in the exact PDF; no research text is inferred from plots.
    abstract = tex[start:].split(r"\end{abstract}", 1)[0].split("}", 1)[1]
    intro = tex[split:tex.index(r"\appendix", split)].split("\n", 2)[-1].strip()
    for i, match in enumerate(chunks):
        number = str(i + 1) if i < 6 else chr(ord("A") + i - 6)
        route = ROUTES[i] if i < 6 else "/appendices"
        chapter_title = html.unescape(match[1].replace(r"\&", "&"))
        raw = tex[offsets[i] + len(match[0]):min(offsets[i + 1], split) if i == 5 else offsets[i + 1]]
        chapter = {"title": chapter_title, "page": bookmarks[chapter_title], "blocks": []}
        chapters[number] = chapter
        bound = (r"\\begin\{table\}.*?\\end\{table\}"
                 r"|\\begingroup.*?\\endgroup"
                 r"|" + FIGURE.pattern + r"|" + HEADINGS.pattern)
        counts = {"Figure": 0, "Table": 0}
        section = subsection = unnumbered = 0
        offset = 0
        for mark in re.finditer(bound, raw, re.S):
            chapter["blocks"].append(("prose", raw[offset:mark.start()]))
            offset = mark.end()
            item = mark[0]
            if fig := FIGURE.fullmatch(item):
                kind, caption, key, asset = "Figure", fig[2], fig[3], fig[1]
            elif cap := CAPTION.search(item):
                kind, caption, key, asset = "Table", cap[1], cap[2], None
            elif heading := HEADINGS.fullmatch(item):
                label, star, title, key = heading.groups()
                if star:
                    unnumbered += 1
                    identifier = f"sec-{number}-{section}-note-{unnumbered}"
                    display = ""
                elif label == "section":
                    section += 1
                    subsection = 0
                    display = f"{number}.{section}"
                    identifier = f"sec-{number}-{section}"
                else:
                    subsection += 1
                    display = f"{number}.{section}.{subsection}"
                    identifier = f"sec-{number}-{section}-{subsection}"
                if key:
                    references[key] = (display, f"{route}#{identifier}")
                chapter["blocks"].append(("heading", identifier, display, title, label == "section"))
                continue
            else:
                raise ValueError(f"Unparsed block: {item[:100]}")
            counts[kind] += 1
            label = f"{kind} {number}.{counts[kind]}"
            anchor = label.lower().replace(" ", "-").replace(".", "-")
            references[key] = (label.split()[1], f"{route}#{anchor}")
            caption = caption.replace(r"\%", "%").replace("--", "–")
            if normalize(label + ": " + caption) not in body_normalized:
                raise ValueError(f"Caption differs from the final PDF: {label}: {caption}")
            if asset:
                chapter["blocks"].append(("figure", label, caption, asset))
            else:
                table = re.split(r"\\toprule\s*", item, maxsplit=1)[1]
                table = re.split(r"\\end\{(?:tabularx|longtable)\}", table)[0]
                chapter["blocks"].append(("table", label, caption, table))
        chapter["blocks"].append(("prose", raw[offset:]))
    for chapter in chapters.values():
        result = []
        for kind, *block in chapter["blocks"]:
            if kind == "prose":
                if content := prose(block[0], references, citations):
                    result.append({"kind": kind, "html": content})
            elif kind == "heading":
                anchor, number, title, major = block
                result.append({"kind": kind, "id": anchor, "number": number, "title": title, "major": major})
            else:
                label, caption, payload = block
                result.append({"kind": kind, "label": label, "caption": caption,
                               ("asset" if kind == "figure" else "rows"): payload if kind == "figure" else table_rows(payload, references, citations)})
        chapter["blocks"] = result
    return {"abstract": inline(abstract, references, citations), "appendicesLead": intro, "chapters": chapters}


def main():
    tex = (ROOT / "Final_B8_Submission.tex").read_text(encoding="utf-8")
    with fitz.open(ROOT / "Final_B8_Submission.pdf") as pdf:
        report = transcribe(tex, pdf)
    path = ROOT / "web/src/content/report-v7.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
