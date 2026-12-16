"""Rich notes, kept as plain text so they read the same on Windows and Android.

    **bold**              bold
    [ ] to do / [x] done  a checklist line (also "- [ ]"); click the box to tick it
    https://...           a link (opens from the note's menu, or a click on an already selected note)

A note can also have a card colour (BoardItem.ncolor, "" = the usual dark card).
"""
import html
import re

URL = re.compile(r"https?://[^\s<>\"']+[^\s<>\"'.,;:!?)\]]")
CHECK = re.compile(r"^(\s*(?:[-*]\s+)?)\[( |x|X)\]\s?")
BOLD = re.compile(r"\*\*(.+?)\*\*")

# name -> (card, text, side bar, link, label). The same colours as RefPad for Android.
COLOURS = {
    "": ("#2A2A31", "#F4F4F5", "#FACC15", "#7DB7FF", "Dark"),
    "yellow": ("#FEF08A", "#1C1917", "#CA8A04", "#1D4ED8", "Yellow"),
    "red": ("#FECACA", "#1C1917", "#DC2626", "#1D4ED8", "Red"),
    "blue": ("#BFDBFE", "#0F172A", "#2563EB", "#1D4ED8", "Blue"),
    "green": ("#BBF7D0", "#052E16", "#16A34A", "#1D4ED8", "Green"),
    "purple": ("#E9D5FF", "#1E1B4B", "#9333EA", "#1D4ED8", "Purple"),
}


def colours(name: str):
    return COLOURS.get(name or "", COLOURS[""])


def check_state(line: str):
    """None for an ordinary line, else (ticked, where the text after the box starts)."""
    m = CHECK.match(line)
    if not m:
        return None
    return m.group(2) in "xX", m.end()


def links(text: str) -> list:
    return URL.findall(text or "")


def _inline(text: str, link: str) -> str:
    out, last = [], 0
    for m in URL.finditer(text):
        out.append(BOLD.sub(r"<b>\1</b>", html.escape(text[last:m.start()])))
        u = html.escape(m.group(0))
        out.append(f'<a href="{u}" style="color:{link}; text-decoration:underline">{u}</a>')
        last = m.end()
    out.append(BOLD.sub(r"<b>\1</b>", html.escape(text[last:])))
    return "".join(out)


def _faded(hex_colour: str) -> str:
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    return f"rgba({r},{g},{b},0.55)"


def to_html(text: str, colour: str = "") -> str:
    """The note as HTML for a QTextDocument: one paragraph (block) per line."""
    card, ink, bar, link, _ = colours(colour)
    rows = []
    for line in (text or "").split("\n"):
        st = check_state(line)
        if st is None:
            body = _inline(line, link)
        else:
            done, start = st
            box = "☒" if done else "☐"
            body = f"{box} " + _inline(line[start:], link)
            if done:
                body = f'<span style="text-decoration:line-through; color:{_faded(ink)}">{body}</span>'
        rows.append(f'<p style="margin:0; color:{ink}">{body or "&nbsp;"}</p>')
    return "".join(rows)


def toggle(text: str, line_no: int) -> str:
    """Ticks or unticks the checklist box on line `line_no` (unchanged if that line has no box)."""
    lines = (text or "").split("\n")
    if not 0 <= line_no < len(lines):
        return text
    m = CHECK.match(lines[line_no])
    if not m:
        return text
    i = m.start(2)
    lines[line_no] = lines[line_no][:i] + (" " if m.group(2) in "xX" else "x") + lines[line_no][i + 1:]
    return "\n".join(lines)
