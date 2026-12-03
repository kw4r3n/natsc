"""Keep current Japanese-source settings strings usable in the English and Japanese UI."""
from pathlib import Path
import re
import unittest
import xml.etree.ElementTree as ET

DIRECTORY = Path(__file__).resolve().parents[1] / "build/mozkey/src/gui/config_dialog"
JAPANESE_RE = re.compile(r"[ぁ-んァ-ヶ一-龥]")
UNESCAPES = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", '"': '"', "'": "'", "?": "?"}


def _eval_platform_expr(expr):
    expr = re.sub(r"defined\s*\(\s*([A-Za-z_]\w*)\s*\)", r"\1", expr)
    expr = re.sub(r"defined\s+([A-Za-z_]\w*)", r"\1", expr)
    if not any(sym in expr for sym in ("_WIN32", "__APPLE__", "__linux__")):
        return None
    tokens = re.findall(r"&&|\|\||!|\(|\)|[A-Za-z_]\w*|0|1", expr)
    values = {"_WIN32": False, "__APPLE__": False, "__linux__": True, "0": False, "1": True}
    py = []
    for tok in tokens:
        if tok == "&&":
            py.append("and")
        elif tok == "||":
            py.append("or")
        elif tok == "!":
            py.append("not")
        elif tok in ("(", ")"):
            py.append(tok)
        elif tok in values:
            py.append(str(values[tok]))
        else:
            return None
    try:
        return bool(eval(" ".join(py), {"__builtins__": {}}, {}))
    except SyntaxError:
        return None


def _active_linux_cpp(text):
    out = []
    stack = []  # entries: (parent_active, branch_taken, current_active); None = unknown condition
    in_block_comment = False
    for line in text.splitlines():
        parent_active = all(item is None or item[2] for item in stack)
        stripped = line.lstrip()
        if not in_block_comment and stripped.startswith("#"):
            directive = stripped[1:].lstrip()
            handled = True
            if directive.startswith("ifdef "):
                val = _eval_platform_expr(directive[6:].split("//", 1)[0])
                stack.append(None if val is None else [parent_active, val, parent_active and val])
            elif directive.startswith("ifndef "):
                val = _eval_platform_expr(directive[7:].split("//", 1)[0])
                stack.append(None if val is None else [parent_active, not val, parent_active and not val])
            elif directive.startswith("if "):
                val = _eval_platform_expr(directive[3:].split("//", 1)[0])
                stack.append(None if val is None else [parent_active, val, parent_active and val])
            elif directive.startswith("elif ") and stack:
                top = stack[-1]
                if top is not None:
                    val = _eval_platform_expr(directive[5:].split("//", 1)[0])
                    if val is None:
                        stack[-1] = None
                    else:
                        take = top[0] and (not top[1]) and val
                        top[1] = top[1] or val
                        top[2] = take
            elif directive.startswith("else") and stack:
                top = stack[-1]
                if top is not None:
                    top[2] = top[0] and (not top[1])
                    top[1] = True
            elif directive.startswith("endif") and stack:
                stack.pop()
            else:
                handled = False
            if handled:
                continue
        if not parent_active:
            continue

        cleaned = []
        i = 0
        n = len(line)
        in_string = False
        while i < n:
            if in_block_comment:
                end = line.find("*/", i)
                if end == -1:
                    i = n
                    break
                in_block_comment = False
                i = end + 2
            elif in_string:
                ch = line[i]
                cleaned.append(ch)
                if ch == "\\" and i + 1 < n:
                    cleaned.append(line[i + 1])
                    i += 2
                    continue
                if ch == '"':
                    in_string = False
                i += 1
            elif line.startswith("/*", i):
                in_block_comment = True
                i += 2
            elif line.startswith("//", i):
                break
            else:
                if line[i] == '"':
                    in_string = True
                cleaned.append(line[i])
                i += 1
        out.append("".join(cleaned))
    return "\n".join(out)


