"""Check the cover shortcut against the open library on a test emulator."""
import argparse
import re
import subprocess
from xml.etree import ElementTree


def check(serial):
    if not re.fullmatch(r"emulator-\d+", serial):
        raise ValueError("请选择测试模拟器。")

    def adb(*args):
        return subprocess.check_output(["adb", "-s", serial, *args], timeout=20)

    def screen():
        path = "/data/local/tmp/drawing-selection-test.xml"
        adb("shell", "uiautomator", "dump", path)
        return ElementTree.fromstring(adb("exec-out", "cat", path))

    def tap(node):
        x, y, right, bottom = map(int, re.findall(r"\d+", node.attrib["bounds"]))
        adb("shell", "input", "tap", str((x + right) // 2), str((y + bottom) // 2))

    def total(nodes):
        for node in nodes.iter("node"):
            count = re.fullmatch(r"查看组合 · (\d+) 张", node.get("text", ""))
            if count:
                return int(count.group(1))
        raise AssertionError("请先打开绘图组合的素材库。")

    nodes = screen()
    before = total(nodes)
    choice = next(n for n in nodes.iter("node") if n.get("content-desc", "").startswith("加入组合，"))
    remove = choice.attrib["content-desc"].replace("加入组合，", "移出组合，", 1)
    tap(choice)
    try:
        assert total(screen()) == before + 1
    finally:
        selected = next(n for n in screen().iter("node") if n.get("content-desc") == remove)
        tap(selected)
    assert total(screen()) == before


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("serial", help="adb 模拟器序列号")
    check(parser.parse_args().serial)
    print("封面加减和组合计数通过。")
