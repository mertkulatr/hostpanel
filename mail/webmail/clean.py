"""İleti HTML'inin temizlenmesi. Asıl engel /api/view yanıtının CSP'sidir (betik yok); burası ikinci kattır."""
import base64
import html
import re

import nh3

TAGS = {"a", "abbr", "address", "b", "bdi", "bdo", "big", "blockquote", "br", "caption", "center", "cite", "code",
        "col", "colgroup", "dd", "del", "div", "dl", "dt", "em", "figcaption", "figure", "font", "h1", "h2", "h3",
        "h4", "h5", "h6", "hr", "i", "img", "ins", "li", "ol", "p", "pre", "q", "s", "small", "span", "strike",
        "strong", "sub", "sup", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "tt", "u", "ul"}
BOX = {"align", "valign", "width", "height", "bgcolor", "dir", "lang", "title", "style"}
ATTRS = {t: set(BOX) for t in TAGS}
ATTRS["a"] |= {"href", "name"}
ATTRS["img"] |= {"src", "alt", "border"}
ATTRS["table"] |= {"border", "cellpadding", "cellspacing"}
ATTRS["td"] |= {"colspan", "rowspan", "nowrap"}
ATTRS["th"] |= {"colspan", "rowspan", "nowrap"}
ATTRS["font"] |= {"color", "face", "size"}
ATTRS["ol"] |= {"start", "type"}
SAFE_IMG = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp"}
MAX_INLINE = 12 * 1024 * 1024
URL_CSS = re.compile(r"url\s*\(|expression|@import|\\", re.I)


def message_html(src, cids=None, images=False, get=None):
    """(temiz html, engellenen uzak görsel sayısı)"""
    cids, state = cids or {}, {"blocked": 0, "bytes": 0}

    def attr(tag, name, value):
        if name == "style":
            if URL_CSS.search(value):
                if re.search(r"url\s*\(\s*['\"]?\s*https?:", value, re.I) and not images:
                    state["blocked"] += 1
                    return ";".join(d for d in value.split(";") if not URL_CSS.search(d))
                if "\\" in value or re.search(r"expression|@import", value, re.I):
                    return None
            return value
        if tag == "img" and name == "src":
            v = value.strip()
            if v[:4].lower() == "cid:":
                p = cids.get(v[4:].strip("<>"))
                if p is None or p.get_content_type() not in SAFE_IMG:
                    return None
                raw = get(p)
                state["bytes"] += len(raw)
                if state["bytes"] > MAX_INLINE:
                    return None
                return f"data:{p.get_content_type()};base64,{base64.b64encode(raw).decode()}"
            if re.match(r"data:image/(png|jpe?g|gif|webp|bmp);base64,", v, re.I):
                return v
            if re.match(r"https?://", v, re.I):
                if images:
                    return v
                state["blocked"] += 1
            return None
        if name == "href" and not re.match(r"\s*(https?:|mailto:)", value, re.I):
            return None
        return value

    out = nh3.clean(src, tags=TAGS, attributes=ATTRS, attribute_filter=attr, strip_comments=True,
                    url_schemes={"http", "https", "mailto", "cid", "data"}, link_rel="noopener noreferrer nofollow",
                    set_tag_attribute_values={"a": {"target": "_blank"}},
                    clean_content_tags={"script", "style", "title", "template", "iframe", "object", "svg", "math"})
    return out, state["blocked"]


PLAIN_TAGS = {"a", "b", "blockquote", "br", "code", "div", "em", "h1", "h2", "h3", "hr", "i", "li", "ol", "p", "pre",
              "s", "strong", "u", "ul", "span", "table", "tbody", "thead", "tr", "td", "th"}


FONT = {"color": r"#[0-9a-f]{3,6}|[a-z]{3,20}", "size": r"[1-7]", "face": r"[a-z][a-z ,-]{1,60}"}


def editor_html(src):
    """Düzenleyiciye (sayfanın kendisine) konacak ya da gönderilecek HTML: görsel, sınıf ve stil yok; yazı rengi/boyu var."""
    return nh3.clean(src or "", tags=PLAIN_TAGS | {"font"}, attributes={"a": {"href"}, "font": set(FONT)},
                     attribute_filter=lambda t, n, v: v if t != "font" or re.fullmatch(FONT[n], v, re.I) else None, url_schemes={"http", "https", "mailto"},
                     link_rel=None, clean_content_tags={"script", "style", "title", "template", "iframe", "object",
                                                        "svg", "math"})


LINK = re.compile(r"\b(https?://[^\s<>\"']+[^\s<>\"'.,;:!?)\]])")


def text_html(text):
    """Düz metin iletiyi bağlantılı HTML'e çevirir."""
    out, last = [], 0
    for m in LINK.finditer(text):
        out.append(html.escape(text[last:m.start()]))
        u = html.escape(m.group(1), quote=True)
        out.append(f'<a href="{u}" target="_blank" rel="noopener noreferrer nofollow">{u}</a>')
        last = m.end()
    out.append(html.escape(text[last:]))
    return '<div class="plain">' + "".join(out) + "</div>"


def html_text(src):
    """HTML'in düz metin karşılığı (gönderilen iletinin text/plain parçası)."""
    s = re.sub(r"(?is)<(script|style)\b.*?</\1>", "", src or "")
    s = re.sub(r'(?is)<a\b[^>]*href="(https?:[^"]+)"[^>]*>(.*?)</a>',
               lambda m: m.group(2) if html.unescape(m.group(1)).rstrip("/") in html.unescape(m.group(2))
               else f"{m.group(2)} ({m.group(1)})", s)
    s = re.sub(r"(?i)<li\b[^>]*>", "\n- ", s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|h[1-6]|tr|blockquote|pre|ul|ol)>", "\n", s)
    s = html.unescape(re.sub(r"<[^>]+>", "", s)).replace("\xa0", " ")
    return re.sub(r"\n{3,}", "\n\n", s).strip() + "\n"