def _header_tr_context(cc_path):
    header = cc_path.with_suffix(".h")
    if not header.is_file():
        return cc_path.stem
    namespaces = []
    lines = header.read_text().splitlines()
    for index, line in enumerate(lines):
        ns = re.match(r"^\s*namespace\s+([A-Za-z_]\w*)\s*\{", line)
        if ns:
            namespaces.append(ns.group(1))
        elif re.match(r"^\s*\}\s*//\s*namespace\b", line) and namespaces:
            namespaces.pop()
        cls = re.match(r"^\s*class\s+([A-Za-z_]\w*)\b", line)
        if cls and any("Q_OBJECT" in lines[j] for j in range(index, min(len(lines), index + 8))):
            return "::".join([*namespaces, cls.group(1)])
    return cc_path.stem


def _read_cpp_string_expr(text, pos):
    parts = []
    n = len(text)
    while pos < n:
        while pos < n and text[pos].isspace():
            pos += 1
        if pos >= n or text[pos] != '"':
            break
        pos += 1
        while pos < n and text[pos] != '"':
            if text[pos] == "\\" and pos + 1 < n:
                esc = text[pos + 1]
                parts.append(UNESCAPES.get(esc, esc))
                pos += 2
            else:
                parts.append(text[pos])
                pos += 1
        if pos < n and text[pos] == '"':
            pos += 1
    return ("".join(parts), pos) if parts else (None, pos)


def _extract_cpp_translations(cc_path):
    code = _active_linux_cpp(cc_path.read_text())
    tr_context = _header_tr_context(cc_path)
    results = []
    pattern = re.compile(r"(QCoreApplication::translate|QObject::tr|(?<![A-Za-z0-9_:.>])tr)\s*\(")
    for match in pattern.finditer(code):
        kind = match.group(1)
        pos = match.end()
        if kind == "QCoreApplication::translate":
            ctx, pos = _read_cpp_string_expr(code, pos)
            if ctx is None:
                continue
            while pos < len(code) and code[pos].isspace():
                pos += 1
            if pos >= len(code) or code[pos] != ",":
                continue
            source, pos = _read_cpp_string_expr(code, pos + 1)
        elif kind == "QObject::tr":
            ctx = "QObject"
            source, pos = _read_cpp_string_expr(code, pos)
        else:
            ctx = tr_context
            source, pos = _read_cpp_string_expr(code, pos)
        if source and JAPANESE_RE.search(source):
            results.append((ctx, source))
    return results


@unittest.skipUnless((DIRECTORY / "config_dialog_en.qtts").is_file(), "Requires make prepare")
class UiTranslationTests(unittest.TestCase):
    def _catalog_entries(self, filename):
        root = ET.parse(DIRECTORY / filename)
        return {(context.findtext("name"), message.findtext("source")): message.find("translation")
                for context in root.findall("context") for message in context.findall("message")}

    def test_japanese_ui_and_cpp_strings_have_translations(self):
        required = []
        for node in ET.parse(DIRECTORY / "config_dialog.ui").iter("string"):
            source = node.text or ""
            if JAPANESE_RE.search(source) and node.get("notr") != "true" and '"非表示候補"' not in source:
                required.append(("config_dialog.ui", "ConfigDialog", source))
        for cc_path in sorted(DIRECTORY.glob("*.cc")):
            for context, source in _extract_cpp_translations(cc_path):
                required.append((cc_path.name, context, source))

        for language in ("en", "ja"):
            entries = self._catalog_entries(f"config_dialog_{language}.qtts")
            for origin, context, source in required:
                with self.subTest(language=language, origin=origin, context=context, source=source):
                    translation = entries.get((context, source))
                    self.assertIsNotNone(translation)
                    self.assertNotEqual(translation.get("type"), "unfinished")
                    self.assertTrue(translation.text)

    def test_translation_placeholders_are_preserved(self):
        for prefix in ("config_dialog", "keymap"):
            for language in ("ja", "en"):
                path = DIRECTORY / f"{prefix}_{language}.qtts"
                if not path.is_file():
                    continue
                for message in ET.parse(path).findall(".//message"):
                    translated = message.findtext("translation") or ""
                    if translated:
                        with self.subTest(file=path.name, source=message.findtext("source")):
                            self.assertEqual(sorted(re.findall(r"%\d+", message.findtext("source") or "")),
                                             sorted(re.findall(r"%\d+", translated)))
