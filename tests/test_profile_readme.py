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
        self.tags = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.tags.append((tag, attrs))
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
        self.assertNotRegex(self.readme, r"<\s*(script|iframe|style|table)\b")
        allowed = {"div", "p", "picture", "source", "details", "summary", "img", "a"}
        for tag, attrs in self.html.tags:
            self.assertIn(tag, allowed)
            self.assertNotIn("style", attrs)
            self.assertFalse(any(name.lower().startswith("on") for name in attrs))

    def test_local_images_and_link_targets_exist(self):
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

    def test_core_chart_order_and_links(self):
        expected = ["## GitHub 日常", "profile-3d-contrib/profile-night-rainbow.svg",
                    "metrics.plugin.stars.svg", "</details>", "## AI 使用记录",
                    "assets/codex-overview.svg", "assets/codex-plan-timeline.svg",
                    "assets/codex-activity-daily.svg", "metrics.plugin.people.followers.svg"]
        locations = [self.readme.index(source) for source in expected]
        self.assertEqual(locations, sorted(locations))
        self.assertNotIn("套餐时间线来自日志观测", self.readme)
        self.assertNotIn("以下图表来自 Codex 账号接口", self.readme)
        self.assertNotIn("[架构与统计说明]", self.readme)
        self.assertNotIn("[设计系统]", self.readme)
        self.assertRegex(self.readme,
                         r"\[!\[[^\]]+\]\(assets/codex-activity-daily\.svg\)\]"
                         r"\(https://raw\.githubusercontent\.com/"
                         r"SakuraLoveForever/SakuraLoveForever/main/assets/codex-activity-daily\.svg\)")

    def test_navigation_matches_native_markdown_headings(self):
        anchors = [re.sub(r"\s+", "-", heading.lower()) for heading in
                   re.findall(r"^## (.+)$", self.readme, re.M)]
        for link in self.html.links:
            if link.startswith("#"):
                with self.subTest(link=link):
                    self.assertIn(link[1:], anchors)
        self.assertEqual([link for link in self.html.links if link.startswith("#")],
                         ["#github-日常", "#ai-使用记录"])
        self.assertEqual([link for link in self.html.links if link.startswith("#")],
                         ["#" + anchor for anchor in anchors])
        self.assertNotIn("## 四月记忆", self.readme)
        self.assertNotIn("东京的三天", self.readme)

    def test_original_typing_follows_header_with_only_the_color_changed(self):
        attrs, stack = self.html.images[0]
        self.assertEqual(attrs["src"], "assets/sakura-header-rule.svg")
        self.assertEqual(attrs.get("width"), "100%")
        self.assertEqual(stack, [("p", {"align": "center"})])
        attrs, stack = self.html.images[1]
        src = attrs["src"]
        self.assertIn("readme-typing-svg.demolab.com", src)
        self.assertEqual(hashlib.sha256(src.replace("color=F5B7D0", "color=F744CF").encode())
                         .hexdigest(), ORIGINAL_TYPING_SHA256)
        params = parse_qs(urlsplit(src).query)
        self.assertEqual(params["color"], ["F5B7D0"])
        self.assertEqual(params["pause"], ["1000"])
        self.assertEqual(params["multiline"], ["true"])
        self.assertEqual([tag for tag, _ in stack], ["div", "a", "picture"])
        self.assertEqual(stack[0][1].get("align"), "center")
        self.assertEqual(stack[1][1].get("href"), "https://git.io/typing-svg")
        self.assertEqual([line.strip() for line in params["lines"][0].split(";")], ORIGINAL_LINES)
        self.assertEqual(self.readme.count("readme-typing-svg.demolab.com"), 1)
        self.assertLess(self.readme.index(src), self.readme.index('href="#github-日常"'))

    def test_header_rule_is_static_small_and_uses_the_sakura_palette(self):
        svg = ElementTree.parse(ROOT / "assets/sakura-header-rule.svg").getroot()
        ns = "{http://www.w3.org/2000/svg}"
        self.assertEqual(svg.attrib["viewBox"], "0 0 900 28")
        self.assertEqual(svg.attrib["width"], "900")
        self.assertEqual(svg.attrib["height"], "28")
        self.assertEqual([node.text for node in svg.iter(ns + "text")],
                         ["APRIL IN TOKYO · 夜樱手记"])
        self.assertEqual(len(list(svg.iter(ns + "linearGradient"))), 2)
        self.assertIn("#F5B7D0", (ROOT / "assets/sakura-header-rule.svg").read_text(encoding="utf-8"))
        rules = [node for node in svg.iter(ns + "rect") if node.get("fill", "").startswith("url(")]
        self.assertEqual(len(rules), 2)
        self.assertTrue(all(float(node.get("height")) > 0 for node in rules))

    def test_reduced_motion_uses_local_static_lines_in_the_original_order(self):
        source, stack = self.html.sources[0]
        self.assertEqual(source, {"media": "(prefers-reduced-motion: reduce)",
                                  "srcset": "assets/sakura-lines.svg"})
        self.assertEqual([tag for tag, _ in stack], ["div", "a", "picture"])
        svg = ElementTree.parse(ROOT / source["srcset"]).getroot()
        ns = "{http://www.w3.org/2000/svg}"
        self.assertEqual(svg.attrib["viewBox"], "0 0 900 176")
        self.assertIn("#F5B7D0", (ROOT / source["srcset"]).read_text(encoding="utf-8"))
        self.assertEqual(svg.attrib.get("role"), "img")
        self.assertIsNotNone(svg.find(ns + "title"))
        self.assertIsNotNone(svg.find(ns + "desc"))
        self.assertEqual([node.text for node in svg.iter(ns + "text")], ORIGINAL_LINES)
        for node in svg.iter():
            self.assertNotIn(node.tag, {ns + tag for tag in
                                     ("script", "foreignObject", "animate", "animateTransform", "set", "image", "style")})
            self.assertFalse(any(attr.lower().startswith("on") or attr.endswith("href")
                                 for attr in node.attrib))

    def test_sakura_graphics_use_no_external_or_animated_content(self):
        ns = "{http://www.w3.org/2000/svg}"
        for path in ROOT.glob("assets/sakura-*.svg"):
            with self.subTest(path=path):
                svg = ElementTree.parse(path).getroot()
                for identity in svg.attrib["aria-labelledby"].split():
                    self.assertIsNotNone(svg.find(f'.//*[@id="{identity}"]'))
                for node in svg.iter():
                    self.assertNotIn(node.tag, {ns + tag for tag in
                                     ("script", "foreignObject", "animate", "animateMotion",
                                      "animateTransform", "set", "image", "style")})
                    self.assertFalse(any(attr.lower().startswith("on") or attr.endswith("href")
                                         or attr == "style" for attr in node.attrib))

    def test_contribution_snake_is_directly_after_badges_before_github(self):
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
        last_badge_src = next(attrs["src"] for attrs, _ in self.html.images
                              if attrs["alt"] == "GitHub 主页访问量")
        badge_paragraph = next(match for match in
                               re.finditer(r"<p\b[^>]*>.*?</p>", self.readme, re.S)
                               if last_badge_src in match.group())
        snake_start = self.readme.rfind("<div", 0, self.readme.index(snakes[0]))
        self.assertEqual(self.readme[badge_paragraph.end():snake_start].strip(), "")
        snake_end = self.readme.index("</div>", self.readme.index(snakes[0])) + len("</div>")
        self.assertTrue(self.readme[snake_end:].lstrip().startswith("## GitHub 日常\n"))

    def test_github_images_are_centered_and_visible_outside_the_weekly_report(self):
        expected = ["GitHub 综合统计", "GitHub 连续贡献统计", "GitHub 常用语言",
                    "GitHub 统计卡片", "最近 Star 的仓库（两列，最多 12 个）", "GitHub 关注者"]
        images = [(attrs, stack) for attrs, stack in self.html.images if attrs.get("alt") in expected]
        self.assertEqual([attrs["alt"] for attrs, _ in images], expected)
        self.assertRegex(self.readme, r'metrics\.plugin\.people\.followers\.svg"[^>]*>\s*</p>\s*\Z')
        for attrs, stack in images:
            with self.subTest(src=attrs["src"]):
                self.assertIn(("p", {"align": "center"}), stack)
                self.assertNotIn("details", [tag for tag, _ in stack])
                if attrs["src"] == "metrics.plugin.stars.svg":
                    self.assertEqual(attrs.get("width"), "100%")
                    self.assertNotIn("height", attrs)
                elif attrs["src"].startswith("metrics."):
                    self.assertNotIn("width", attrs)

    def test_recent_stars_use_a_full_width_two_column_image_without_isocalendar(self):
        expected = ["metrics.plugin.stars.svg"]
        self.assertNotIn("metrics.plugin.isocalendar.svg", self.readme)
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
            self.assertEqual(attrs.get("width"), "100%")
            self.assertNotIn("height", attrs)
            self.assertNotIn("style", attrs)
        svg = ElementTree.parse(ROOT / "metrics.plugin.stars.svg").getroot()
        self.assertIn("large", svg.attrib["class"].split())
        self.assertEqual(svg.attrib["width"], "960")
        ns = {"html": "http://www.w3.org/1999/xhtml"}
        names = [node.text for node in svg.findall('.//html:div[@class="name"]/html:span[1]', ns)]
        self.assertEqual(len(names), 12)
        self.assertEqual(len(set(names)), 12)
        styles = "".join(svg.itertext())
        self.assertIn(".largeable-width-half{width:50%}", styles)
        workflow = (ROOT / ".github/workflows/stars.yml").read_text(encoding="utf-8")
        self.assertIn("plugin_stars_limit: 12", workflow)
        self.assertIn("config_display: large", workflow)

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
        expected_sources = [
            ("github-stats-extended.vercel.app", "/api", "username"),
            ("github-readme-streak-stats.herokuapp.com", "", "user"),
            ("github-stats-extended.vercel.app", "/api/top-langs/", "username"),
            ("stats-cards-hk5o.vercel.app", "/api/github", "username"),
        ]
        for (attrs, _), (host, path, username_key) in zip(cards, expected_sources):
            source = urlsplit(attrs["src"])
            self.assertEqual(source.scheme, "https")
            self.assertEqual(source.hostname, host)
            self.assertEqual(source.path, path)
            self.assertEqual(parse_qs(source.query)[username_key], ["SakuraLoveForever"])
        self.assertEqual(cards[3][0]["src"], expected_links[3])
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
        for attrs, _ in (cards[0], cards[2]):
            params = parse_qs(urlsplit(attrs["src"]).query)
            for key, value in {"bg_color": "131824", "border_color": "252e42",
                               "title_color": "f5b7d0", "icon_color": "7aa2f7",
                               "text_color": "c9d3e7", "hide_border": "false"}.items():
                self.assertEqual(params[key], [value])
        streak = parse_qs(urlsplit(cards[1][0]["src"]).query)
        for key, value in {"background": "131824", "border": "252e42", "ring": "f5b7d0",
                           "fire": "e0af68", "currStreakNum": "edf2fc", "sideNums": "edf2fc",
                           "currStreakLabel": "f5b7d0", "sideLabels": "8b98b1", "dates": "8b98b1",
                           "hide_border": "false"}.items():
            self.assertEqual(streak[key], [value])

    def test_social_badges_keep_live_sources_links_and_unified_style(self):
        expected = [
            ("https://space.bilibili.com/481036572", "bilibili", "2B6CB0"),
            ("https://www.xiaohongshu.com/user/profile/5e72db210000000001000d66",
             "xiaohongshu", "D9536F"),
            ("https://www.luogu.com.cn/user/233253", "luogu", "2E8B57"),
        ]
        for href, logo, color in expected:
            matches = [(attrs, stack) for attrs, stack in self.html.images
                       if ("a", {"href": href}) in stack]
            self.assertEqual(len(matches), 1)
            attrs, stack = matches[0]
            self.assertTrue(attrs.get("alt"))
            self.assertEqual(stack, [("p", {"align": "center"}), ("a", {"href": href})])
            parsed = urlsplit(attrs["src"])
            self.assertEqual(parsed.netloc, "img.shields.io")
            self.assertTrue(parsed.path.endswith("-" + color))
            params = parse_qs(parsed.query)
            self.assertEqual(params["logo"], [logo])
            self.assertEqual(params["style"], ["flat-square"])
            self.assertEqual(params["labelColor"], ["131824"])
        waka = next(attrs for attrs, _ in self.html.images
                    if attrs["alt"] == "WakaTime 累计编程时间")
        self.assertEqual(urlsplit(waka["src"]).scheme, "https")
        self.assertEqual(urlsplit(waka["src"]).hostname, "wakatime.com")
        self.assertEqual(urlsplit(waka["src"]).path,
                         "/badge/user/75a2691f-9e39-4751-bdfd-765494478dbe.svg")
        params = parse_qs(urlsplit(waka["src"]).query)
        self.assertEqual(params["style"], ["flat-square"])
        self.assertEqual(params["color"], ["7AA2F7"])
        self.assertEqual(params["labelColor"], ["131824"])
        views = next(attrs for attrs, _ in self.html.images if attrs["alt"] == "GitHub 主页访问量")
        params = parse_qs(urlsplit(views["src"]).query)
        self.assertEqual(params["username"], ["SakuraLoveForever"])
        self.assertEqual(params["style"], ["flat-square"])
        self.assertEqual(params["color"], ["F5B7D0"])
        paragraph = re.search(r'<p align="center">\n  <a href="https://space.bilibili.com/481036572">'
                              r'.*?</p>', self.readme, re.S).group()
        self.assertEqual(paragraph.count("<img "), 6)
        self.assertNotIn("<br", paragraph)
        self.assertNotIn("&nbsp;", paragraph)
        self.assertEqual(re.sub(r"<[^>]+>", "", paragraph).strip(), "")

    def test_animated_3d_chart_opens_github_section_above_the_stats_cards(self):
        source = "profile-3d-contrib/profile-night-rainbow.svg"
        chart = f"[![GitHub 3D 贡献图：夜间彩色视图]({source})]({source})"
        section = self.readme.split("## GitHub 日常", 1)[1].lstrip()
        self.assertTrue(section.startswith(chart))
        self.assertEqual(self.readme.count(chart), 1)
        self.assertLess(section.index(chart), section.index("github-stats-extended.vercel.app/api?"))
        svg = (ROOT / source).read_text(encoding="utf-8")
        self.assertRegex(svg, r"@keyframes\b|<animate(?:Transform|Motion)?\b")

    def test_single_disclosure_contains_only_the_waka_report(self):
        self.assertEqual(self.readme.count("<details>"), 1)
        self.assertEqual(self.readme.count("</details>"), 1)
        self.assertEqual(self.readme.count("<summary>"), 1)
        match = re.search(r"<details>\s*<summary>(.*?)</summary>(.*?)</details>",
                          self.readme, re.S)
        self.assertIsNotNone(match)
        self.assertEqual(match[1], "展开 WakaTime 周报原文")
        self.assertEqual(match[2].strip(), WAKA.search(self.readme).group())
        for source in ("metrics.plugin.calendar.full.svg", "metrics.languages.svg"):
            self.assertNotIn(source, self.readme)
        for source in ("assets/codex-activity-weekly.svg", "assets/codex-activity-cumulative.svg",
                       "data%2Fbadges%2F", "assets/ai-usage.png"):
            self.assertNotIn(source, self.readme)
        self.assertLess(match.end(), self.readme.index("## AI 使用记录"))

    def test_scheduled_sources_still_publish_the_components_used_by_the_profile(self):
        workflows = ROOT / ".github/workflows"
        # A successful build of metrics.all.svg alone cannot update the standalone wall.
        sources = {
            "metrics.yml": ("metrics.plugin.people.followers.svg",
                            "filename: metrics.plugin.people.followers.svg", "plugin_people_types: followers"),
            "stars.yml": ("metrics.plugin.stars.svg", "filename: metrics.plugin.stars.svg"),
            "snake.yml": ("github-contribution-grid-snake-dark.svg", "target_branch: output",
                          "dist/github-contribution-grid-snake.svg", "dist/github-contribution-grid-snake-dark.svg"),
            "profile-3d.yml": ("profile-3d-contrib/profile-night-rainbow.svg", "git add -- profile-3d-contrib"),
            "codeforces.yml": ("assets/codeforces.svg", "python scripts/codeforces_badge.py",
                               "git add -- assets/codeforces.svg"),
            "Waka Readme.yml": ("<!--START_SECTION:waka-->", "anmol098/waka-readme-stats@",
                                "secrets.WAKATIME_API_KEY", "secrets.GH_TOKEN"),
        }
        for name, (component, *settings) in sources.items():
            with self.subTest(workflow=name):
                workflow = (workflows / name).read_text(encoding="utf-8")
                self.assertRegex(workflow, r"(?m)^ +schedule:.*\n(?: +#.*\n)* +- cron:")
                self.assertIn(component, self.readme)
                for setting in settings:
                    self.assertIn(setting, workflow)

    def test_waka_bot_can_replace_its_unique_section_without_breaking_containers(self):
        self.assertEqual(self.readme.count("<!--START_SECTION:waka-->"), 1)
        self.assertEqual(self.readme.count("<!--END_SECTION:waka-->"), 1)
        match = WAKA.search(self.readme)
        self.assertIsNotNone(match)
        before_waka = ProfileHTML()
        before_waka.feed(self.readme[:match.start()])
        self.assertEqual(before_waka.errors, [])
        self.assertEqual(before_waka.stack, [("details", {})])
        self.assertIn("## GitHub 日常", self.readme[:match.start()])
        self.assertLess(match.end(), self.readme.index("## AI 使用记录"))
        self.assertNotRegex(match.group(), r"<(?:details|summary|div|p)\b")
        for content in ("", "\nUpdated stats\n", "\n**真实周报**\n\n```text\nPython 10 hrs\n```\n"):
            replaced = WAKA.sub(lambda _: "<!--START_SECTION:waka-->" + content
                                + "<!--END_SECTION:waka-->", self.readme)
            parsed = ProfileHTML()
            parsed.feed(replaced)
            self.assertEqual(parsed.errors, [])
            self.assertEqual(parsed.stack, [])
            self.assertEqual(WAKA.sub("", replaced), WAKA.sub("", self.readme))
            self.assertIn("github-contribution-grid-snake-dark.svg", replaced)
            self.assertIn("metrics.plugin.people.followers.svg", replaced)

    def test_existing_sources_are_retained_without_a_duplicate_diary(self):
        self.assertNotIn("<summary>东京", self.readme)
        self.assertNotIn(ORIGINAL_LINES[0], self.readme)
        for source in ["space.bilibili.com/481036572", "xiaohongshu.com/user/profile/5e72db210000000001000d66",
                       "codeforces.com/profile/Sakura_Love", "luogu.com.cn/user/233253",
                       "wakatime.com/@SakuraLoveForever", "komarev.com/ghpvc/",
                       "assets/codex-overview.svg", "assets/codex-plan-timeline.svg",
                       "assets/codex-activity-daily.svg", "profile-3d-contrib/profile-night-rainbow.svg",
                       "metrics.plugin.stars.svg",
                       "metrics.plugin.people.followers.svg", "github-stats-extended.vercel.app/api?",
                       "github-stats-extended.vercel.app/api/top-langs/?",
                       "github-readme-streak-stats.herokuapp.com", "stats-cards-hk5o.vercel.app/api/github"]:
            with self.subTest(source=source):
                self.assertIn(source, self.readme)
        images = [attrs["src"] for attrs, _ in self.html.images]
        images += re.findall(r"!\[[^\]]*\]\(([^)]+)\)", self.readme)
        self.assertEqual(len(images), len(set(images)))

    def test_navigation_follows_typing_without_a_cover(self):
        self.assertNotIn("sakura-cover.svg", self.readme)
        self.assertRegex(self.readme, r'</picture>\s*</a>\s*</div>\s*<p align="center">\s*<a href="#github-日常">')


if __name__ == "__main__":
    unittest.main()
