#!/usr/bin/env python3
"""The creative tab is the player-facing order; the icon tuner renders the same order.

The order lives in ModCreativeTabs.java as "// == NN 标题" sections. These checks keep the
Java file, the parser and the tuner agreeing, and stop a stray accept() from landing in the
wrong section without anyone noticing.
"""
import unittest
from pathlib import Path

from item_ids import component_items, official_items, registered_items, tab_items, tab_sections


class CreativeTabLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(__file__).resolve().parents[2]
        cls.sections = tab_sections(cls.root)

    def test_sections_are_numbered_and_titled(self):
        self.assertGreaterEqual(len(self.sections), 2, "创造栏还没分组")
        numbers = [title.split(" ", 1)[0] for title, _ in self.sections]
        self.assertEqual(numbers, [f"{i:02d}" for i in range(1, len(numbers) + 1)],
                         f"节号必须从 01 连续递增，实际 {numbers}")
        titles = [title.split(" ", 1)[1] for title, _ in self.sections]
        self.assertEqual(len(titles), len(set(titles)), f"节标题重复: {titles}")

    def test_every_section_has_items(self):
        for title, ids in self.sections:
            self.assertTrue(ids, f"{title} 是空节")

    def test_each_tab_item_appears_exactly_once(self):
        flat = [item_id for _title, ids in self.sections for item_id in ids]
        self.assertEqual(len(flat), len(set(flat)), "同一个 id 出现在多个节")
        self.assertEqual(set(flat), tab_items(self.root),
                         "分节覆盖的 id 与创造栏实际给出的 id 不一致")

    def test_official_order_is_the_java_order(self):
        flat = [item_id for _title, ids in self.sections for item_id in ids]
        self.assertEqual(official_items(self.root), flat,
                         "official_items() 必须是创造栏的文件顺序，而不是字母序")

    def test_tuner_order_is_a_subsequence_of_the_tab_order(self):
        """微调台的左栏顺序必须是创造栏顺序的子序列（它只滤掉没有 proxy 的物品）。"""
        import icon_tuner

        order = official_items(self.root)
        rank = {item_id: index for index, item_id in enumerate(order)}
        tuner = icon_tuner.item_ids()
        self.assertTrue(tuner, "微调台没有列出任何物品")
        self.assertTrue(set(tuner).issubset(set(order)), "微调台出现了创造栏没有的 id")
        ranks = [rank[item_id] for item_id in tuner]
        self.assertEqual(ranks, sorted(ranks),
                         "微调台顺序不是创造栏顺序的子序列: " + " ".join(tuner[:8]))

    def test_component_items_stay_out_of_the_tab(self):
        # 内部渲染件（globe_sphere_render 之类）不该出现在创造栏里；这个集合非空也证明
        # ModItems.java 的注册解析没有退化成空表。
        components = set(component_items(self.root))
        self.assertTrue(components, "没有解析出任何组件件，说明 ModItems 解析坏了")
        self.assertEqual(components & tab_items(self.root), set(),
                         "组件件混进了创造栏")


if __name__ == "__main__":
    unittest.main()