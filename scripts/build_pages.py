"""
GitHub Pages 向けの静的サイト一式を dist/ ディレクトリにビルドするスクリプト。

生成物:
  dist/index.html        (Pyodide モード有効化スクリプトを注入済み)
  dist/*.js, *.css, ...  (frontend/ の全静的アセット)
  dist/py_bundle.zip     (backend/ + 純Python製 mahjong パッケージを一括圧縮)
  dist/.nojekyll         (GitHub Pages でのJekyll処理を無効化)
"""

import inspect
import json
import os
import re
import shutil
import time
import zipfile
from pathlib import Path

import mahjong

ROOT_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = ROOT_DIR / "frontend"
BACKEND_DIR = ROOT_DIR / "backend"
DIST_DIR = ROOT_DIR / "dist"


def add_python_package_to_zip(zf: zipfile.ZipFile, pkg_dir: Path, arc_prefix: str) -> int:
    count = 0
    for root, dirs, files in os.walk(pkg_dir):
        dirs[:] = [d for d in dirs if d != "__pycache__" and not d.startswith(".")]
        root_path = Path(root)
        for fn in sorted(files):
            if not fn.endswith(".py"):
                continue
            full_path = root_path / fn
            rel = full_path.relative_to(pkg_dir)
            arcname = (Path(arc_prefix) / rel).as_posix()
            zf.write(full_path, arcname)
            count += 1
    return count


def build() -> None:
    if DIST_DIR.exists():
        shutil.rmtree(DIST_DIR)
    DIST_DIR.mkdir(parents=True, exist_ok=True)

    # 1. frontend/ の静的ファイルをコピー
    for item in FRONTEND_DIR.iterdir():
        dest = DIST_DIR / item.name
        if item.is_dir():
            shutil.copytree(item, dest)
        else:
            shutil.copy2(item, dest)

    # 2. dist/index.html と api_client.js にビルドバージョン（キャッシュバスター）＆Pyodideモードを注入
    build_ver = time.strftime("%Y%m%d%H%M%S", time.gmtime())

    index_path = DIST_DIR / "index.html"
    html = index_path.read_text(encoding="utf-8")
    html = re.sub(r"\?v=[A-Za-z0-9_-]+", f"?v={build_ver}", html)
    runtime_snippet = (
        f'  <script>window.__JANSHIN_RUNTIME__ = "pyodide"; '
        f'window.__JANSHIN_BUILD_VERSION__ = "{build_ver}";</script>\n'
    )
    marker = '  <script src="./api_client.js'
    if "__JANSHIN_RUNTIME__" not in html:
        if marker in html:
            html = html.replace(marker, runtime_snippet + marker, 1)
        else:
            html = html.replace("</body>", runtime_snippet + "</body>", 1)
    index_path.write_text(html, encoding="utf-8")

    api_client_path = DIST_DIR / "api_client.js"
    if api_client_path.exists():
        api_js = api_client_path.read_text(encoding="utf-8")
        api_js = re.sub(r"\?v=[A-Za-z0-9_-]+", f"?v={build_ver}", api_js)
        api_client_path.write_text(api_js, encoding="utf-8")

    # 2.5. アプリ内自動更新チェック用の version.json を生成
    version_path = DIST_DIR / "version.json"
    version_path.write_text(
        json.dumps({"version": build_ver}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # 3. backend/ と mahjong パッケージを dist/py_bundle.zip にまとめる
    bundle_path = DIST_DIR / "py_bundle.zip"
    mahjong_pkg_dir = Path(inspect.getfile(mahjong)).resolve().parent

    with zipfile.ZipFile(bundle_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        backend_count = add_python_package_to_zip(zf, BACKEND_DIR, "backend")
        mahjong_count = add_python_package_to_zip(zf, mahjong_pkg_dir, "mahjong")

    # 4. .nojekyll を配置
    (DIST_DIR / ".nojekyll").write_text("", encoding="utf-8")

    size_kb = bundle_path.stat().st_size / 1024.0
    print(f"[build_pages] Built static site in: {DIST_DIR}")
    print(f"[build_pages] py_bundle.zip: {size_kb:.1f} KB (backend: {backend_count} files, mahjong: {mahjong_count} files)")


if __name__ == "__main__":
    build()
