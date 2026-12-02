#!/usr/bin/env python3
"""报表本身要可信：有规则的方块得念成人话，没规则的方块要出现在"欠条目"里。"""
from __future__ import annotations

import sys
import unittest

import label_coverage
import variant_labels
import project_paths


class LabelCoverageTest(unittest.TestCase):
    def test_report_covers_every_multivariant_block(self):
        table = label_coverage.rows()
        self.assertTrue(table, "报表为空：多变体方块一个都没读到")
        for row in table:
            self.assertGreaterEqual(row["machine"], 0)
            self.assertLessEqual(row["machine"], row["groups"])

    def test_party_lights_labels_are_words_not_properties(self):
        specs = variant_labels.specs(project_paths.ROOT)
        self.assertIn("party_lights", specs, "彩灯的名字规则应在项目数据里")
        labels = variant_labels.label_for(
            ["attach=up,facing=north,mode=off,level=0"], specs["party_lights"])
        self.assertIsNotNone(labels, "彩灯的规则没给出名字")
        self.assertNotIn("=", labels)

    def test_no_multivariant_block_reads_as_a_property_dump(self):
        # 账本要能"关"：新增属性没写措辞时这一条会红，而不是让列表里悄悄出现 pose=wall_stack。
        table = label_coverage.rows()
        pending = [row for row in table if row["machine"]]
        self.assertEqual(pending, [], "这些方块还有面念作 name=value：" +
                         ", ".join(f"{row['block']}({row['labels'][0]})" for row in pending))


if __name__ == "__main__":
    sys.exit(unittest.main())
