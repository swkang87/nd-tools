# ND뷰어 변환 부품. 쓰기: python nd.py 작업.json
# 작업: {"files":[..], "ext":"pdf", "op":"convert|join|extract|zip|small", "opt":{}, "out":폴더 또는 ""}
# 알림(표준 출력, 한 줄에 하나, 탭으로 나눔): P 번호 백분율 글 / OK 번호 경로 / ERR 번호 이유
import csv, datetime, html, io, json, math, os, re, shutil, struct, subprocess, sys, tempfile, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
BIN = HERE / "bin"
WIN = os.name == "nt"
sys.stdout.reconfigure(encoding="utf-8", newline="\n")
tmp_root = None
now = 0


class Fail(Exception):
    pass


def say(kind, *a):
    print(kind, now, *[str(x).replace("\t", " ").replace("\r", " ").replace("\n", " ") for x in a], sep="\t", flush=True)


def tool(name):
    p = BIN / (name + ".exe")
    if WIN:
        return str(p)
    return os.environ.get("ND_" + name.upper()) or name


def run(name, *args, cwd=None, ok=(0,), env=None):
    r = subprocess.run([tool(name), *map(str, args)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=cwd,
                       creationflags=0x08000000 if WIN else 0, env={**os.environ, **env} if env else None)
    out, err = (x.decode("utf-8", "replace") for x in (r.stdout, r.stderr))
    if r.returncode not in ok:
        raise Fail((err.strip() or out.strip() or name + " 오류").splitlines()[-1][:300])
    return out


def tmp(name=""):
    d = Path(tempfile.mkdtemp(dir=tmp_root))
    return d / name if name else d


def ext_of(p):
    n = Path(p).name.lower()
    for e in ("tar.gz", "tar.bz2", "tar.xz", "tar.zst"):
        if n.endswith("." + e):
            return e
    return Path(p).suffix.lower().lstrip(".")


def decode(b):
    if b[:3] == b"\xef\xbb\xbf":
        return b[3:].decode("utf-8", "replace")
    if b[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return b.decode("utf-16", "replace")
    for e in ("utf-8", "cp949"):
        try:
            return b.decode(e)
        except UnicodeDecodeError:
            pass
    return b.decode("cp949", "replace")


def read_text(p):
    return decode(Path(p).read_bytes()).replace("\r\n", "\n").replace("\r", "\n")


def write_text(p, s, bom=False):
    Path(p).write_bytes((b"\xef\xbb\xbf" if bom else b"") + s.replace("\r\n", "\n").replace("\n", "\r\n" if bom else "\n").encode("utf-8", "replace"))


# ── 글 문서: pandoc으로 읽고 쓰고, PDF는 typst로 짠다 ──
READ = {"md": "markdown", "markdown": "markdown", "html": "html", "htm": "html", "xhtml": "html", "docx": "docx", "docm": "docx", "dotx": "docx", "odt": "odt", "rtf": "rtf", "pptx": "pptx", "pptm": "pptx",
        "ppsx": "pptx", "epub": "epub", "fb2": "fb2", "rst": "rst", "tex": "latex", "latex": "latex", "org": "org", "adoc": "asciidoc", "asciidoc": "asciidoc", "typ": "typst", "wiki": "mediawiki",
        "mediawiki": "mediawiki", "dbk": "docbook", "docbook": "docbook", "ipynb": "ipynb", "textile": "textile", "man": "man", "opml": "opml"}
WRITE = {"docx": "docx", "odt": "odt", "rtf": "rtf", "html": "html", "md": "gfm", "txt": "plain", "epub": "epub", "pptx": "pptx", "rst": "rst", "tex": "latex", "org": "org", "adoc": "asciidoc", "typ": "typst",
         "ipynb": "ipynb", "fb2": "fb2", "wiki": "mediawiki", "textile": "textile", "opml": "opml", "dbk": "docbook"}
FONTS = ["Malgun Gothic", "NanumGothic", "Noto Sans CJK KR", "Noto Sans KR"]


def typ_str(s):
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "    ").replace("\n", "\\n") + '"'


def typst_out(src, dst, fmt="pdf", ppi=144):
    import typst
    kw = {"root": str(Path(src).parent), "format": fmt}
    if fmt == "png":
        kw["ppi"] = ppi
    r = typst.compile(str(src), **kw)
    pages = r if isinstance(r, list) else [r]
    if len(pages) == 1:
        Path(dst).write_bytes(pages[0])
        return [dst]
    outs = []
    for i, b in enumerate(pages):
        p = Path(dst).with_name(f"{Path(dst).stem}_{i + 1:0{len(str(len(pages)))}d}{Path(dst).suffix}")
        p.write_bytes(b)
        outs.append(p)
    return outs


def font_line():
    return "#set text(font: (" + ", ".join(typ_str(f) for f in FONTS) + "), size: 10.5pt, lang: \"ko\", fallback: true)\n"


def source_for_pandoc(p):
    """원본을 pandoc이 읽을 파일과 형식으로 바꾼다."""
    e = ext_of(p)
    if e in ("mhtml", "mht"):
        import email
        from email import policy
        m = email.message_from_bytes(Path(p).read_bytes(), policy=policy.default)
        for part in m.walk():
            if part.get_content_type() == "text/html":
                q = tmp("a.html")
                write_text(q, part.get_content())
                return q, "html"
        raise Fail("글이 없는 파일입니다.")
    if e in ("txt", "log", "text", "ini", "py", "js", "c", "cs", "java", "bat", "sh", "cfg", "conf", "srt"):
        q = tmp("a.md")
        write_text(q, "\n".join("| " + re.sub(r"([\\`*_{}\[\]<>#+\-.!|$^~@'\"])", r"\\\1", l) if l.strip() else "" for l in read_text(p).split("\n")))
        return q, "markdown"
    if e in ("mobi", "azw", "azw3", "prc"):
        import mobi
        try:
            d, f = mobi.extract(str(p))
        except Exception:
            raise Fail("DRM이 걸렸거나 손상된 전자책입니다.")
        t = tmp()
        shutil.copytree(d, t / "b", copy_function=shutil.copyfile)
        q = t / "b" / Path(f).relative_to(d)
        shutil.rmtree(d, True)
        return (q, "epub") if q.suffix == ".epub" else (q, "html")
    if e == "ipynb" or READ.get(e) in ("docx", "odt", "rtf", "pptx", "epub"):
        return Path(p), READ[e]
    if e in READ:  # 글자 파일은 UTF-8로 고쳐서 넘긴다
        q = tmp(Path(p).name)
        write_text(q, read_text(p))
        return q, READ[e]
    raise Fail("읽을 수 없는 형식입니다.")


def pandoc(src, fmt, dst, to, *more, cwd=None, orig="."):
    src, dst = Path(src).resolve(), Path(dst).resolve()
    args = [src, "-f", fmt, "-t", to, "-o", dst, "--resource-path", os.pathsep.join([str(src.parent), str(orig)]), *more]
    run("pandoc", *args, cwd=cwd or tmp())


PIC = "ndpictures"


def with_pictures(text, folder, link, dst):
    """글 파일과 거기 딸린 그림 폴더를 함께 저장한다."""
    s = read_text(text)
    if Path(folder).is_dir() and any(Path(folder).rglob("*.*")):
        dst = Path(dst)
        n, i = f"{dst.stem}_그림", 2
        while (dst.parent / n).exists():
            n, i = f"{dst.stem}_그림{i}", i + 1
        shutil.copytree(folder, dst.parent / n, copy_function=shutil.copyfile)
        s = s.replace(link + "/", n.replace(" ", "%20") + "/").replace(link + "\\", n.replace(" ", "%20") + "/")
    write_text(dst, s)


def doc_convert(p, dst, ext):
    e = ext_of(p)
    if ext == "txt" and e in ("txt", "log"):
        return write_text(dst, read_text(p), True)
    src, fmt = source_for_pandoc(p)
    orig = Path(p).resolve().parent
    if ext == "pdf":
        d = tmp()
        q = d / "a.typ"
        body = d / "b.typ"
        res = os.pathsep.join([str(Path(src).resolve().parent), str(orig)])
        run("pandoc", Path(src).resolve(), "-f", fmt, "-t", "typst", "-o", body, "--resource-path", res, "--extract-media=media", "--wrap=none", cwd=d)
        head = '#set page(paper: "a4", margin: 20mm)\n' + font_line() + ("#show raw: set text(font: (\"D2Coding\", \"Consolas\", " + ", ".join(typ_str(f) for f in FONTS) + "))\n") + TYPST_HELP
        t = body.read_text("utf-8")
        q.write_text(head + t, "utf-8")
        try:
            typst_out(q, dst)
        except Exception as x:  # 그림을 못 읽는 경우 그림을 빼고 다시
            t2 = re.sub(r"image\((\"[^\"]*\")[^)]*\)", "[]", t)
            if t2 == t:
                raise Fail("PDF로 짜지 못했습니다. " + str(x)[:200])
            q.write_text(head + t2, "utf-8")
            typst_out(q, dst)
        return
    if ext in ("hwpx", "hwp"):
        return to_hwp(src, fmt, dst, ext)
    if ext not in WRITE:
        raise Fail("지원하지 않는 변환입니다.")
    more = ["--standalone"]
    if ext == "html":
        more += ["--embed-resources", "--metadata", "pagetitle=" + Path(p).stem]
    if ext == "epub":
        more += ["--metadata", "title=" + Path(p).stem]
    if ext in ("txt", "md"):
        more += ["--wrap=none"]
    if ext in ("md", "rst", "tex", "org", "adoc", "typ", "wiki", "textile") and fmt in ("docx", "odt", "epub", "pptx", "rtf", "fb2"):
        d = tmp()  # 안에 든 그림은 옆 폴더에
        pandoc(src, fmt, d / "a", WRITE[ext], *more, "--extract-media=" + PIC, cwd=d)
        return with_pictures(d / "a", d / PIC, PIC, dst)
    pandoc(src, fmt, dst, WRITE[ext], *more, orig=orig)
    if ext == "txt":
        write_text(dst, read_text(dst), True)


TYPST_HELP = """#let horizontalrule = line(length: 100%, stroke: 0.5pt + luma(150))
#show heading: set block(above: 1.4em, below: 0.8em)
#show link: set text(fill: rgb("#1e5ab4"))
#set table(inset: 5pt, stroke: 0.5pt + luma(160))
#show table: set text(size: 9pt)
#show figure: set block(breakable: true)
#set par(leading: 0.75em)
"""


def flat(x):
    """pandoc 글 조각을 글자로 편다."""
    if isinstance(x, list):
        return "".join(flat(i) for i in x)
    if not isinstance(x, dict):
        return ""
    t, c = x.get("t"), x.get("c")
    if t == "Str":
        return c
    if t in ("Space", "SoftBreak"):
        return " "
    if t == "LineBreak":
        return "\n"
    if t in ("Code", "Math", "RawInline"):
        return c[1]
    if t in ("Link", "Span", "Quoted", "Cite"):
        return flat(c[1])
    if t in ("Image", "Note"):
        return ""
    return flat(c) if isinstance(c, list) else ""


def blocks_of(l, pre=""):
    out = []
    for b in l:
        t, c = b["t"], b.get("c")
        if t in ("Para", "Plain"):
            s = flat(c).strip()
            if s:
                out += [{"type": "paragraph", "text": pre + x} for x in s.split("\n")]
                pre = "  " * (len(pre) // 2) if pre else ""
        elif t == "Header":
            s = flat(c[2]).strip()
            if s:
                out.append({"type": "heading", "level": c[0], "text": s})
        elif t == "CodeBlock":
            out += [{"type": "paragraph", "text": x or " "} for x in c[1].split("\n")]
        elif t == "LineBlock":
            out += [{"type": "paragraph", "text": flat(x) or " "} for x in c]
        elif t in ("BulletList", "OrderedList"):
            for i, it in enumerate(c if t == "BulletList" else c[1]):
                out += blocks_of(it, "• " if t == "BulletList" else f"{(c[0][0] if t == 'OrderedList' else 1) + i}. ")
        elif t == "BlockQuote":
            out += blocks_of(c)
        elif t == "Div":
            out += blocks_of(c[1])
        elif t == "Figure":
            out += blocks_of(c[2])
        elif t == "DefinitionList":
            for k, ds in c:
                out.append({"type": "paragraph", "text": flat(k)})
                for d in ds:
                    out += blocks_of(d, "  ")
        elif t == "Table":
            rows = []
            for part in [c[3][1]] + [r for body in c[4] for r in (body[2], body[3])] + [c[5][1]]:
                for r in part:
                    rows.append(["\n".join(x["text"] for x in blocks_of(cell[4]) if "text" in x) for cell in r[1]])
            if rows and max(map(len, rows)):
                out.append({"type": "table", "rows": rows, "cell_align": "left"})
    return out


def to_hwp(src, fmt, dst, ext):
    ast = json.loads(run("pandoc", Path(src).resolve(), "-f", fmt, "-t", "json"))
    save_hwp(blocks_of(ast["blocks"]), dst, ext)


def save_hwp(blocks, dst, ext):
    if not blocks:
        raise Fail("옮길 글이 없습니다.")
    d = tmp()
    (d / "s.json").write_text(json.dumps({"version": "1", "font": "함초롬바탕", "blocks": blocks}, ensure_ascii=False), "utf-8")
    run("rhwp", "scaffold", d / "s.json", "-o", d / "b.hwpx")
    with zipfile.ZipFile(d / "b.hwpx") as a, zipfile.ZipFile(d / "a.hwpx", "w", zipfile.ZIP_DEFLATED) as z:  # 제목 앞에 저절로 붙는 1. 1.1. 을 뺀다
        for i in a.infolist():
            b = a.read(i)
            if i.filename.endswith("header.xml"):
                b = re.sub(rb'(<hh:heading\b[^>]*\btype=")OUTLINE"', rb'\1NONE"', b)
            z.writestr(i, b, i.compress_type)
    if ext == "hwpx":
        shutil.copyfile(d / "a.hwpx", dst)
    else:
        run("rhwp", "convert", d / "a.hwpx", dst)


# ── 한글 문서 (한글 프로그램 없이) ──
def hwp_convert(p, dst, ext):
    p = Path(p)
    if ext == "pdf":
        d = tmp()
        run("rhwp", "export-pdf", p, "-o", d / "a.pdf", *hwp_fonts(), env={"RHWP_WEBFONT_OFFLINE": "1"})
        shutil.move(d / "a.pdf", dst)
    elif ext == "hwpx":
        run("rhwp", "export-hwpx", p, dst)
    elif ext == "hwp":
        run("rhwp", "convert", p, dst)
    elif ext == "txt":
        d = tmp()
        run("rhwp", "export-text", p, "-o", d)
        l = sorted(d.rglob("*.txt"), key=natural)
        write_text(dst, "\n".join(read_text(x).rstrip() for x in l) + "\n", True)
    else:
        q = hwp_md(p)
        if ext == "md":
            md_out(q, dst)
        else:
            doc_convert(q, dst, ext)


def natural(f):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", f.name)]


def hwp_fonts():
    """바탕이 없는 PC에서는 있는 한글 글꼴로 대신한다. 안 그러면 글자가 빈칸이 된다."""
    f = Path(os.environ.get("SystemRoot", "C:\\Windows")) / "Fonts"
    if (f / "batang.ttc").exists() or not (f / "malgun.ttf").exists():
        return []
    return ["--fallback-serif", "맑은 고딕"]


def hwp_md(p):
    d = tmp()
    run("rhwp", "export-markdown", p, "-o", d)
    parts = sorted(d.rglob("*.md"), key=natural)
    if not parts:
        raise Fail("글을 꺼내지 못했습니다.")
    q = parts[0].parent / "all.md"
    out, fence = [], False
    for l in "\n\n".join(read_text(x).strip() for x in parts).split("\n"):  # 한 줄이 한 문단이다
        if out and not fence and l.strip() and out[-1].strip() and l[0] not in "|< " and out[-1][0] not in "<":
            out.append("")
        fence ^= l.startswith("```")
        out.append(l)
    write_text(q, "\n".join(out) + "\n")
    return q


def md_out(q, dst):
    l = list(q.parent.glob("*_assets"))
    with_pictures(q, l[0] if l else "-", l[0].name if l else "-", dst)


# ── PDF ──
def pdf_convert(p, dst, ext, opt):
    if ext in ("hwpx", "hwp"):
        return run("rhwp", "import-pdf", p, dst)
    h = tmp("a.hwpx")
    run("rhwp", "import-pdf", p, h, "--layout", "editable")
    if ext in ("xlsx", "csv"):
        t = json.loads(run("rhwp", "export-tables", h, "--json"))
        sheets = tables_from(t)
        if not sheets:
            raise Fail("표를 찾지 못했습니다.")
        return save_sheets([(f"표 {i + 1}", r) for i, r in enumerate(sheets)], dst, ext)
    q = hwp_md(h)
    if not re.search(r"\w", read_text(q)):
        raise Fail("글자 정보가 없는 스캔본입니다. 그림으로만 바꿀 수 있습니다.")
    md_out(q, dst) if ext == "md" else doc_convert(q, dst, ext)


def tables_from(t):
    out = []
    for x in t.get("tables", []):
        cells = x.get("cells") or []
        grid = {}
        for c in cells:
            r, k = c.get("row", 0), c.get("col", c.get("column", 0))
            grid[(r, k)] = c.get("text", "")
        if grid:
            R, C = max(r for r, _ in grid) + 1, max(k for _, k in grid) + 1
            out.append([[grid.get((r, k), "") for k in range(C)] for r in range(R)])
        elif x.get("rows") and isinstance(x["rows"], list):
            out.append([[c if isinstance(c, str) else c.get("text", "") for c in r] for r in x["rows"]])
    return out


def pdf_small(p, dst, opt):
    from pypdf import PdfReader, PdfWriter
    from PIL import Image
    r = PdfReader(p)
    if r.is_encrypted and not r.decrypt(opt.get("pw", "")):
        raise Fail("암호가 걸린 문서입니다.")
    w = PdfWriter(clone_from=r)
    seen = set()
    for i, page in enumerate(w.pages):
        say("P", int(90 * i / len(w.pages)), f"{i + 1} / {len(w.pages)}쪽")
        try:
            images = list(page.images)
        except Exception:
            continue
        for im in images:
            try:
                ref = im.indirect_reference
                o = ref.get_object()
                if ref.idnum in seen or "/SMask" in o or "/Mask" in o or o.get("/BitsPerComponent") == 1 or "ICCBased" in str(o.get("/ColorSpace")) and im.image.mode == "CMYK":
                    continue
                seen.add(ref.idnum)
                g = im.image
                if g.width * g.height < 40000 or g.mode not in ("RGB", "L"):
                    continue
                k = min(1, 1600 / max(g.size))
                n = g.resize((max(1, int(g.width * k)), max(1, int(g.height * k))), Image.LANCZOS) if k < 1 else g
                b = io.BytesIO()
                n.save(b, "JPEG", quality=70)
                if b.tell() < len(o._data) * 0.9:
                    im.replace(n, quality=70)
            except Exception:
                continue
    for page in w.pages:
        page.compress_content_streams()
    w.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    w.write(dst)
    w.close()
    if os.path.getsize(dst) >= os.path.getsize(p) * 0.97:
        raise Fail("이미 충분히 작은 PDF입니다.")


# ── 표 ──
def cell(v):
    if v is None:
        return ""
    if isinstance(v, float) and v == int(v) and abs(v) < 1e15:
        return str(int(v))
    if isinstance(v, datetime.datetime):
        return v.strftime("%Y-%m-%d" if v.time() == datetime.time() else "%Y-%m-%d %H:%M:%S")
    return str(v)


def trim(rows):
    rows = [list(r) for r in rows]
    while rows and not any(cell(c) for c in rows[-1]):
        rows.pop()
    w = max((max((i + 1 for i, c in enumerate(r) if cell(c)), default=0) for r in rows), default=0)
    return [(r + [None] * w)[:w] for r in rows]


def load_sheets(p):
    e = ext_of(p)
    if e in ("csv", "tsv"):
        s = read_text(p)
        first = s.split("\n", 1)[0]
        d = "\t" if e == "tsv" or first.count("\t") > first.count(",") else ";" if first.count(";") > first.count(",") else ","
        return [(Path(p).stem, list(csv.reader(io.StringIO(s), delimiter=d)))]
    if e in ("xlsx", "xlsm", "xltx", "xltm"):
        import openpyxl
        b = openpyxl.load_workbook(p, data_only=True, read_only=False)
        return [(s.title, trim(s.iter_rows(values_only=True))) for s in b.worksheets]
    if e in ("xls", "xlt"):
        import xlrd
        b = xlrd.open_workbook(p)
        f = lambda c: xlrd.xldate_as_datetime(c.value, b.datemode) if c.ctype == 3 else bool(c.value) if c.ctype == 4 else c.value
        return [(s.name, trim([[f(c) for c in s.row(i)] for i in range(s.nrows)])) for s in b.sheets()]
    if e == "xlsb":
        import pyxlsb
        with pyxlsb.open_workbook(p) as b:
            return [(n, trim([[c.v for c in r] for r in b.get_sheet(n).rows()])) for n in b.sheets]
    if e in ("ods", "fods"):
        from odf import opendocument, table, teletype
        out = []
        for t in opendocument.load(p).spreadsheet.getElementsByType(table.Table):
            rows = []
            for r in t.getElementsByType(table.TableRow):
                l = []
                for c in r.childNodes:
                    if c.qname[1] not in ("table-cell", "covered-table-cell"):
                        continue
                    n = int(c.getAttribute("numbercolumnsrepeated") or 1)
                    v = c.getAttribute("value")
                    v = float(v) if v and c.getAttribute("valuetype") in ("float", "currency", "percentage") else teletype.extractText(c)
                    l += [v] * min(n, 200 if v != "" else 50)
                rows += [l] * min(int(r.getAttribute("numberrowsrepeated") or 1), 1 if not any(cell(x) for x in l) else 10000)
            out.append((t.getAttribute("name"), trim(rows)))
        return out
    raise Fail("읽을 수 없는 표입니다.")


def save_sheets(sheets, dst, ext):
    sheets = [(n, r) for n, r in sheets if r] or [("Sheet1", [[""]])]
    dst = Path(dst)
    if ext == "xlsx":
        import openpyxl
        b = openpyxl.Workbook()
        b.remove(b.active)
        for n, rows in sheets:
            s = b.create_sheet(re.sub(r"[\[\]:*?/\\]", "_", str(n))[:31] or "Sheet")
            wide = {}
            for r in rows:
                s.append([re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", c) if isinstance(c, str) else c if isinstance(c, (int, float, bool, datetime.datetime, datetime.date)) or c is None else str(c) for c in r])
                for i, c in enumerate(r):
                    wide[i] = max(wide.get(i, 6), min(50, sum(2 if ord(x) > 255 else 1 for x in cell(c).split("\n")[0]) + 2))
            for row in s.iter_rows():  # '='로 시작하는 글이 수식이 되지 않게
                for c in row:
                    if c.data_type == "f":
                        c.data_type = "s"
            for i, v in wide.items():
                s.column_dimensions[openpyxl.utils.get_column_letter(i + 1)].width = v
        b.save(dst)
    elif ext in ("csv", "tsv"):
        made = []
        for n, rows in sheets:
            q = dst if len(sheets) == 1 else dst.with_name(f"{dst.stem}_{re.sub(r'[^0-9A-Za-z가-힣 _-]', '_', str(n))}{dst.suffix}")
            f = io.StringIO()
            csv.writer(f, delimiter="\t" if ext == "tsv" else ",", lineterminator="\n").writerows([[cell(c) for c in r] for r in rows])
            write_text(q, f.getvalue(), True)
            made.append(q)
        return made
    elif ext == "ods":
        from odf import opendocument, table, text
        b = opendocument.OpenDocumentSpreadsheet()
        for n, rows in sheets:
            t = table.Table(name=str(n))
            for r in rows:
                tr = table.TableRow()
                for c in r:
                    num = isinstance(c, (int, float)) and not isinstance(c, bool)
                    tc = table.TableCell(valuetype="float", value=c) if num else table.TableCell(valuetype="string")
                    tc.addElement(text.P(text=cell(c)))
                    tr.addElement(tc)
                t.addElement(tr)
            b.spreadsheet.addElement(t)
        b.save(str(dst))
    elif ext in ("html", "md", "txt"):
        if ext == "html":
            s = "<!doctype html><meta charset=utf-8><style>body{font-family:'Malgun Gothic',sans-serif}table{border-collapse:collapse}td{border:1px solid #bbb;padding:4px 8px}</style>" + "".join(
                f"<h2>{html.escape(str(n))}</h2><table>" + "".join("<tr>" + "".join(f"<td>{html.escape(cell(c))}</td>" for c in r) + "</tr>\n" for r in rows) + "</table>\n" for n, rows in sheets)
        elif ext == "md":
            f = lambda r: "| " + " | ".join(cell(c).replace("|", "\\|").replace("\n", " ") for c in r) + " |\n"
            s = "\n".join(f"## {n}\n\n" + f(rows[0]) + "|" + " --- |" * len(rows[0]) + "\n" + "".join(map(f, rows[1:])) for n, rows in sheets)
        else:
            s = "\n".join("\n".join("\t".join(cell(c) for c in r) for r in rows) + "\n" for _, rows in sheets)
        write_text(dst, s, ext == "txt")
    elif ext == "pdf":
        q = tmp("a.typ")
        s = font_line()
        for n, rows in sheets:
            w = max(map(len, rows))
            wide = [max(3, min(40, max(sum(2 if ord(x) > 255 else 1 for x in cell(r[i]) if i < len(r)) if i < len(r) else 0 for r in rows))) for i in range(w)]
            tot = sum(wide)
            size = 9.5 if tot < 90 else max(4, 9.5 * 130 / max(130, tot))
            s += f'#set page(paper: "a4", flipped: {str(tot > 90).lower()}, margin: 12mm)\n#set text(size: {size:.1f}pt)\n= #{typ_str(str(n))}\n#table(columns: ({", ".join(f"{x}fr" for x in wide)},), inset: 4pt, stroke: 0.4pt + luma(170),\n'
            for r in rows:
                s += ", ".join("[]" if i >= len(r) or not cell(r[i]) else ("align(right, " if isinstance(r[i], (int, float)) else "(") + typ_str(cell(r[i])) + ")" for i in range(w)) + ",\n"
            s += ")\n#pagebreak(weak: true)\n"
        q.write_text(s, "utf-8")
        typst_out(q, dst)
    elif ext in ("hwpx", "hwp"):
        bl = []
        for n, rows in sheets:
            bl += [{"type": "heading", "level": 1, "text": str(n)}, {"type": "table", "rows": [[cell(c) for c in r] for r in rows], "cell_align": "left"}]
        save_hwp(bl, dst, ext)
    else:
        write_data(records(sheets), dst, ext)
    return [dst]


def records(sheets):
    out = {}
    for n, rows in sheets:
        head = [cell(c) or f"열{i + 1}" for i, c in enumerate(rows[0])]
        out[str(n)] = [{h: (r[i].isoformat() if isinstance(r[i], (datetime.datetime, datetime.date)) else r[i]) for i, h in enumerate(head) if i < len(r)} for r in rows[1:]]
    return next(iter(out.values())) if len(out) == 1 else out


# ── 자료 ──
def load_data(p):
    e = ext_of(p)
    if e in ("json", "har", "canvas"):
        return json.loads(read_text(p))
    if e in ("jsonl", "ndjson"):
        return [json.loads(l) for l in read_text(p).split("\n") if l.strip()]
    if e in ("yaml", "yml"):
        import yaml
        d = list(yaml.safe_load_all(read_text(p)))
        return d[0] if len(d) == 1 else d
    if e == "toml":
        import tomllib
        return tomllib.loads(read_text(p))
    if e == "plist":
        import plistlib
        return plistlib.loads(Path(p).read_bytes())
    if e == "xml":
        from lxml import etree
        r = etree.fromstring(Path(p).read_bytes(), etree.XMLParser(resolve_entities=False, no_network=True, remove_comments=True, remove_pis=True))
        return {etree.QName(r).localname: from_xml(r)}
    if e == "vcf":
        return vcards(read_text(p))
    if e == "ics":
        return events(read_text(p))
    raise Fail("읽을 수 없는 자료입니다.")


def from_xml(x):
    from lxml import etree
    d = {"@" + etree.QName(k).localname: v for k, v in x.attrib.items()}
    for c in x:
        k, v = etree.QName(c).localname, from_xml(c)
        if k in d:
            d[k] = d[k] if isinstance(d[k], list) else [d[k]]
            d[k].append(v)
        else:
            d[k] = v
    t = (x.text or "").strip()
    if not d:
        return t
    if t:
        d["#text"] = t
    return d


def lines_unfolded(s):
    return re.sub(r"\n[ \t]", "", s).split("\n")


def unq(v, params):
    if "QUOTED-PRINTABLE" in params.upper():
        import quopri
        m = re.search(r"CHARSET=([\w-]+)", params, re.I)
        v = quopri.decodestring(v.encode()).decode(m.group(1) if m else "utf-8", "replace")
    return re.sub(r"\\([,;\\])", r"\1", v.replace("\\n", "\n").replace("\\N", "\n")).strip("; ")


def vcards(s):
    s = re.sub(r"=\n(?=[=\w])", "", s)
    out, cur = [], None
    names = {"FN": "이름", "N": "성;이름", "TEL": "전화", "EMAIL": "이메일", "ORG": "회사", "TITLE": "직책", "ADR": "주소", "BDAY": "생일", "URL": "홈페이지", "NOTE": "메모"}
    for l in lines_unfolded(s):
        if l.upper().startswith("BEGIN:VCARD"):
            cur = {}
        elif l.upper().startswith("END:VCARD") and cur is not None:
            n = cur.pop("성;이름", "")
            cur.setdefault("이름", "".join(n.split(";")[:2]))
            out.append(cur)
            cur = None
        elif cur is not None and ":" in l:
            k, v = l.split(":", 1)
            key = names.get(k.split(";")[0].split(".")[-1].upper())
            if key:
                v = unq(v, k)
                if key == "주소":
                    v = " ".join(x for x in v.split(";") if x)
                n, b = 2, key
                while key in cur and key != "이름":
                    key, n = f"{b}{n}", n + 1
                cur[key] = v
    return out


def events(s):
    out, cur = [], None
    names = {"SUMMARY": "제목", "DTSTART": "시작", "DTEND": "끝", "LOCATION": "장소", "DESCRIPTION": "내용", "RRULE": "반복"}
    for l in lines_unfolded(s):
        if l == "BEGIN:VEVENT":
            cur = dict.fromkeys(names.values(), "")
        elif l == "END:VEVENT" and cur is not None:
            out.append(cur)
            cur = None
        elif cur is not None and ":" in l:
            k, v = l.split(":", 1)
            key = names.get(k.split(";")[0])
            if key:
                m = re.fullmatch(r"(\d{4})(\d\d)(\d\d)(?:T(\d\d)(\d\d)(\d\d)(Z?))?", v)
                if m and key in ("시작", "끝"):
                    v = "-".join(m.group(1, 2, 3)) + (" " + ":".join(m.group(4, 5)) + (" UTC" if m.group(7) else "") if m.group(4) else "")
                cur[key] = unq(v, k)
    return out


def flatten(d, pre=""):
    if not isinstance(d, dict):
        return {pre or "값": d}
    o = {}
    for k, v in d.items():
        k = f"{pre}.{k}" if pre else str(k)
        if isinstance(v, dict):
            o.update(flatten(v, k))
        else:
            o[k] = json.dumps(v, ensure_ascii=False, default=str) if isinstance(v, (list, tuple)) else v
    return o


def to_rows(d):
    while isinstance(d, dict) and len(d) == 1 and isinstance(next(iter(d.values())), (dict, list)):
        d = next(iter(d.values()))
    if isinstance(d, dict):
        big = [v for v in d.values() if isinstance(v, list) and v and isinstance(v[0], dict)]
        d = big[0] if len(big) == 1 else [d]
    l = [flatten(x) for x in d]
    head = list(dict.fromkeys(k for x in l for k in x))
    return [head] + [[x.get(h) for h in head] for x in l]


def toml_val(v):
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (datetime.datetime, datetime.date, datetime.time)):
        return v.isoformat()
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(toml_val(x) for x in v if x is not None) + "]"
    if isinstance(v, dict):
        return "{" + ", ".join(f"{toml_key(k)} = {toml_val(x)}" for k, x in v.items() if x is not None) + "}"
    return json.dumps(str(v), ensure_ascii=False)


def toml_key(k):
    return k if re.fullmatch(r"[A-Za-z0-9_-]+", k) else json.dumps(k, ensure_ascii=False)


def toml(d, path=()):
    s = "".join(f"{toml_key(str(k))} = {toml_val(v)}\n" for k, v in d.items() if v is not None and not isinstance(v, dict) and not (isinstance(v, list) and v and all(isinstance(x, dict) for x in v)))
    for k, v in d.items():
        q = path + (toml_key(str(k)),)
        if isinstance(v, dict):
            s += f"\n[{'.'.join(q)}]\n" + toml(v, q)
        elif isinstance(v, list) and v and all(isinstance(x, dict) for x in v):
            s += "".join(f"\n[[{'.'.join(q)}]]\n" + toml(x, q) for x in v)
    return s


def to_xml(tag, v):
    from lxml import etree
    n = re.sub(r"[^\w.-]", "_", str(tag)) or "_"
    x = etree.Element(n if re.match(r"[^\W\d]", n) else "_" + n)
    clean = lambda t: re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", t)
    if isinstance(v, dict):
        for k, c in v.items():
            if str(k).startswith("@") and not isinstance(c, (dict, list)):
                x.set(re.sub(r"[^\w.-]", "_", str(k)[1:]), clean(str(c)))
            elif k == "#text":
                x.text = clean(str(c))
            else:
                for i in c if isinstance(c, list) else [c]:
                    x.append(to_xml(k, i))
    elif isinstance(v, list):
        for i in v:
            x.append(to_xml("item", i))
    elif v is not None:
        x.text = clean(str(v).lower() if isinstance(v, bool) else str(v))
    return x


def write_data(d, dst, ext):
    dump = lambda x, **k: json.dumps(x, ensure_ascii=False, default=lambda o: o.isoformat() if hasattr(o, "isoformat") else o.hex() if isinstance(o, bytes) else str(o), **k)
    if ext == "json":
        write_text(dst, dump(d, indent=2) + "\n")
    elif ext == "jsonl":
        write_text(dst, "".join(dump(x) + "\n" for x in (d if isinstance(d, list) else [d])))
    elif ext == "yaml":
        import yaml
        write_text(dst, yaml.safe_dump(json.loads(dump(d)), allow_unicode=True, sort_keys=False))
    elif ext == "toml":
        write_text(dst, toml(d if isinstance(d, dict) else {"item": d}).lstrip())
    elif ext == "xml":
        from lxml import etree
        root = to_xml(*next(iter(d.items()))) if isinstance(d, dict) and len(d) == 1 and isinstance(next(iter(d.values())), dict) else to_xml("root", d)
        Path(dst).write_bytes(etree.tostring(root, encoding="UTF-8", xml_declaration=True, pretty_print=True))
    elif ext == "txt":
        write_text(dst, dump(d, indent=2), True)
    else:
        return save_sheets([("Sheet1", to_rows(d))], dst, ext)


# ── 자막 ──
def tc(s):
    m = re.fullmatch(r"\s*(?:(\d+):)?(\d+):(\d+)(?:[.,](\d+))?\s*", s)
    if not m:
        return 0
    return int(m[1] or 0) * 3600 + int(m[2]) * 60 + int(m[3]) + (float("0." + m[4]) if m[4] else 0)


def stamp(t, sep=",", digits=3, hours=True):
    n = int(round(t * 10 ** digits))
    s, f = divmod(n, 10 ** digits)
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return (f"{h:02d}:{m:02d}" if hours else f"{h * 60 + m:02d}") + f":{s:02d}{sep}{f:0{digits}d}"


def plain(s):
    return html.unescape(re.sub(r"<[^>]+>|\{\\[^}]*\}", "", re.sub(r"<br\s*/?>", "\n", s, flags=re.I))).replace("\xa0", " ").strip()


def load_subs(p):
    e, s = ext_of(p), read_text(p)
    c = []
    if e in ("srt", "vtt"):
        for m in re.finditer(r"((?:\d+:)?\d+:\d+[.,]\d+)[ \t]*-->[ \t]*((?:\d+:)?\d+:\d+[.,]\d+)[^\n]*\n(.*?)(?=\n[ \t]*\n|\Z)", s, re.S):
            c.append((tc(m[1]), tc(m[2]), plain(m[3])))
    elif e in ("smi", "sami"):
        l = [(int(m[1]) / 1000, plain(re.sub(r"\n", " ", m[2]))) for m in re.finditer(r"<SYNC\s+Start\s*=\s*\"?(\d+)\"?[^>]*>(.*?)(?=<SYNC|</BODY|\Z)", s, re.S | re.I)]
        for i, (t, x) in enumerate(l):
            if x:
                c.append((t, l[i + 1][0] if i + 1 < len(l) else t + 3, x))
    elif e in ("ass", "ssa"):
        fmt = None
        for l in s.split("\n"):
            if l.startswith("Format:") and "Text" in l:
                fmt = [x.strip() for x in l[7:].split(",")]
            elif l.startswith("Dialogue:") and fmt:
                v = dict(zip(fmt, l[9:].split(",", len(fmt) - 1)))
                c.append((tc(v["Start"]), tc(v["End"]), plain(v["Text"].replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " "))))
    elif e == "lrc":
        l = sorted((int(m[0]) * 60 + float(m[1]), x) for t in s.split("\n") for x in [re.sub(r"\[[^\]]*\]|<[\d:.]+>", "", t).strip()] for m in re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]", t))
        for i, (t, x) in enumerate(l):
            if x:
                c.append((t, l[i + 1][0] if i + 1 < len(l) else t + 4, x))
    elif e == "sub":
        fps = 23.976
        for a, b, x in re.findall(r"\{(\d+)\}\{(\d+)\}([^\n]*)", s):
            if a == b == "1" and re.fullmatch(r"[\d.]+", x.strip()):
                fps = float(x)
            else:
                c.append((int(a) / fps, int(b) / fps, plain(re.sub(r"\{[^}]*\}", "", x).replace("|", "\n"))))
    elif e in ("ttml", "dfxp"):
        from lxml import etree
        f = lambda v: float(v[:-1]) if v and v.endswith("s") else tc(v or "0:0")
        for x in etree.fromstring(Path(p).read_bytes(), etree.XMLParser(resolve_entities=False, no_network=True)).iter("{*}p"):
            t = "".join(("\n" if etree.QName(n).localname == "br" else n.text or "") + (n.tail or "" if n is not x else "") if isinstance(n.tag, str) else "" for n in x.iter())
            a = f(x.get("begin"))
            c.append((a, f(x.get("end")) if x.get("end") else a + f(x.get("dur") or "3s"), re.sub(r"[ \t]*\n[ \t]*", "\n", t).strip()))
    if not c:
        raise Fail("자막을 찾지 못했습니다.")
    return sorted(x for x in c if x[2])


def write_subs(c, dst, ext):
    esc = html.escape
    if ext == "srt":
        s = "".join(f"{i + 1}\n{stamp(a)} --> {stamp(b)}\n{t}\n\n" for i, (a, b, t) in enumerate(c))
    elif ext == "vtt":
        s = "WEBVTT\n\n" + "".join(f"{stamp(a, '.')} --> {stamp(b, '.')}\n{esc(t, False)}\n\n" for a, b, t in c)
    elif ext == "smi":
        s = "<SAMI>\n<HEAD>\n<STYLE TYPE=\"text/css\">\n<!--\nP { text-align:center; font-size:20pt; font-family:맑은 고딕; color:white; }\n.KRCC { Name:한국어; lang:ko-KR; SAMIType:CC; }\n-->\n</STYLE>\n</HEAD>\n<BODY>\n"
        for i, (a, b, t) in enumerate(c):
            s += f"<SYNC Start={int(a * 1000)}><P Class=KRCC>\n" + esc(t, False).replace("\n", "<br>") + "\n"
            if i + 1 == len(c) or c[i + 1][0] - b > 0.05:
                s += f"<SYNC Start={int(b * 1000)}><P Class=KRCC>&nbsp;\n"
        s += "</BODY>\n</SAMI>\n"
    elif ext == "ass":
        s = "[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, Italic, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\nStyle: Default,맑은 고딕,60,&H00FFFFFF,&H00000000,&H64000000,0,0,1,3,1,2,40,40,50,1\n\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        s += "".join(f"Dialogue: 0,{stamp(a, '.', 2)[1:]},{stamp(b, '.', 2)[1:]},Default,,0,0,0,,{t.replace(chr(10), chr(92) + 'N')}\n" for a, b, t in c)
    elif ext == "lrc":
        s = "".join(f"[{stamp(a, '.', 2, False)}]{t.replace(chr(10), ' ')}\n" for a, b, t in c)
    elif ext == "ttml":
        s = '<?xml version="1.0" encoding="UTF-8"?>\n<tt xmlns="http://www.w3.org/ns/ttml" xml:lang="ko"><body><div>\n' + "".join(f'<p begin="{stamp(a, ".")}" end="{stamp(b, ".")}">{esc(t).replace(chr(10), "<br/>")}</p>\n' for a, b, t in c) + "</div></body></tt>\n"
    elif ext == "txt":
        s = "\n".join(t for _, _, t in c) + "\n"
    else:
        raise Fail("지원하지 않는 자막 형식입니다.")
    write_text(dst, s, ext != "ttml" and ext != "vtt")


# ── 영상, 소리 ──
def probe(p):
    r = subprocess.run([tool("ffmpeg"), "-hide_banner", "-i", str(p)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=0x08000000 if WIN else 0).stderr.decode("utf-8", "replace")
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", r)
    v = re.search(r"Stream #[^\n]*Video: (\w+)[^\n]*", r)
    a = re.search(r"Stream #[^\n]*Audio: (\w+)", r)
    pic = v and "attached pic" in v[0]
    return {"dur": int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0, "v": None if not v or pic else v[1], "a": a and a[1], "sub": "Subtitle:" in r, "vline": v[0] if v else ""}


VIDEO = {"mp4", "mov", "mkv", "webm", "avi", "gif", "apng", "wmv", "m4v"}
AUDIO = {"mp3": ["libmp3lame"], "m4a": ["aac"], "aac": ["aac"], "wav": ["pcm_s16le"], "flac": ["flac"], "ogg": ["libvorbis"], "opus": ["libopus"], "wma": ["wmav2"], "aiff": ["pcm_s16be"], "ac3": ["ac3"], "m4r": ["aac"], "wv": ["wavpack"], "tta": ["tta"]}


def media(p, dst, ext, opt, small=False):
    i = probe(p)
    if not i["v"] and not i["a"]:
        raise Fail("영상이나 소리가 없는 파일이거나 손상되었습니다.")
    a = ["-i", str(p)]
    if ext in AUDIO:
        if not i["a"]:
            raise Fail("소리가 없는 영상입니다.")
        a += ["-map", "0:a:0", "-vn", "-c:a", *AUDIO[ext], "-map_metadata", "0"]
        if ext in ("mp3", "m4a", "aac", "opus", "wma", "ac3", "m4r", "ogg"):
            a += ["-b:a", {"high": "320k", "low": "96k"}.get(opt.get("q"), "192k") if ext != "opus" else {"high": "192k", "low": "64k"}.get(opt.get("q"), "128k")]
        if ext == "opus":
            a += ["-ar", "48000"]
        if ext == "m4r":
            a += ["-t", "40", "-f", "ipod"]
    elif not i["v"]:
        raise Fail("화면이 없는 소리 파일입니다.")
    else:
        size = int(opt.get("size") or (720 if small else 0))
        q = opt.get("q") or ("low" if small else "mid")
        fit = f"scale='if(gt(iw,ih),-2,min({size},iw))':'if(gt(iw,ih),min({size},ih),-2)'" if size else ""
        if ext in ("gif", "apng"):
            w = size or 480
            a += ["-filter_complex", f"[0:v]fps=12,scale='min({w},iw)':-2:flags=lanczos" + (",split[a][b];[a]palettegen[p];[b][p]paletteuse" if ext == "gif" else ""), "-an", "-loop" if ext == "gif" else "-plays", "0"]
        elif ext == "jpg":
            n = max(1, i["dur"])
            a += ["-vf", f"fps={min(1.0, 200 / n):.5f}", "-q:v", "2"]
        else:
            copyable = not size and not small and not opt.get("q") and i["v"] in ("h264", "hevc") and i["a"] in ("aac", "mp3", None) and ext in ("mp4", "mov", "mkv", "m4v")
            a += ["-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "0"]
            if copyable:
                a += ["-c", "copy"] + (["-tag:v", "hvc1"] if i["v"] == "hevc" and ext != "mkv" else [])
            elif ext == "webm":
                a += ["-c:v", "libvpx-vp9", "-crf", {"high": "24", "low": "38"}.get(q, "31"), "-b:v", "0", "-row-mt", "1", "-cpu-used", "4", "-c:a", "libopus", "-b:a", "128k"]
            elif ext == "wmv":
                a += ["-c:v", "wmv2", "-b:v", {"high": "8M", "low": "1500k"}.get(q, "4M"), "-c:a", "wmav2", "-b:a", "160k"]
            elif ext == "avi":
                a += ["-c:v", "mpeg4", "-q:v", {"high": "2", "low": "7"}.get(q, "4"), "-c:a", "libmp3lame", "-b:a", "192k"]
            else:
                a += ["-c:v", "libx264", "-preset", "veryfast", "-crf", {"high": "18", "low": "28"}.get(q, "22"), "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k" if q == "low" else "192k"]
            if not copyable:
                a += ["-vf", (fit + "," if fit else "") + "pad=ceil(iw/2)*2:ceil(ih/2)*2"]
            if ext in ("mp4", "mov", "m4v"):
                a += ["-movflags", "+faststart"]
    out = str(dst)
    made = None
    if ext == "jpg":
        made = Path(dst).with_suffix("")
        made.mkdir()
        out = str(made / (Path(dst).stem.replace("%", "%%") + "_%04d.jpg"))
    with tempfile.TemporaryFile() as err:
        pr = subprocess.Popen([tool("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-progress", "pipe:1", *a, out], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=err, creationflags=0x08000000 if WIN else 0)
        last = -1
        for l in pr.stdout:
            m = re.match(rb"out_time_us=(\d+)", l)
            if m and i["dur"]:
                k = min(99, int(int(m[1]) / 10000 / i["dur"]))
                if k != last:
                    last = k
                    say("P", k, f"{k}%")
        if pr.wait():
            err.seek(0)
            raise Fail("변환하지 못했습니다. " + (err.read().decode("utf-8", "replace").strip().splitlines() or [""])[-1][:200])
    if small and os.path.getsize(dst) >= os.path.getsize(p) * 0.97:
        raise Fail("이미 충분히 작은 파일입니다.")
    return [made] if made else [dst]


def embedded_subs(p, dst, ext):
    if not probe(p)["sub"]:
        raise Fail("영상 안에 자막이 없습니다.")
    q = tmp("a.srt")
    run("ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-i", p, "-map", "0:s:0", q)
    write_subs(load_subs(q), dst, ext)


# ── 압축 ──
def unpack(p, d, pw=""):
    try:
        run("7z", "x", "-y", "-p" + pw, "-o" + str(d), "--", p)
    except Fail as x:
        s = str(x)
        raise Fail("암호가 걸린 압축 파일입니다. [옵션]에 암호를 넣으세요." if "password" in s.lower() or "encrypted" in s.lower() else "압축을 풀지 못했습니다. 손상되었거나 지원하지 않는 파일입니다.")
    l = list(Path(d).iterdir())
    if len(l) == 1 and l[0].is_file() and l[0].suffix.lower() == ".tar":  # tar.gz는 두 겹이다
        run("7z", "x", "-y", "-o" + str(d), "--", l[0])
        l[0].unlink()


def pack(items, dst, ext, cwd):
    lst = tmp("l.txt")
    lst.write_text("\n".join(items), "utf-8")
    dst = Path(dst).resolve()
    if ext == "tar.gz":
        t = tmp(Path(dst).name[:-3])
        run("7z", "a", "-ttar", "-y", "-scsUTF-8", t, "@" + str(lst), cwd=cwd)
        run("7z", "a", "-tgzip", "-y", dst, t)
    else:
        run("7z", "a", "-t" + ext, "-y", "-scsUTF-8", *(["-mcu=on"] if ext == "zip" else []), dst, "@" + str(lst), cwd=cwd)


IMG = (".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp", ".avif", ".tif", ".tiff")


def comic(p, dst, ext):
    d = tmp()
    unpack(p, d)
    l = sorted((f for f in d.rglob("*") if f.suffix.lower() in IMG), key=lambda f: [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", str(f.relative_to(d)))])
    if not l:
        raise Fail("그림이 없는 만화책 파일입니다.")
    if ext == "cbz":
        return pack([str(f.relative_to(d)) for f in l], dst, "zip", d)
    images_pdf(l, dst)


def images_pdf(l, dst):
    from PIL import Image
    pages = []
    for f in l:
        q = f
        if f.suffix.lower() not in (".jpg", ".jpeg"):
            q = tmp("a.jpg")
            Image.open(f).convert("RGB").save(q, quality=92)
        with Image.open(q) as im:
            pages.append((q, im.size))
    d = tmp()
    s = ""
    for i, (q, (w, h)) in enumerate(pages):
        shutil.copyfile(q, d / f"{i}.jpg")
        s += f'#page(width: {w * .75}pt, height: {h * .75}pt, margin: 0pt, image("{i}.jpg", width: 100%, height: 100%))\n'
    (d / "a.typ").write_text(s, "utf-8")
    typst_out(d / "a.typ", dst)


def pages_out(d, dst, ext, op):
    """쪽마다 그린 그림 폴더를 하나로 묶는다."""
    from PIL import Image
    l = sorted(Path(d).iterdir())
    if op == "long":
        ims = [Image.open(f) for f in l]
        w = max(i.width for i in ims)
        k = min(1, 65000 / sum(i.height * w / i.width for i in ims))
        w = max(1, int(w * k))
        hs = [max(1, int(i.height * w / i.width)) for i in ims]
        o = Image.new("RGB", (w, sum(hs)), "white")
        y = 0
        for i, h in zip(ims, hs):
            o.paste(i.convert("RGB").resize((w, h), Image.LANCZOS), (0, y))
            y += h
        o.save(dst, quality=88)
    elif ext == "cbz":
        with zipfile.ZipFile(dst, "w") as z:
            for f in l:
                z.write(f, f.name)
    elif ext == "tiff":
        ims = [Image.open(f).convert("RGB") for f in l]
        ims[0].save(dst, save_all=True, append_images=ims[1:], compression="tiff_adobe_deflate", dpi=(200, 200))
    elif ext == "pptx":
        from pptx import Presentation
        from pptx.util import Inches
        b = Presentation()
        with Image.open(l[0]) as i:
            r = i.height / i.width
        b.slide_width = Inches(10 if r < 1 else 7.5)
        b.slide_height = int(b.slide_width * r)
        for f in l:
            with Image.open(f) as i:
                k = min(b.slide_width / i.width, b.slide_height / i.height)
                w, h = int(i.width * k), int(i.height * k)
            b.slides.add_slide(b.slide_layouts[6]).shapes.add_picture(str(f), (b.slide_width - w) // 2, (b.slide_height - h) // 2, w, h)
        b.save(dst)


def libre(p, dst, ext):
    """리브레오피스가 깔린 PC에서만 부른다."""
    d = tmp()
    exe = os.environ.get("ND_SOFFICE") or "soffice"
    subprocess.run([exe, "-env:UserInstallation=" + (d / "u").as_uri(), "--headless", "--norestore", "--convert-to", ext, "--outdir", str(d / "o"), str(p)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600, creationflags=0x08000000 if WIN else 0)
    l = list((d / "o").glob("*")) if (d / "o").exists() else []
    if not l:
        raise Fail("리브레오피스가 열지 못한 문서입니다.")
    shutil.copyfile(l[0], dst)


# ── 도면, 벡터 ──
def svg_out(svg, dst, ext):
    d = tmp()
    shutil.copyfile(svg, d / "a.svg")
    (d / "a.typ").write_text('#set page(width: auto, height: auto, margin: 0pt)\n#image("a.svg")\n', "utf-8")
    fmt = "pdf" if ext == "pdf" else "png"
    q = d / ("o." + fmt)
    typst_out(d / "a.typ", q, fmt, 200)
    if ext == "jpg":
        from PIL import Image
        im = Image.open(q).convert("RGBA")
        b = Image.new("RGB", im.size, "white")
        b.paste(im, mask=im.split()[3])
        b.save(dst, quality=93)
    else:
        shutil.copyfile(q, dst)


def cad(p, dst, ext):
    e = ext_of(p)
    p = Path(p)
    if e == "dwg":
        a = tmp("a.dwg")
        q = a.with_suffix(".dxf")
        shutil.copyfile(p, a)
        try:
            run("dwg2dxf", "-y", "-o", "a.dxf", "a.dwg", cwd=a.parent, ok=range(-1 << 32, 1 << 32))
        except OSError:
            raise Fail("도면 부품을 켜지 못했습니다.")
        if not Path(q).exists() or Path(q).stat().st_size < 200:
            raise Fail("읽을 수 없는 DWG입니다. 새 버전 도면이면 2010 형식으로 저장해서 해 보세요.")
        if ext == "dxf":
            return shutil.copyfile(q, dst) and None
        p = q
    if ext == "dwg":
        import ezdxf
        from ezdxf import recover
        a = tmp("a.dxf")
        o = a.with_name("o.dwg")
        doc, _ = recover.readfile(str(p))
        doc.saveas(a)
        run("dxf2dwg", "-y", "-o", "o.dwg", "a.dxf", cwd=a.parent, ok=range(-1 << 32, 1 << 32))
        if not o.exists() or o.stat().st_size < 200:
            raise Fail("DWG로 저장하지 못했습니다.")
        return shutil.copyfile(o, dst) and None
    from ezdxf import recover
    from ezdxf.addons.drawing import Frontend, RenderContext, layout, svg, config
    doc, _ = recover.readfile(str(p))
    for st in doc.styles:  # 한글이 네모로 나오지 않게
        if not str(st.dxf.font).lower().endswith((".ttf", ".ttc", ".otf")) or st.dxf.get("bigfont"):
            st.dxf.font = "malgun.ttf" if WIN else "NanumGothic.ttf"
            st.dxf.bigfont = ""
    b = svg.SVGBackend()
    Frontend(RenderContext(doc), b, config=config.Configuration(background_policy=config.BackgroundPolicy.WHITE, color_policy=config.ColorPolicy.COLOR)).draw_layout(doc.modelspace(), finalize=True)
    s = b.get_string(layout.Page(0, 0, layout.Units.mm, layout.Margins.all(5), max_width=841, max_height=841))
    if ext == "svg":
        return Path(dst).write_text(s, "utf-8")
    q = tmp("a.svg")
    q.write_text(s, "utf-8")
    svg_out(q, dst, ext)


# ── 3D ──
def model(p, dst, ext):
    if WIN:
        import ctypes
        os.add_dll_directory(str(BIN))
        L = ctypes.CDLL(str(BIN / "assimp.dll"))
        L.aiImportFile.restype = ctypes.c_void_p
        L.aiGetErrorString.restype = ctypes.c_char_p
        L.aiExportScene.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint]
        d = tmp()
        for f in Path(p).parent.iterdir():  # 재질, 그림이 따로 있는 형식
            if f.is_file() and f.suffix.lower() in (".mtl", ".bin", ".png", ".jpg", ".jpeg") and f.stat().st_size < 1 << 27:
                shutil.copyfile(f, d / f.name)
        a = d / ("in" + Path(p).suffix.lower())
        shutil.copyfile(p, a)
        s = L.aiImportFile(str(a).encode("utf-8"), 0x8 | 0x2)  # 삼각형으로, 겹친 점 합치기
        if not s:
            raise Fail("읽을 수 없는 3D 파일입니다.")
        want = "ply" if ext in ("png", "jpg") else ext
        o = d / "o" / ("a." + want)
        o.parent.mkdir()
        r = L.aiExportScene(s, {"glb": b"glb2", "gltf": b"gltf2", "stl": b"stlb", "obj": b"obj", "ply": b"plyb", "3mf": b"3mf", "fbx": b"fbx"}[want], str(o).encode("utf-8"), 0)
        if r or not o.exists():
            raise Fail("3D 파일을 저장하지 못했습니다.")
    else:
        import trimesh
        d = tmp()
        o = d / ("a." + ("ply" if ext in ("png", "jpg") else ext))
        trimesh.load(p, force="mesh").export(o)
    if ext in ("png", "jpg"):
        return draw3d(o, dst)
    rest = [f for f in o.parent.iterdir() if f != o]
    shutil.copyfile(o, dst)
    if rest and ext in ("obj", "gltf"):  # 딸린 파일은 폴더째 준다
        os.remove(dst)
        q = Path(dst).with_suffix("")
        shutil.copytree(o.parent, q, copy_function=shutil.copyfile)
        return [q]


def draw3d(p, dst):
    import numpy as np
    import trimesh
    from PIL import Image, ImageDraw
    m = trimesh.load(p, force="mesh")
    if not len(m.faces):
        raise Fail("면이 없는 3D 파일입니다.")
    v = np.asarray(m.vertices, float)
    v = (v - (v.max(0) + v.min(0)) / 2) / max(np.ptp(v, axis=0).max(), 1e-9)
    a, b = math.radians(35), math.radians(25)
    r = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]]) @ np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    v = v @ r.T
    f = np.asarray(m.faces)
    if len(f) > 300000:
        f = f[:: len(f) // 300000 + 1]
    t = v[f]
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    n *= np.where(n[:, 2:3] < 0, -1, 1)
    li = np.clip(0.3 + 0.7 * (n @ np.array([0.3, 0.6, 0.74])), 0, 1)
    S = 2400
    xy = t[:, :, :2] * [1, -1] * S * 0.62 + S / 2
    im = Image.new("RGB", (S, S), "white")
    g = ImageDraw.Draw(im)
    for i in np.argsort(t[:, :, 2].mean(1)):
        c = tuple(int(x * li[i]) for x in (150, 180, 225))
        g.polygon([tuple(q) for q in xy[i]], fill=c, outline=c)
    im.resize((1200, 1200), Image.LANCZOS).save(dst, quality=93)


# ── 글꼴 ──
def font(p, dst, ext):
    from fontTools.ttLib import TTCollection, TTFont
    raw = Path(p).read_bytes()
    if ext_of(p) == "eot":
        n = struct.unpack("<I", raw[4:8])[0]
        fl = struct.unpack("<I", raw[12:16])[0]
        if fl & 0x4:
            raise Fail("압축된 EOT는 지원하지 않습니다.")
        raw = raw[-n:]
        if fl & 0x10000000:
            raw = bytes(x ^ 0x50 for x in raw)
    fs = TTCollection(io.BytesIO(raw)).fonts if raw[:4] == b"ttcf" else [TTFont(io.BytesIO(raw))]
    made = []
    for i, f in enumerate(fs):
        q = Path(dst) if len(fs) == 1 else Path(dst).with_name(f"{Path(dst).stem}_{i + 1}{Path(dst).suffix}")
        f.flavor = None
        if ext == "ttf" and "glyf" not in f:
            to_ttf(f)
        if ext == "otf" and "glyf" in f:
            raise Fail("TTF 계열 글꼴은 OTF로 바꿀 수 없습니다.")
        if ext in ("woff", "woff2"):
            f.flavor = ext
        if ext == "eot":
            b = io.BytesIO()
            f.save(b)
            q.write_bytes(eot(b.getvalue(), f))
        else:
            f.save(q)
        made.append(q)
    return made


def to_ttf(f):
    from fontTools.pens.cu2quPen import Cu2QuPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import newTable
    gs, order = f.getGlyphSet(), f.getGlyphOrder()
    g = {}
    for n in order:
        pen = TTGlyphPen(gs)
        gs[n].draw(Cu2QuPen(pen, f["head"].unitsPerEm / 1000, reverse_direction=True))
        g[n] = pen.glyph()
    f["loca"] = newTable("loca")
    f["glyf"] = t = newTable("glyf")
    t.glyphOrder, t.glyphs = order, g
    for n in order:
        g[n].recalcBounds(t)
        if hasattr(g[n], "xMin"):
            f["hmtx"][n] = (f["hmtx"][n][0], g[n].xMin)
    for k in ("CFF ", "CFF2", "VORG"):
        if k in f:
            del f[k]
    m = f["maxp"]
    m.tableVersion = 0x00010000
    for k, v in dict(maxZones=1, maxTwilightPoints=0, maxStorage=0, maxFunctionDefs=0, maxInstructionDefs=0, maxStackElements=0, maxSizeOfInstructions=0, maxPoints=0, maxContours=0, maxCompositePoints=0, maxCompositeContours=0, maxComponentElements=0, maxComponentDepth=0).items():
        setattr(m, k, v)
    p = f["post"]
    p.formatType = 2.0
    p.extraNames, p.mapping = [], {}
    f.sfntVersion = "\000\001\000\000"


def eot(b, f):
    o, h = f["OS/2"], f["head"]
    nm = lambda i: str(f["name"].getDebugName(i) or "").encode("utf-16-le")
    names = b"".join(struct.pack("<H", 0) + struct.pack("<H", len(x)) + x for x in map(nm, (1, 2, 5, 4))) + struct.pack("<HH", 0, 0)
    pan = bytes(getattr(o.panose, k) for k in ("bFamilyType", "bSerifStyle", "bWeight", "bProportion", "bContrast", "bStrokeVariation", "bArmStyle", "bLetterForm", "bMidline", "bXHeight"))
    s = struct.pack("<III", len(b), 0x00020001, 0) + pan + struct.pack("<BBIHH", 1, o.fsSelection & 1, o.usWeightClass, o.fsType, 0x504C)
    s += struct.pack("<IIII", o.ulUnicodeRange1, o.ulUnicodeRange2, o.ulUnicodeRange3, o.ulUnicodeRange4) + struct.pack("<II", getattr(o, "ulCodePageRange1", 0), getattr(o, "ulCodePageRange2", 0)) + struct.pack("<I", struct.unpack(">I", b[next(struct.unpack(">I", b[12 + 16 * i + 8:12 + 16 * i + 12])[0] for i in range(struct.unpack(">H", b[4:6])[0]) if b[12 + 16 * i:16 + 16 * i] == b"head") + 8:][:4])[0]) + bytes(16)
    s += names
    return struct.pack("<I", len(s) + 4 + len(b)) + s + b


# ── 지도 자료: (속성, geojson 모양) 목록으로 읽고 쓴다 ──
def load_geo(p):
    e = ext_of(p)
    if e in ("geojson", "json"):
        d = json.loads(read_text(p))
        l = d["features"] if d.get("type") == "FeatureCollection" else [d if d.get("type") == "Feature" else {"properties": {}, "geometry": d}]
        return [(f.get("properties") or {}, f["geometry"]) for f in l if f.get("geometry")]
    if e in ("kml", "kmz"):
        b = Path(p).read_bytes()
        if e == "kmz":
            z = zipfile.ZipFile(p)
            b = z.read(next(n for n in z.namelist() if n.lower().endswith(".kml")))
        return kml_in(b)
    if e == "gpx":
        from lxml import etree
        r = etree.fromstring(Path(p).read_bytes(), etree.XMLParser(resolve_entities=False, no_network=True))
        xy = lambda x: [float(x.get("lon")), float(x.get("lat"))] + [float(t) for t in [x.findtext("{*}ele")] if t]
        pr = lambda x: {k: v for k in ("name", "desc", "time") for v in [x.findtext("{*}" + k)] if v}
        out = [(pr(w), {"type": "Point", "coordinates": xy(w)}) for w in r.findall("{*}wpt")]
        out += [(pr(t), {"type": "LineString", "coordinates": [xy(x) for x in t.findall("{*}rtept")]}) for t in r.findall("{*}rte")]
        for t in r.findall("{*}trk"):
            s = [[xy(x) for x in g.findall("{*}trkpt")] for g in t.findall("{*}trkseg")]
            s = [x for x in s if len(x) > 1]
            if s:
                out.append((pr(t), {"type": "LineString", "coordinates": s[0]} if len(s) == 1 else {"type": "MultiLineString", "coordinates": s}))
        return out
    if e == "shp":
        import shapefile
        base = Path(p).with_suffix("")
        cpg = base.with_suffix(".cpg")
        enc = cpg.read_text("ascii", "ignore").strip() if cpg.exists() else ""
        enc = {"": None, "949": "cp949", "euc-kr": "cp949", "utf-8": "utf-8", "utf8": "utf-8", "65001": "utf-8"}.get(enc.lower(), enc)
        tr = None
        if base.with_suffix(".prj").exists():
            from pyproj import CRS, Transformer
            c = CRS.from_wkt(base.with_suffix(".prj").read_text("utf-8", "ignore"))
            if not c.equals(CRS.from_epsg(4326)):
                tr = Transformer.from_crs(c, 4326, always_xy=True)
        for n in [enc] if enc else ["utf-8", "cp949"]:
            try:
                with shapefile.Reader(str(p), encoding=n) as r:
                    out = [(s.record.as_dict(), s.shape.__geo_interface__) for s in r.iterShapeRecords() if s.shape.shapeType]
                break
            except (UnicodeDecodeError, shapefile.ShapefileException):
                out = None
        if out is None:
            raise Fail("읽을 수 없는 SHP입니다. dbf, shx 파일이 같은 폴더에 있어야 합니다.")
        mv = lambda c: [mv(x) for x in c] if c and isinstance(c[0], (list, tuple)) else (list(tr.transform(c[0], c[1])) if tr else list(c[:2]))
        fix = lambda v: v.isoformat() if hasattr(v, "isoformat") else v
        out = [({k: fix(v) for k, v in a.items()}, {"type": g["type"], "coordinates": mv(g["coordinates"])}) for a, g in out]
        if not tr and any(abs(x) > 181 for _, g in out[:1] for x in first_xy(g["coordinates"])):
            raise Fail("좌표계 정보(prj 파일)가 없어 위치를 알 수 없습니다.")
        return out
    if e in ("csv", "xlsx"):
        rows = load_sheets(p)[0][1]
        head = [cell(c).strip() for c in rows[0]]
        low = [h.lower() for h in head]
        find = lambda *n: next((low.index(x) for x in n if x in low), None)
        x, y = find("lon", "lng", "longitude", "long", "경도", "x"), find("lat", "latitude", "위도", "y")
        if x is None or y is None:
            raise Fail("위도, 경도 열이 있어야 합니다.")
        out = []
        for r in rows[1:]:
            try:
                out.append(({h: cell(v) for i, (h, v) in enumerate(zip(head, r)) if i not in (x, y)}, {"type": "Point", "coordinates": [float(r[x]), float(r[y])]}))
            except (TypeError, ValueError):
                pass
        return out
    raise Fail("읽을 수 없는 지도 자료입니다.")


def first_xy(c):
    while c and isinstance(c[0], (list, tuple)):
        c = c[0]
    return c[:2]


def kml_in(b):
    from lxml import etree
    r = etree.fromstring(b, etree.XMLParser(resolve_entities=False, no_network=True, recover=True))
    pts = lambda s: [[float(v) for v in x.split(",")[:3] if v] for x in (s or "").split()]
    ring = lambda x: pts(x.findtext(".//{*}coordinates"))

    def geo(x):
        n = etree.QName(x).localname
        if n == "Point":
            return {"type": "Point", "coordinates": ring(x)[0]}
        if n in ("LineString", "LinearRing"):
            return {"type": "LineString", "coordinates": ring(x)}
        if n == "Polygon":
            return {"type": "Polygon", "coordinates": [ring(x.find("{*}outerBoundaryIs"))] + [ring(i) for i in x.findall("{*}innerBoundaryIs")]}
        if n == "MultiGeometry":
            l = [g for g in map(geo, (c for c in x if isinstance(c.tag, str))) if g]
            k = {g["type"] for g in l}
            return {"type": "Multi" + k.pop(), "coordinates": [g["coordinates"] for g in l]} if len(k) == 1 and "Multi" not in next(iter(k)) else {"type": "GeometryCollection", "geometries": l}

    out = []
    for m in r.iter("{*}Placemark"):
        a = {k: v.strip() for k, t in (("name", "name"), ("desc", "description")) for v in [m.findtext("{*}" + t)] if v}
        a.update({d.get("name"): (d.findtext("{*}value") or "") for d in m.iter("{*}Data")})
        a.update({d.get("name"): (d.text or "") for d in m.iter("{*}SimpleData")})
        g = next((g for g in (geo(c) for c in m if isinstance(c.tag, str)) if g), None)
        if g:
            out.append((a, g))
    return out


def parts(g):
    t = g["type"]
    if t == "GeometryCollection":
        return [y for x in g["geometries"] for y in parts(x)]
    if t.startswith("Multi"):
        return [(t[5:], c) for c in g["coordinates"]]
    return [(t, g["coordinates"])]


def write_geo(l, dst, ext):
    if not l:
        raise Fail("지도에 표시할 자료가 없습니다.")
    name = lambda a: str(next((a[k] for k in a if str(k).lower() in ("name", "이름", "title", "명칭")), ""))
    esc = lambda s: html.escape(str(s))
    if ext == "geojson":
        write_text(dst, json.dumps({"type": "FeatureCollection", "features": [{"type": "Feature", "properties": a, "geometry": g} for a, g in l]}, ensure_ascii=False, default=str))
    elif ext in ("kml", "kmz"):
        cs = lambda c: " ".join(",".join(map(repr, x)) for x in c)

        def one(t, c):
            if t == "Point":
                return f"<Point><coordinates>{cs([c])}</coordinates></Point>"
            if t == "LineString":
                return f"<LineString><coordinates>{cs(c)}</coordinates></LineString>"
            return "<Polygon>" + "".join(f"<{k}><LinearRing><coordinates>{cs(r)}</coordinates></LinearRing></{k}>" for i, r in enumerate(c) for k in ["innerBoundaryIs" if i else "outerBoundaryIs"]) + "</Polygon>"

        s = '<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2"><Document>\n'
        for a, g in l:
            q = [one(*x) for x in parts(g)]
            s += f"<Placemark><name>{esc(name(a))}</name><ExtendedData>" + "".join(f'<Data name="{esc(k)}"><value>{esc("" if v is None else v)}</value></Data>' for k, v in a.items()) + "</ExtendedData>" + (q[0] if len(q) == 1 else "<MultiGeometry>" + "".join(q) + "</MultiGeometry>") + "</Placemark>\n"
        s += "</Document></kml>\n"
        if ext == "kml":
            write_text(dst, s)
        else:
            with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("doc.kml", s)
    elif ext == "gpx":
        s = '<?xml version="1.0" encoding="UTF-8"?>\n<gpx version="1.1" creator="NDViewer" xmlns="http://www.topografix.com/GPX/1/1">\n'
        pt = lambda k, c, x="": f'<{k} lat="{c[1]}" lon="{c[0]}">' + (f"<ele>{c[2]}</ele>" if len(c) > 2 else "") + x + f"</{k}>"
        w = t = ""
        for a, g in l:
            n = f"<name>{esc(name(a))}</name>"
            for k, c in parts(g):
                if k == "Point":
                    w += pt("wpt", c, n) + "\n"
                else:
                    t += f"<trk>{n}" + "".join("<trkseg>" + "".join(pt("trkpt", x) for x in r) + "</trkseg>" for r in ([c] if k == "LineString" else c)) + "</trk>\n"
        write_text(dst, s + w + t + "</gpx>\n")
    elif ext == "shp":
        import shapefile
        groups = {}
        for a, g in l:
            k = {"Point": "Point", "LineString": "LineString", "Polygon": "Polygon"}[parts(g)[0][0]]
            groups.setdefault(k, []).append((a, g))
        d = Path(dst).with_suffix("")
        d.mkdir()
        for k, v in groups.items():
            f = d / (d.name if len(groups) == 1 else d.name + {"Point": "_점", "LineString": "_선", "Polygon": "_면"}[k])
            keys, used = {}, set()
            for a, _ in v:
                for x in a:
                    if x not in keys:
                        s = str(x).encode("utf-8")[:10].decode("utf-8", "ignore")
                        i = 1
                        while s in used:
                            i += 1
                            s = str(x).encode("utf-8")[:8].decode("utf-8", "ignore") + str(i)
                        used.add(s)
                        keys[x] = s
            with shapefile.Writer(str(f), encoding="utf-8") as w:
                for s in keys.values() or ["name"]:
                    w.field(s, "C", 254)
                for a, g in v:
                    ps = [c for t, c in parts(g) if t == k]
                    for c in ps if k == "Point" else [ps]:
                        if k == "Point":
                            w.point(c[0], c[1])
                        elif k == "LineString":
                            w.line([[x[:2] for x in r] for r in c])
                        else:
                            w.shape({"type": "MultiPolygon", "coordinates": [[[x[:2] for x in r] for r in poly] for poly in c]})
                        w.record(*[str(a.get(x, "") if a.get(x) is not None else "").encode("utf-8")[:254].decode("utf-8", "ignore") for x in keys] or [""])
            f.with_suffix(".prj").write_text('GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]')
            f.with_suffix(".cpg").write_text("UTF-8")
        return [d]
    else:
        keys = list(dict.fromkeys(k for a, _ in l for k in a))
        rows = [keys + ["경도", "위도", "종류"]] + [[a.get(k) for k in keys] + list(first_xy(g["coordinates"] if "coordinates" in g else parts(g)[0][1])) + [g["type"]] for a, g in l]
        return save_sheets([("지도 자료", rows)], dst, ext)


# ── 메일 ──
def mail(p, dst, ext):
    att = []
    if ext_of(p) == "msg":
        from oxmsg import Message
        m = Message.load(str(p))
        h = m.message_headers or {}
        head = [("제목", m.subject), ("보낸 사람", m.sender), ("받는 사람", ", ".join(f"{r.name} <{r.email_address}>" for r in m.recipients)), ("날짜", m.sent_date)]
        body = m.html_body or "<pre>" + html.escape(m.body or "") + "</pre>"
        att = [(a.file_name or "첨부", a.file_bytes) for a in m.attachments if a.file_bytes]
    else:
        import email
        from email import policy
        m = email.message_from_bytes(Path(p).read_bytes(), policy=policy.default)
        head = [("제목", m["subject"]), ("보낸 사람", m["from"]), ("받는 사람", m["to"]), ("날짜", m["date"])]
        b = m.get_body(("html", "plain"))
        t = b.get_content() if b else ""
        body = t if b is not None and b.get_content_subtype() == "html" else "<pre>" + html.escape(t) + "</pre>"
        att = [(a.get_filename() or f"첨부{i + 1}", a.get_payload(decode=True) or b"") for i, a in enumerate(m.iter_attachments())]
    if ext == "zip":
        if not att:
            raise Fail("첨부 파일이 없는 메일입니다.")
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as z:
            for i, (n, b) in enumerate(att):
                z.writestr(re.sub(r'[\\/:*?"<>|]', "_", n) if n not in [x[0] for x in att[:i]] else f"{i}_{n}", b)
        return
    s = "<!doctype html><meta charset=utf-8><title>" + html.escape(str(head[0][1] or "")) + "</title>" + "".join(f"<p><b>{k}</b> {html.escape(str(v or ''))}</p>" for k, v in head + [("첨부", ", ".join(a[0] for a in att))] if v) + "<hr>" + re.sub(r"(?is)<(script|iframe|object)\b.*?</\1>|<meta[^>]*charset[^>]*>|<img[^>]+src=[\"']?(?:https?|cid):[^>]*>", "", body if isinstance(body, str) else decode(body))
    q = tmp("a.html")
    write_text(q, s)
    shutil.copyfile(q, dst) if ext == "html" else doc_convert(q, dst, ext)


# ── 갈래 나누기 ──
SHEET = {"xlsx", "xlsm", "xltx", "xltm", "xls", "xlt", "xlsb", "ods", "csv", "tsv"}
DATA = {"json", "jsonl", "ndjson", "yaml", "yml", "toml", "xml", "plist", "har", "vcf", "ics"}
SUBS = {"srt", "vtt", "smi", "sami", "ass", "ssa", "lrc", "sub", "ttml", "dfxp"}
GEO = {"geojson", "kml", "kmz", "gpx", "shp"}
MODEL = {"stl", "obj", "glb", "gltf", "3mf", "ply", "fbx", "3ds", "dae", "off"}
FONT = {"ttf", "otf", "woff", "woff2", "eot", "ttc", "otc"}
ARCH = {"zip", "7z", "rar", "tar", "gz", "tgz", "bz2", "xz", "zst", "tar.gz", "tar.bz2", "tar.xz", "tar.zst", "iso", "cab", "lzh", "lha", "arj", "z", "wim", "rpm", "deb", "msi", "alz", "egg", "jar", "apk", "dmg"}
MEDIA = set("mp4 m4v mov mkv webm avi wmv flv mpg mpeg ts m2ts mts 3gp 3g2 ogv vob mod dv mxf rm rmvb asf divx f4v insv mp3 m4a m4b aac wav flac ogg oga opus wma aiff aif ac3 amr au caf weba mka mp2 voc wv tta w64 eac3 ape mpc tak dsf dff dts spx m4r gif apng".split())


def convert(p, dst, ext, op, opt):
    """만든 파일 목록을 돌려준다. 없으면 dst 하나."""
    e = ext_of(p)
    if op in ("pages", "long"):
        return pages_out(p, dst, ext, op)
    if op == "libre":
        return libre(p, dst, ext)
    if op == "small":
        return pdf_small(p, dst, opt) if e == "pdf" else media(p, dst, ext, opt, True)
    if op == "extract":
        d = Path(dst)
        t = tmp()
        unpack(p, t, opt.get("pw", ""))
        l = list(t.iterdir())
        shutil.move(l[0] if len(l) == 1 and l[0].is_dir() else t, d)
        return [d]
    if op == "geo" or e in GEO or ext in GEO:
        return write_geo(load_geo(p), dst, ext)
    if e in SHEET:
        return save_sheets(load_sheets(p), dst, ext)
    if e in DATA:
        return write_data(load_data(p), dst, ext)
    if e in SUBS:
        return write_subs(load_subs(p), dst, ext)
    if e in ("hwp", "hwpx"):
        return hwp_convert(p, dst, ext)
    if e == "pdf":
        return pdf_convert(p, dst, ext, opt)
    if e in ("eml", "msg"):
        return mail(p, dst, ext)
    if e in ("cbz", "cbr", "cb7", "cbt"):
        return comic(p, dst, ext)
    if e in ("dwg", "dxf"):
        return cad(p, dst, ext)
    if e == "svg":
        return svg_out(p, dst, ext)
    if e in MODEL:
        return model(p, dst, ext)
    if e in FONT:
        return font(p, dst, ext)
    if e in ARCH:
        t = tmp()
        unpack(p, t, opt.get("pw", ""))
        return pack([x.name for x in t.iterdir()], dst, ext, t)
    if e in MEDIA:
        return embedded_subs(p, dst, ext) if ext in ("srt", "vtt", "smi", "ass") else media(p, dst, ext, opt)
    return doc_convert(p, dst, ext)


def fresh(d, stem, ext):
    n, i = d / (stem + ext), 2
    while n.exists():
        n, i = d / f"{stem} ({i}){ext}", i + 1
    return n


def main():
    global tmp_root, now
    for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):  # 문서 속 인터넷 그림을 받으러 나가지 않게 막는다
        os.environ[k] = "http://127.0.0.1:9"
    job = json.loads(Path(sys.argv[1]).read_text("utf-8-sig"))
    files, ext, op, opt = job["files"], job["ext"], job.get("op") or "convert", job.get("opt") or {}
    with tempfile.TemporaryDirectory(prefix="ndv", dir=job.get("tmp") or None, ignore_cleanup_errors=True) as t:
        tmp_root = t
        os.environ["TMP"] = os.environ["TEMP"] = os.environ["TMPDIR"] = t
        if op == "zip":
            l = [Path(f) for f in files]
            d = Path(job.get("out") or l[0].parent)
            dst = fresh(d, l[0].stem + (f" 외 {len(l) - 1}개" if len(l) > 1 else ""), "." + ext)
            try:
                s = tmp()
                for f in l:  # 같은 이름끼리 겹치지 않게 모은다
                    q = fresh(s, f.stem if f.is_file() else f.name, f.suffix if f.is_file() else "")
                    try:
                        os.link(f, q) if f.is_file() else shutil.copytree(f, q, copy_function=shutil.copyfile)
                    except OSError:
                        shutil.copyfile(f, q)
                pack([x.name for x in s.iterdir()], dst, ext, s)
                say("OK", dst)
            except Exception as x:
                say("ERR", x)
            return
        for now, f in enumerate(files):
            say("P", 0, Path(f).name)
            p = Path(f)
            d = Path((job.get("outs") or {}).get(str(now)) or job.get("out") or p.parent)
            stem = (job.get("names") or {}).get(str(now)) or (p.name[: -len(ext_of(p)) - 1] if ext_of(p) else p.name)
            dst = fresh(d, stem + ("_작게" if op == "small" else ""), "" if op == "extract" else "." + ext)
            if op != "extract" and ext in ("shp", "obj", "gltf", "jpg"):  # 폴더로 나올 수 있는 형식
                k = 2
                while dst.with_suffix("").exists():
                    dst = d / f"{stem} ({k}).{ext}"
                    k += 1
            before = set(os.listdir(d))
            say("MK", dst, *([dst.with_suffix("")] if op != "extract" and ext in ("shp", "obj", "gltf", "jpg") else []))
            try:
                made = convert(p, dst, ext, op, opt)
                made = made if isinstance(made, list) else [dst]
                if not all(Path(m).exists() for m in made):
                    raise Fail("결과 파일을 만들지 못했습니다.")
                say("OK", *made)
            except Exception as x:
                if dst.is_file():
                    dst.unlink()
                elif dst.name not in before and dst.is_dir():
                    shutil.rmtree(dst, True)
                w = str(x) if isinstance(x, Fail) else "이 폴더에는 저장할 수 없습니다." if isinstance(x, PermissionError) else "손상되었거나 지원하지 않는 파일입니다."
                say("ERR", w)
                if os.environ.get("ND_DEBUG"):
                    import traceback
                    traceback.print_exc()


if __name__ == "__main__":
    main()
