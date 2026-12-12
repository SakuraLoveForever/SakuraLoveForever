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
        self.assertEqual([link for link in self.html.links if link.startswith("#")],
                         ["#ai-使用记录", "#github-日常"])
        self.assertNotIn("## 四月记忆", self.readme)
        self.assertNotIn("东京的三天", self.readme)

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

    def test_contribution_snake_is_directly_after_badges_before_ai(self):
        snakes = []
        for attrs, stack in self.html.images:
            src = attrs.get("src", "")
            if "github-contribution-grid-snake" in src:
                snakes.append(src)
                self.assertNotIn("details", [tag for tag, _ in stack])
                self.assertEqual([tag for tag, _ in stack], ["div", "picture"])
                self.assertEqual(stack[0][1].get("align"), "center")
        self.assertEqual(len(snakes), 1)
        base = "https://raw.githubusercontent.com/SakuraLoveForever/SakuraLoveForever/refs/heads/output/"
        self.assertEqual(snakes[0], base + "github-contribution-grid-snake-dark.svg")
        self.assertEqual([source for source, _ in self.html.sources[1:]], [
            {"media": "(prefers-color-scheme: dark)",
             "srcset": base + "github-contribution-grid-snake-dark.svg"},
            {"media": "(prefers-color-scheme: light)",
             "srcset": base + "github-contribution-grid-snake.svg"},
        ])
        last_badge_src = ("https://komarev.com/ghpvc/?username=SakuraLoveForever&"
                          "label=Profile%20Views&color=orange&style=flat")
        badge_paragraph = next(match for match in
                               re.finditer(r"<p\b[^>]*>.*?</p>", self.readme, re.S)
                               if last_badge_src in match.group())
        snake_start = self.readme.rfind("<div", 0, self.readme.index(snakes[0]))
        self.assertEqual(self.readme[badge_paragraph.end():snake_start].strip(), "")
        self.assertLess(self.readme.index(snakes[0]), self.readme.index("## AI 使用记录"))
        snake_end = self.readme.index("</div>", self.readme.index(snakes[0])) + len("</div>")
        self.assertEqual(self.readme[snake_end:self.readme.index("## AI 使用记录")].strip(), "")

    def test_github_small_images_are_centered_in_their_original_order(self):
        expected = [
            "metrics.plugin.calendar.full.svg", "metrics.languages.svg", "metrics.plugin.stars.svg",
            "metrics.plugin.isocalendar.svg", "metrics.plugin.people.followers.svg",
            "https://github-stats-extended.vercel.app/api?username=SakuraLoveForever&theme=tokyonight&hide_border=true&card_width=495",
            "https://github-readme-streak-stats.herokuapp.com?user=SakuraLoveForever&theme=tokyonight&hide_border=true&short_numbers=true",
            "https://github-stats-extended.vercel.app/api/top-langs/?username=SakuraLoveForever&layout=compact&langs_count=6&card_width=315&theme=tokyonight&hide_border=true",
            "https://stats-cards-hk5o.vercel.app/api/github?username=SakuraLoveForever&theme=tokyonight",
        ]
        small_images = [(attrs, stack) for attrs, stack in self.html.images
                        if attrs.get("src") in expected]
        self.assertEqual([attrs["src"] for attrs, _ in small_images], expected)
        for attrs, stack in small_images:
            with self.subTest(src=attrs["src"]):
                self.assertIn(("p", {"align": "center"}), stack)
                self.assertNotIn("details", [tag for tag, _ in stack])
                if attrs["src"] in {"metrics.plugin.stars.svg", "metrics.plugin.isocalendar.svg"}:
                    self.assertEqual(attrs.get("width"), "48%")
                    self.assertEqual(attrs.get("align"), "middle")
                    self.assertNotIn("height", attrs)
                elif attrs["src"].startswith("metrics."):
                    self.assertNotIn("width", attrs)

    def test_recent_stars_and_isocalendar_form_one_independent_pair(self):
        expected = ["metrics.plugin.stars.svg", "metrics.plugin.isocalendar.svg"]
        pairs = []
        for match in re.finditer(r"<p\b[^>]*>.*?</p>", self.readme, re.S):
            paragraph = ProfileHTML()
            paragraph.feed(match.group())
            if any(attrs.get("src") in expected for attrs, _ in paragraph.images):
                pairs.append((match, paragraph.images))
        self.assertEqual(len(pairs), 1)
        match, images = pairs[0]
        self.assertEqual([attrs["src"] for attrs, _ in images], expected)
        for attrs, stack in images:
            self.assertEqual(stack, [("p", {"align": "center"})])
            self.assertEqual(attrs.get("width"), "48%")
            self.assertEqual(attrs.get("align"), "middle")
            self.assertNotIn("height", attrs)
            self.assertNotIn("style", attrs)
        gap = re.search(r'<img\b[^>]*>(.*?)<img\b', match.group(), re.S).group(1)
        self.assertTrue(gap.isspace())

    def test_third_party_cards_keep_two_visual_width_pairs_and_six_language_compact(self):
        expected_rows = [["GitHub 综合统计", "GitHub 连续贡献统计"],
                         ["GitHub 常用语言", "GitHub 统计卡片"]]
        expected_links = ["https://github.com/stats-organization/github-stats-extended",
                          "https://git.io/streak-stats",
                          "https://github.com/stats-organization/github-stats-extended",
                          "https://stats-cards-hk5o.vercel.app/api/github?username=SakuraLoveForever&theme=tokyonight"]
        labels = {label for row in expected_rows for label in row}
        rows = []
        for match in re.finditer(r"<p\b[^>]*>.*?</p>", self.readme, re.S):
            paragraph = ProfileHTML()
            paragraph.feed(match.group())
            if any(attrs.get("alt") in labels for attrs, _ in paragraph.images):
                rows.append((match, paragraph.images))
        self.assertEqual([[attrs.get("alt") for attrs, _ in images]
                          for _, images in rows], expected_rows)
        self.assertEqual(self.readme[rows[0][0].end():rows[1][0].start()].strip(), "")
        top_gap = re.search(r"</a>(.*?)<a\b", rows[0][0].group(), re.S).group(1)
        self.assertEqual(top_gap.strip(), "&nbsp;")
        self.assertRegex(top_gap, r"&nbsp;\s+")
        bottom_gap = re.search(r"</a>(.*?)<a\b", rows[1][0].group(), re.S).group(1)
        self.assertEqual(bottom_gap, "")
        cards = [item for _, images in rows for item in images]
        for (attrs, stack), href, width in zip(cards, expected_links, ["48%", "48%", "48%", "50%"]):
            with self.subTest(card=attrs["alt"]):
                self.assertEqual(attrs.get("width"), width)
                self.assertEqual(attrs.get("align"), "middle")
                self.assertNotIn("height", attrs)
                self.assertNotIn("style", attrs)
                self.assertEqual(stack, [("p", {"align": "center"}), ("a", {"href": href})])
                self.assertEqual(parse_qs(urlsplit(attrs["src"]).query)["theme"], ["tokyonight"])
        stats = parse_qs(urlsplit(cards[0][0]["src"]).query)
        self.assertEqual(stats["card_width"], ["495"])
        languages = parse_qs(urlsplit(cards[2][0]["src"]).query)
        self.assertEqual(languages["layout"], ["compact"])
        self.assertEqual(languages["langs_count"], ["6"])
        self.assertEqual(languages["card_width"], ["315"])

    def test_social_badges_keep_original_sources_links_and_natural_wrapping(self):
        expected = [
            ("https://space.bilibili.com/481036572",
             "https://img.shields.io/badge/Bilibili-B%E7%AB%99-00A1D6?logo=bilibili&logoColor=white"),
            ("https://www.xiaohongshu.com/user/profile/5e72db210000000001000d66",
             "https://img.shields.io/badge/小红书-FF0000?logo=rednote&logoColor=white"),
            ("https://www.luogu.com.cn/user/233253",
             "https://img.shields.io/badge/Luogu-%E6%B4%9B%E8%B0%B7-26A641?logo=luogu&logoColor=white"),
        ]
        for href, src in expected:
            matches = [(attrs, stack) for attrs, stack in self.html.images if attrs.get("src") == src]
            self.assertEqual(len(matches), 1)
            attrs, stack = matches[0]
            self.assertTrue(attrs.get("alt"))
            self.assertEqual(stack, [("p", {"align": "center"}), ("a", {"href": href})])
        paragraph = re.search(r'<p align="center">\n  <a href="https://space.bilibili.com/481036572">'
                              r'.*?</p>', self.readme, re.S).group()
        self.assertEqual(paragraph.count("<img "), 6)
        self.assertNotIn("<br", paragraph)
        self.assertNotIn("&nbsp;", paragraph)
        self.assertEqual(re.sub(r"<[^>]+>", "", paragraph).strip(), "")

    def test_only_original_three_ai_groups_remain_collapsed(self):
        summaries = re.findall(r"<summary>(.*?)</summary>", self.readme)
        self.assertEqual(summaries, ["每周趋势与累计总量 · Codex 账号",
                                     "其他工具与数据徽章 · Codex / DeepSeek / OpenAI API",
                                     "Tokscale 原生可视化 · 本机日志"])
        before_ai, rest = self.readme.split("## AI 使用记录", 1)
        ai, github = rest.split("## GitHub 日常", 1)
        self.assertNotIn("<details", before_ai)
        self.assertEqual(ai.count("<details>"), 3)
        self.assertNotIn("<details", github)
        self.assertNotIn("<summary", github)
        for removed_label in ["活动日历、语言、Star 与关注者 · GitHub Metrics",
                              "GitHub 统计卡片 · 第三方服务", "WakaTime 编程周报 · 自动更新",
                              "贡献蛇 · 动画"]:
            self.assertNotIn(removed_label, self.readme)

    def test_waka_bot_can_replace_its_unique_section_without_breaking_containers(self):
        self.assertEqual(self.readme.count("<!--START_SECTION:waka-->"), 1)
        self.assertEqual(self.readme.count("<!--END_SECTION:waka-->"), 1)
        match = WAKA.search(self.readme)
        self.assertIsNotNone(match)
        before_waka = ProfileHTML()
        before_waka.feed(self.readme[:match.start()])
        self.assertEqual(before_waka.stack, [])
        self.assertIn("## GitHub 日常", self.readme[:match.start()])
        self.assertNotIn("<details", self.readme[self.readme.index("## GitHub 日常"):])
        replaced = WAKA.sub("<!--START_SECTION:waka-->\nUpdated stats\n<!--END_SECTION:waka-->",
                            self.readme)
        parsed = ProfileHTML()
        parsed.feed(replaced)
        self.assertEqual(parsed.errors, [])
        self.assertEqual(parsed.stack, [])
        self.assertIn("github-contribution-grid-snake-dark.svg", replaced)
        self.assertIn("[架构与统计说明](docs/profile-statistics.md)", replaced)

    def test_existing_sources_are_retained_without_a_duplicate_diary(self):
        self.assertNotIn("<summary>东京", self.readme)
        self.assertNotIn(ORIGINAL_LINES[0], self.readme)
        for source in ["space.bilibili.com/481036572", "xiaohongshu.com/user/profile/5e72db210000000001000d66",
                       "codeforces.com/profile/Sakura_Love", "luogu.com.cn/user/233253",
                       "wakatime.com/@SakuraLoveForever", "komarev.com/ghpvc/",
                       "codex-tokens.json", "codex-time.json", "dsh-tokens.json", "dsh-time.json",
                       "aliyun-tokens.json", "openai-tokens.json", "https://platform.openai.com/usage",
                       "assets/codex-activity-weekly.svg", "assets/codex-activity-cumulative.svg",
                       "assets/ai-usage.png", "profile-3d-contrib/profile-night-rainbow.svg",
                       "metrics.languages.svg", "metrics.plugin.stars.svg", "metrics.plugin.isocalendar.svg",
                       "metrics.plugin.people.followers.svg", "github-stats-extended.vercel.app/api?",
                       "github-stats-extended.vercel.app/api/top-langs/?",
                       "github-readme-streak-stats.herokuapp.com", "stats-cards-hk5o.vercel.app/api/github"]:
            with self.subTest(source=source):
                self.assertIn(source, self.readme)
        images = [attrs["src"] for attrs, _ in self.html.images]
        images += re.findall(r"!\[[^\]]*\]\(([^)]+)\)", self.readme)
        self.assertEqual(len(images), len(set(images)))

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
