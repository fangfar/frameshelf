"""Mirror the current desktop catalog to the user's paired Android device."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime
import hashlib
from io import BytesIO
import json
import logging
from logging.handlers import RotatingFileHandler
import msvcrt
import os
from pathlib import Path
import re
import runpy
import subprocess
import time
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "cn.xvyan.drawingmobile"
PHONE_LIBRARY = "files/desktop-library.zip"
PHONE_STAGE = "files/desktop-library.staged"
SHELL_STAGE = "/data/local/tmp/drawing-desktop-library.staged"
INDEX = "素材索引.json"
INTERVAL = 25
SOURCE_LABEL = re.compile(r"^\s*(?:AI\s*(?:生成|服饰复刻|辅助|补绘)|AI-generated reference)[。.!！:：]\s*", re.I)


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def scan(workbench):
    source = workbench["ROOT"] / workbench["LIBRARY"]
    # Listing failures must not look like deletion of the whole library.
    if not source.is_dir() or source.resolve() != source:
        raise OSError("电脑素材库目录当前不可用。")
    with os.scandir(source) as entries:
        list(entries)
    items = []
    identifiers = set()
    for group in workbench["catalog"]():
        for number, item in enumerate(group["images"]):
            path = item["id"]
            if path in identifiers:
                raise ValueError("电脑素材库含重复路径。")
            identifiers.add(path)
            zh = item.get("zh") or item.get("description") or ""
            reference = {
                "id": path, "role": group["category"], "category": group["subcategory"],
                "name": group["name"], "angle": item.get("character_view") or item.get("angle") or item["name"],
                "zh": SOURCE_LABEL.sub("", zh), "en": SOURCE_LABEL.sub("", item.get("en") or zh),
                "group_id": group["id"], "cover": number == 0, "include_original": False,
            }
            if group["category"] == "人脸":
                reference["person_group"] = group["id"]
            stamp = hashlib.sha256(encode([reference, item["fileInfo"]])).hexdigest()
            items.append((reference, stamp))
    if len(items) > 12000:
        raise ValueError("电脑素材超过当前手机图库可加载的数量。")
    return hashlib.sha256(encode([stamp for _, stamp in items])).hexdigest(), items


def read_index(archive):
    return json.loads(archive.read(INDEX))


def write_row(target, source, row, number, stamp):
    row = dict(row, desktop_stamp=stamp)
    for field, folder in (("image", "images"), ("thumb", "thumbs")):
        old = row[field]
        row[field] = f"{folder}/{number}{Path(old).suffix}"
        target.writestr(row[field], source.read(old))
    return row


def build_library(workbench, snapshot, library):
    revision, items = snapshot
    stage = library.with_suffix(".staged")
    try:
        with ExitStack() as stack:
            previous = stack.enter_context(ZipFile(library)) if library.is_file() else None
            index = read_index(previous) if previous else {}
            if index.get("desktop_revision") == revision:
                return index
            cached = {row["desktop_stamp"]: row for row in index.get("items", []) if "desktop_stamp" in row}
            target = stack.enter_context(ZipFile(stage, "w"))
            pool = stack.enter_context(ThreadPoolExecutor(max_workers=4))
            rows = []

            def export(batch):
                references = [ref for ref, stamp in batch if stamp not in cached]
                return workbench["mobile_library_bundle"]({"images": references}) if references else None

            batches = [items[i:i + 32] for i in range(0, len(items), 32)]
            for batch, exported in zip(batches, pool.map(export, batches), strict=True):
                with ExitStack() as part:
                    source = part.enter_context(ZipFile(BytesIO(exported))) if exported is not None else None
                    fresh = iter(read_index(source)["items"] if source else [])
                    for _, stamp in batch:
                        row = cached.get(stamp)
                        asset_archive = previous
                        if row is None:
                            row, asset_archive = next(fresh), source
                        rows.append(write_row(target, asset_archive, row, len(rows) + 1, stamp))
            if len({row["id"] for row in rows}) != len(rows):
                raise ValueError("手机素材编号重复，保留上次同步结果。")
            index = {"format": "drawing-mobile-library", "version": 1,
                     "revision": datetime.now().strftime("%Y-%m-%d %H:%M"),
                     "desktop_revision": revision, "items": rows}
            payload = encode(index)
            if len(payload) > 8 * 1024 * 1024:
                raise ValueError("手机图库索引超过大小限制。")
            target.writestr(INDEX, payload)
        stage.replace(library)
        return index
    finally:
        stage.unlink(missing_ok=True)


def adb_call(executable, *args, timeout=25, check=True):
    return subprocess.run([executable, *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, check=check, creationflags=subprocess.CREATE_NO_WINDOW)


def connected_phone(executable, physical_serial):
    devices = adb_call(executable, "devices").stdout.splitlines()[1:]
    for line in devices:
        fields = line.split()
        if len(fields) != 2 or fields[1] != "device":
            continue
        transport = fields[0]
        if transport != physical_serial and not transport.startswith(f"adb-{physical_serial}-"):
            continue
        if adb_call(executable, "-s", transport, "shell", "getprop", "ro.serialno").stdout.strip() == physical_serial:
            return transport
    return None


def check_phone(executable, device, library, known):
    def call(*args, **options):
        return adb_call(executable, "-s", device, *args, **options)

    def file_stamp():
        result = call("shell", "run-as", PACKAGE, "stat", "-c", "%i:%s:%Y", PHONE_LIBRARY, check=False)
        return result.stdout.strip() if result.returncode == 0 else None

    local = library.stat()
    source_stamp = (local.st_mtime_ns, local.st_size)
    remote_stamp = file_stamp()
    if known is not None and known == (device, source_stamp, remote_stamp):
        return known
    with library.open("rb") as file:
        expected = hashlib.file_digest(file, "sha256").hexdigest()

    def phone_digest(path):
        return call("shell", "run-as", PACKAGE, "sha256sum", path).stdout.split()[0]

    if remote_stamp and phone_digest(PHONE_LIBRARY) == expected:
        return device, source_stamp, remote_stamp

    try:
        call("push", "-Z", str(library), SHELL_STAGE, timeout=600)
        call("shell", f"cat {SHELL_STAGE} | run-as {PACKAGE} sh -c 'umask 077; cat > {PHONE_STAGE}'", timeout=120)
        if phone_digest(PHONE_STAGE) != expected:
            raise OSError("手机暂存图库校验失败。")
        call("shell", "run-as", PACKAGE, "mv", "-f", PHONE_STAGE, PHONE_LIBRARY)
    finally:
        call("shell", "rm", "-f", SHELL_STAGE, check=False)
        call("shell", "run-as", PACKAGE, "rm", "-f", PHONE_STAGE, check=False)
    return device, source_stamp, file_stamp()


def sync(args, folder):
    workbench = runpy.run_path(str(ROOT / "参考工作台.pyw"))
    library = folder / "桌面素材.zip"
    known = None
    previous = None
    cached_revision = None
    while True:
        try:
            device = connected_phone(args.adb, args.device)
            if device is None:
                known = None
                if args.once:
                    raise OSError("已配对的手机当前离线。")
            else:
                snapshot = scan(workbench)
                revision = snapshot[0]
                # A directory move or bulk import can span several filesystem updates.
                if previous == revision or args.once:
                    if cached_revision != revision or not library.is_file():
                        index = build_library(workbench, snapshot, library)
                        if scan(workbench)[0] != revision:
                            raise OSError("电脑素材仍在变化，将重新核对。")
                        cached_revision = revision
                        logging.info("电脑素材快照：%s 张，版本 %s", len(index["items"]), index["revision"])
                    updated = check_phone(args.adb, device, library, known)
                    if updated != known:
                        logging.info("手机素材已核对：%s", updated[2])
                    known = updated
                previous = revision
            if args.once:
                return
        except Exception:
            previous, known = None, None
            logging.exception("本次同步未完成，将保留手机上一次可用的图库。")
            if args.once:
                raise
        time.sleep(INTERVAL)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", required=True, help="已配对手机的设备序列号")
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    folder = ROOT / "工作台数据" / "手机同步"
    folder.mkdir(parents=True, exist_ok=True)
    handlers = [RotatingFileHandler(folder / "同步日志.txt", maxBytes=512_000, backupCount=1, encoding="utf-8")]
    if args.once:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", handlers=handlers)
    with (folder / "同步进程.lock").open("ab") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return
        sync(args, folder)


if __name__ == "__main__":
    main()
