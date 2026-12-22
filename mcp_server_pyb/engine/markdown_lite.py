import re
from markupsafe import Markup, escape

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")
_FENCE_RE = re.compile(r"^```")
_HR_RE = re.compile(r"^(-{3,}|\*{3,}|_{3,})$")
_UL_RE = re.compile(r"^[-*+]\s+(.*)$")
_OL_RE = re.compile(r"^(\d+)[.)]\s+(.*)$")
_QUOTE_RE = re.compile(r"^>\s?(.*)$")
_TABLE_SEP_RE = re.compile(r"^\|?[\s:|-]+\|[\s:|-]*$")

_CODE_RE = re.compile(r"`([^`]+)`")
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC_RE = re.compile(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")

_SAFE_HREF_RE = re.compile(r"^(https?://|/|#)")


def _inline(text):
    out = str(escape(text))
    out = _CODE_RE.sub(lambda m: "<code>%s</code>" % m.group(1), out)

    def image(match):
        alt, src = match.group(1), match.group(2)
        if not _SAFE_HREF_RE.match(src):
            return match.group(0)
        return '<img src="%s" alt="%s" loading="lazy">' % (src, alt)

    out = _IMAGE_RE.sub(image, out)
    out = _BOLD_RE.sub(lambda m: "<strong>%s</strong>" % m.group(1), out)
    out = _ITALIC_RE.sub(lambda m: "<em>%s</em>" % m.group(1), out)

    def link(match):
        label, href = match.group(1), match.group(2)
        if not _SAFE_HREF_RE.match(href):
            return match.group(0)
        if href.startswith("#"):
            return '<a href="%s">%s</a>' % (href, label)
        return '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (href, label)

    return Markup(_LINK_RE.sub(link, out))


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def render(source):
    lines = (source or "").replace("\r\n", "\n").split("\n")
    html, headings = [], []
    index = 0
    list_stack = []

    def close_lists():
        while list_stack:
            html.append("</%s>" % list_stack.pop())

    while index < len(lines):
        line = lines[index]

        if _FENCE_RE.match(line.strip()):
            close_lists()
            index += 1
            block = []
            while index < len(lines) and not _FENCE_RE.match(lines[index].strip()):
                block.append(lines[index])
                index += 1
            index += 1
            html.append("<pre><code>%s</code></pre>" % escape("\n".join(block)))
            continue

        if not line.strip():
            close_lists()
            index += 1
            continue

        heading = _HEADING_RE.match(line)
        if heading:
            close_lists()
            level = len(heading.group(1))
            text = heading.group(2).strip()
            anchor = _slug(text) or "section-%d" % index
            headings.append((level, text, anchor))
            html.append('<h%d id="%s">%s</h%d>' % (level, anchor, _inline(text), level))
            index += 1
            continue

        if _HR_RE.match(line.strip()):
            close_lists()
            html.append("<hr/>")
            index += 1
            continue

        if (line.lstrip().startswith("|") and index + 1 < len(lines)
                and _TABLE_SEP_RE.match(lines[index + 1].strip())):
            close_lists()
            header = _split_row(line)
            index += 2
            body = []
            while index < len(lines) and lines[index].lstrip().startswith("|"):
                body.append(_split_row(lines[index]))
                index += 1
            html.append(_render_table(header, body))
            continue

        quote = _QUOTE_RE.match(line)
        if quote:
            close_lists()
            block = []
            while index < len(lines) and _QUOTE_RE.match(lines[index]):
                block.append(_QUOTE_RE.match(lines[index]).group(1))
                index += 1
            html.append("<blockquote>%s</blockquote>" % _inline(" ".join(block)))
            continue

        bullet = _UL_RE.match(line.strip())
        numbered = _OL_RE.match(line.strip())
        if bullet or numbered:
            want = "ul" if bullet else "ol"
            if not list_stack or list_stack[-1] != want:
                close_lists()
                list_stack.append(want)
                html.append("<%s>" % want)
            body = bullet.group(1) if bullet else numbered.group(2)
            html.append("<li>%s</li>" % _inline(body))
            index += 1
            continue

        close_lists()
        block = []
        while index < len(lines) and lines[index].strip() and not _is_block_start(lines[index]):
            block.append(lines[index].strip())
            index += 1
        if block:
            html.append("<p>%s</p>" % _inline(" ".join(block)))
        else:
            index += 1

    close_lists()
    return Markup("\n".join(html)), headings


def _is_block_start(line):
    stripped = line.strip()
    return bool(
        _HEADING_RE.match(stripped) or _FENCE_RE.match(stripped)
        or _HR_RE.match(stripped) or _UL_RE.match(stripped)
        or _OL_RE.match(stripped) or _QUOTE_RE.match(stripped)
        or stripped.startswith("|"))


def _split_row(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _render_table(header, body):
    head = "".join("<th>%s</th>" % _inline(cell) for cell in header)
    rows = []
    for row in body:
        cells = "".join("<td>%s</td>" % _inline(cell) for cell in row)
        rows.append("<tr>%s</tr>" % cells)
    return ('<div class="table-responsive"><table class="table table-sm">'
            "<thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>"
            % (head, "".join(rows)))
