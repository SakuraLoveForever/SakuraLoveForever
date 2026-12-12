"""Offline contracts for the GitHub-native profile and bot-owned README section."""
import hashlib
import re
import unittest
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
from xml.etree import ElementTree


ROOT = Path(__file__).resolve().parents[1]
VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input",
             "link", "meta", "param", "source", "track", "wbr"}
WAKA = re.compile(r"<!--START_SECTION:waka-->.*?<!--END_SECTION:waka-->", re.S)
# Exact original URL, including parameter order and original percent encoding.
ORIGINAL_TYPING_SHA256 = "0e77c56162d025fa30970d9f036eff86fb3f093335f0888a3c76799b650727bc"
ORIGINAL_LINES = [
    "“04.24，和Sakura去东京天空树，世界上最暖和的地方在天空树的顶上。”",
    "“04.26，和Sakura去明治神宫，有人在那里举办婚礼。”",
    "“04.25，和Sakura去迪士尼，鬼屋很可怕，但是有Sakura在，所以不可怕。”",
    "“Sakura最好了。”",
]


class ProfileHTML(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.errors = []
        self.images = []
        self.links = []
        self.sources = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "img":
            self.images.append((attrs, list(self.stack)))
        if tag == "a":
            self.links.append(attrs.get("href", ""))
        if tag == "source":
            self.sources.append((attrs, list(self.stack)))
        if tag not in VOID_TAGS:
            self.stack.append((tag, attrs))

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1][0] != tag:
            self.errors.append(f"Unmatched closing tag: {tag}")
        else:
            self.stack.pop()


class ProfileReadmeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.readme = (ROOT / "README.md").read_text(encoding="utf-8")
        cls.html = ProfileHTML()
        cls.html.feed(cls.readme)

    def test_html_is_balanced_and_images_have_alternative_text(self):
        self.assertEqual(self.html.errors, [])
        self.assertEqual(self.html.stack, [])
        for attrs, _ in self.html.images:
            with self.subTest(src=attrs.get("src")):
                self.assertTrue(attrs.get("alt", "").strip())
        self.assertNotIn("<table", self.readme)
        self.assertNotRegex(self.readme, r"<\s*(script|iframe|style)\b")

    def test_local_images_exist_and_calendar_is_not_duplicated(self):
        images = [attrs["src"] for attrs, _ in self.html.images]
        images += re.findall(r"!\[[^\]]*\]\(([^)]+)\)", self.readme)
        links = self.html.links + re.findall(r"\]\(([^)]+)\)", self.readme)
        sources = [attrs["srcset"] for attrs, _ in self.html.sources]
        for src in images + links + sources:
            parsed = urlsplit(src)
            if parsed.path and not parsed.scheme and not parsed.netloc:
                with self.subTest(src=src):
                    path = (ROOT / unquote(parsed.path)).resolve()
                    self.assertTrue(path.is_relative_to(ROOT))
                    self.assertTrue(path.is_file())
        self.assertEqual(images.count("metrics.plugin.calendar.full.svg"), 1)

    def test_core_order_and_source_distinction(self):
        expected = ["assets/codex-overview.svg", "assets/codex-plan-timeline.svg",
                    "assets/codex-activity-daily.svg"]
        locations = [self.readme.index(source) for source in expected]
        self.assertEqual(locations, sorted(locations))
        self.assertIn("本机日志", self.readme)
        self.assertIn("账号活动", self.readme)
        self.assertIn("口径不同，不相加", self.readme)
        self.assertIn("不代表实际账单起止日", self.readme)
        self.assertIn("未同步", self.readme)
        self.assertRegex(self.readme,
                         r"\[!\[[^\]]+\]\(assets/codex-activity-daily\.svg\)\]"
                         r"\(https://raw\.githubusercontent\.com/"
                         r"SakuraLoveForever/SakuraLoveForever/main/assets/codex-activity-daily\.svg\)")

    def test_navigation_matches_native_markdown_headings(self):
        anchors = {re.sub(r"\s+", "-", heading.lower()) for heading in
                   re.findall(r"^## (.+)$", self.readme, re.M)}
        for link in self.html.links:
            if link.startswith("#"):
                with self.subTest(link=link):
                    self.assertIn(link[1:], anchors)

    def test_original_typing_is_first_visible_content_once_and_not_collapsed(self):
        self.assertRegex(self.readme, r'^<!-- 顶部打字动画 - 全宽居中 -->\n'
                         r'<div align="center">\n  <a href="https://git.io/typing-svg">\n    <picture>')
        attrs, stack = self.html.images[0]
        src = attrs["src"]
        self.assertIn("readme-typing-svg.demolab.com", src)
        self.assertEqual(hashlib.sha256(src.encode()).hexdigest(), ORIGINAL_TYPING_SHA256)
        self.assertEqual([tag for tag, _ in stack], ["div", "a", "picture"])
        self.assertEqual(stack[0][1].get("align"), "center")
        self.assertEqual(stack[1][1].get("href"), "https://git.io/typing-svg")
        lines = parse_qs(urlsplit(src).query)["lines"][0].split(";")
        self.assertEqual([line.strip() for line in lines], ORIGINAL_LINES)
        self.assertEqual(self.readme.count("readme-typing-svg.demolab.com"), 1)
        self.assertLess(self.readme.index(src), self.readme.index("assets/sakura-cover.svg"))

    def test_reduced_motion_uses_local_static_lines_in_the_original_order(self):
        source, stack = self.html.sources[0]
        self.assertEqual(source, {"media": "(prefers-reduced-motion: reduce)",
                                  "srcset": "assets/sakura-lines.svg"})
        self.assertEqual([tag for tag, _ in stack], ["div", "a", "picture"])
        svg = ElementTree.parse(ROOT / source["srcset"]).getroot()
        ns = "{http://www.w3.org/2000/svg}"
        self.assertEqual(svg.attrib["viewBox"], "0 0 1000 150")
        self.assertEqual(svg.attrib.get("role"), "img")
        self.assertIsNotNone(svg.find(ns + "title"))
        self.assertIsNotNone(svg.find(ns + "desc"))
        self.assertEqual([node.text for node in svg.iter(ns + "text")], ORIGINAL_LINES)
        for node in svg.iter():
            self.assertNotIn(node.tag, {ns + tag for tag in
                                     ("script", "foreignObject", "animate", "animateTransform", "set", "image", "style")})
            self.assertFalse(any(attr.lower().startswith("on") or attr.endswith("href")
                                 for attr in node.attrib))

    def test_contribution_snake_remains_in_closed_details(self):
        snakes = []
        for attrs, stack in self.html.images:
            src = attrs.get("src", "")
            if "github-contribution-grid-snake" in src:
                snakes.append(src)
                containers = [attrs for tag, attrs in stack if tag == "details"]
                self.assertTrue(containers)
                self.assertTrue(all("open" not in attrs for attrs in containers))
        self.assertEqual(len(snakes), 1)
        self.assertIn("<summary>贡献蛇 · 动画</summary>", self.readme)

    def test_waka_bot_can_replace_its_unique_section_without_breaking_containers(self):
        self.assertEqual(self.readme.count("<!--START_SECTION:waka-->"), 1)
        self.assertEqual(self.readme.count("<!--END_SECTION:waka-->"), 1)
        match = WAKA.search(self.readme)
        self.assertIsNotNone(match)
        self.assertIn("WakaTime 编程周报", self.readme[:match.start()])
        replaced = WAKA.sub("<!--START_SECTION:waka-->\nUpdated stats\n<!--END_SECTION:waka-->",
                            self.readme)
        parsed = ProfileHTML()
        parsed.feed(replaced)
        self.assertEqual(parsed.errors, [])
        self.assertEqual(parsed.stack, [])
        self.assertIn("<summary>贡献蛇 · 动画</summary>", replaced)
        self.assertIn("[架构与统计说明](docs/profile-statistics.md)", replaced)

    def test_personal_memories_and_existing_sources_are_retained(self):
        for memory in ["04.24，和Sakura去东京天空树，世界上最暖和的地方在天空树的顶上。",
                       "04.25，和Sakura去迪士尼，鬼屋很可怕，但是有Sakura在，所以不可怕。",
                       "04.26，和Sakura去明治神宫，有人在那里举办婚礼。", "Sakura最好了。"]:
            self.assertIn(memory, self.readme)
        for source in ["space.bilibili.com/481036572", "xiaohongshu.com/user/profile/5e72db210000000001000d66",
                       "codeforces.com/profile/Sakura_Love", "luogu.com.cn/user/233253",
                       "wakatime.com/@SakuraLoveForever", "komarev.com/ghpvc/",
                       "codex-tokens.json", "codex-time.json", "dsh-tokens.json", "dsh-time.json",
                       "aliyun-tokens.json", "openai-tokens.json", "https://platform.openai.com/usage",
                       "assets/codex-activity-weekly.svg", "assets/codex-activity-cumulative.svg",
                       "assets/ai-usage.png", "profile-3d-contrib/profile-night-rainbow.svg",
                       "metrics.languages.svg", "metrics.plugin.stars.svg", "metrics.plugin.isocalendar.svg",
                       "metrics.plugin.people.followers.svg", "github-stats-extended.vercel.app/api?",
                       "github-readme-streak-stats.herokuapp.com", "stats-cards-hk5o.vercel.app/api/github"]:
            with self.subTest(source=source):
                self.assertIn(source, self.readme)

    def test_original_cover_is_accessible_self_contained_and_static(self):
        svg = ElementTree.parse(ROOT / "assets/sakura-cover.svg").getroot()
        ns = "{http://www.w3.org/2000/svg}"
        self.assertEqual(svg.attrib["viewBox"], "0 0 1200 440")
        self.assertEqual(svg.attrib.get("role"), "img")
        ids = {node.attrib.get("id"): node for node in svg.iter() if node.attrib.get("id")}
        for id_ in svg.attrib["aria-labelledby"].split():
            self.assertIn(id_, ids)
            self.assertTrue("".join(ids[id_].itertext()).strip())
        self.assertIsNotNone(svg.find(ns + "title"))
        self.assertIsNotNone(svg.find(ns + "desc"))
        self.assertIn("SakuraLoveForever", "".join(svg.itertext()))
        for node in svg.iter():
            self.assertNotIn(node.tag, {ns + tag for tag in
                                     ("script", "foreignObject", "animate", "animateTransform", "set", "image")})
            for attr, value in node.attrib.items():
                self.assertFalse(attr.lower().startswith("on"))
                if attr.endswith("href"):
                    self.assertTrue(value.startswith("#"))


if __name__ == "__main__":
    unittest.main()
