"""Turn a CSV of card links into Vivaldi/Chromium bookmarks (.json) plus an importable .html.

Run from the workspace root:
    uv run _shared/bookmarks.py stages/05_synergy-analysis/output/deck_budget_200.csv \
        --folder "Sidar R$200" --group-by best_store

Writes `<csv-stem>.bookmarks.json` and `<csv-stem>.bookmarks.html` next to the CSV (or `--out X.json`).

* `.json` is the Chromium `Bookmarks` file format that Vivaldi uses in its profile
  (`~/.config/vivaldi/Default/Bookmarks`, roots 1-4 incl. Vivaldi's trash, valid checksum):
  the folder sits under the bookmark bar ("Marcadores").
  Vivaldi's import dialog does not read JSON; to use it, close Vivaldi, back up the profile's
  `Bookmarks` file and replace it, or merge the folder in with a JSON tool.
* `.html` is the Netscape bookmarks format: Vivaldi menu > File > Import from Applications or
  Files > "Bookmarks HTML file". This is the route that needs no profile surgery.
"""

import argparse
import csv
import hashlib
import html
import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any

WINDOWS_EPOCH_OFFSET_US = 11644473600 * 1_000_000  # 1601-01-01 -> 1970-01-01


def _chrome_time() -> str:
    return str(int(time.time() * 1_000_000) + WINDOWS_EPOCH_OFFSET_US)


def _brl(value: Any) -> str:
    try:
        return f"R$ {float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    except (TypeError, ValueError):
        return ""


def bookmark_title(row: dict[str, str]) -> str:
    """'03. Marshal of Zhalfir — R$ 1,25 (acc. R$ 21,24) · Vault of Cards'"""
    parts = []
    if row.get("rank"):
        parts.append(f"{int(float(row['rank'])):02d}.")
    parts.append(row.get("name", "").strip())
    price = _brl(row.get("best_price"))
    if price:
        acc = _brl(row.get("accumulated_price"))
        parts.append(f"— {price}" + (f" (acc. {acc})" if acc else ""))
    if row.get("best_store"):
        parts.append(f"· {row['best_store']}")
    return " ".join(parts)


class _Ids:
    def __init__(self) -> None:
        self.next = 5  # 1-4 are Vivaldi's fixed roots

    def __call__(self) -> str:
        self.next += 1
        return str(self.next - 1)


def _url_node(ids: _Ids, title: str, url: str, now: str) -> dict[str, Any]:
    return {"date_added": now, "date_last_used": "0", "guid": str(uuid.uuid4()), "id": ids(),
            "name": title, "type": "url", "url": url}


def _folder_node(node_id: str, title: str, children: list[dict[str, Any]], now: str) -> dict[str, Any]:
    return {"children": children, "date_added": now, "date_last_used": "0", "date_modified": now,
            "guid": str(uuid.uuid4()), "id": node_id, "name": title, "type": "folder"}


def _checksum(roots: dict[str, Any]) -> str:
    """Chromium BookmarkCodec checksum: MD5 over id, UTF-16 title and url/'folder' of every node.

    Vivaldi also walks its `trash` root (verified against a real Vivaldi profile)."""
    md5 = hashlib.md5()

    def walk(node: dict[str, Any]) -> None:
        md5.update(node["id"].encode())
        md5.update(node["name"].encode("utf-16-le"))
        if node["type"] == "url":
            md5.update(b"url")
            md5.update(node["url"].encode())
        else:
            md5.update(b"folder")
            for child in node["children"]:
                walk(child)

    for key in ("bookmark_bar", "other", "synced", "trash"):
        if key in roots:
            walk(roots[key])
    return md5.hexdigest()


def group_rows(rows: list[dict[str, str]], url_col: str, group_by: str | None) -> dict[str, list[dict[str, str]]]:
    groups: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        if not row.get(url_col):
            continue
        key = (row.get(group_by) or "Other") if group_by else ""
        groups.setdefault(key, []).append(row)
    return groups


def build_chromium_json(folder: str, groups: dict[str, list[dict[str, str]]], url_col: str) -> dict[str, Any]:
    now = _chrome_time()
    ids = _Ids()
    top_id = ids()
    if list(groups) == [""]:
        children = [_url_node(ids, bookmark_title(r), r[url_col], now) for r in groups[""]]
    else:
        children = []
        for name, rows in groups.items():
            fid = ids()
            nodes = [_url_node(ids, bookmark_title(r), r[url_col], now) for r in rows]
            children.append(_folder_node(fid, f"{name} ({len(rows)})", nodes, now))
    roots = {
        "bookmark_bar": _folder_node("1", "Marcadores", [_folder_node(top_id, folder, children, now)], now),
        "other": _folder_node("2", "Outros favoritos", [], now),
        "synced": _folder_node("3", "Dispositivos móveis", [], now),
        "trash": _folder_node("4", "Lixeira", [], now),
    }
    return {"checksum": _checksum(roots), "roots": roots, "version": 1}


def build_netscape_html(folder: str, groups: dict[str, list[dict[str, str]]], url_col: str) -> str:
    ts = str(int(time.time()))
    esc = lambda s: html.escape(s, quote=True)  # noqa: E731
    lines = [
        "<!DOCTYPE NETSCAPE-Bookmark-file-1>",
        '<META HTTP-EQUIV="Content-Type" CONTENT="text/html; charset=UTF-8">',
        "<TITLE>Bookmarks</TITLE>",
        "<H1>Bookmarks</H1>",
        "<DL><p>",
        f'    <DT><H3 ADD_DATE="{ts}" LAST_MODIFIED="{ts}">{esc(folder)}</H3>',
        "    <DL><p>",
    ]

    def links(rows: list[dict[str, str]], indent: str) -> None:
        for r in rows:
            lines.append(f'{indent}<DT><A HREF="{esc(r[url_col])}" ADD_DATE="{ts}">{esc(bookmark_title(r))}</A>')

    if list(groups) == [""]:
        links(groups[""], "        ")
    else:
        for name, rows in groups.items():
            lines += [f'        <DT><H3 ADD_DATE="{ts}">{esc(f"{name} ({len(rows)})")}</H3>', "        <DL><p>"]
            links(rows, "            ")
            lines.append("        </DL><p>")
    lines += ["    </DL><p>", "</DL><p>", ""]
    return "\n".join(lines)


def write_bookmarks(csv_path: Path, folder: str, out_json: Path | None = None,
                    url_col: str = "best_url", group_by: str | None = "best_store") -> tuple[Path, Path, int]:
    """Write <out>.json (Chromium/Vivaldi) and <out>.html (Netscape import). Returns paths and link count."""
    with csv_path.open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    if rows and url_col not in rows[0]:
        raise ValueError(f"{csv_path} has no {url_col!r} column")
    groups = group_rows(rows, url_col, group_by)
    out_json = out_json or csv_path.with_name(f"{csv_path.stem}.bookmarks.json")
    out_html = out_json.with_suffix(".html")
    out_json.write_text(json.dumps(build_chromium_json(folder, groups, url_col), ensure_ascii=False, indent=3),
                        encoding="utf-8")
    out_html.write_text(build_netscape_html(folder, groups, url_col), encoding="utf-8")
    skipped = len(rows) - sum(len(v) for v in groups.values())
    if skipped:
        print(f"{skipped} rows without {url_col} skipped", file=sys.stderr)
    return out_json, out_html, sum(len(v) for v in groups.values())


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Vivaldi bookmarks (.json + .html) from a CSV of links.")
    parser.add_argument("csv", type=Path, help="CSV with a URL column (e.g. a deck_budget_*.csv)")
    parser.add_argument("--folder", default=None, help="Bookmark folder name (default: CSV stem)")
    parser.add_argument("--url-col", default="best_url", help="Column holding the link (default: best_url)")
    parser.add_argument("--group-by", default="best_store", help="Column for subfolders; '' for a flat folder (default: best_store)")
    parser.add_argument("--out", type=Path, default=None, help="Output .json path (the .html goes beside it)")
    args = parser.parse_args()

    if not args.csv.exists():
        print(f"Missing CSV: {args.csv}", file=sys.stderr)
        return 1
    out_json, out_html, count = write_bookmarks(args.csv, args.folder or args.csv.stem, args.out,
                                                args.url_col, args.group_by or None)
    print(f"{count} bookmarks -> {out_json} and {out_html}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
