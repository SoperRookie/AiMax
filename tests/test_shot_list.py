import unittest
from types import SimpleNamespace

from interfaces import ShotBriefDescription
from interfaces.environment_design import EnvironmentDesign
from utils.shot_list import render_shot_list, scene_heading, shot_rows


class ShotListTests(unittest.TestCase):
    def test_a_scene_reads_as_a_directors_table(self):
        storyboard = [
            ShotBriefDescription(idx=0, is_last=False, cam_idx=0, visual_desc="long text", audio_desc="[Sound Effect] 狗叫", shot_type="黑底字幕", summary="“十分钟前”", sound="狗叫声先入"),
            ShotBriefDescription(idx=1, is_last=True, cam_idx=1, visual_desc="long text", audio_desc="", shot_type="远景，跟拍", summary="少年甩着名牌包走在街上|吊儿郎当", sound=""),
        ]
        environment = EnvironmentDesign(title="现代街头（白天，写实暖色）", location="一条街", time_and_weather="白天", lighting="暖", color_palette="暖色", atmosphere="轻松")
        self.assertEqual(
            render_shot_list(storyboard, environment, scene_number=1, first_number=4),
            "## 场景一：现代街头（白天，写实暖色）\n\n"
            "| # | 景别/运镜 | 画面 | 台词/音效 |\n"
            "| --- | --- | --- | --- |\n"
            "| 4 | 黑底字幕 | “十分钟前” | 狗叫声先入 |\n"
            "| 5 | 远景，跟拍 | 少年甩着名牌包走在街上\\|吊儿郎当 | — |\n",
        )

    def test_english_content_gets_english_headings(self):
        shot = SimpleNamespace(idx=0, visual_desc="x", audio_desc="", shot_type="Close-up", summary="A hand on the door", sound="Knock")
        text = render_shot_list([shot], None, scene_number=2)
        self.assertTrue(text.startswith("## Scene 2\n\n| # | Shot / camera | Picture | Dialogue / sound |\n"))
        self.assertIn("| 1 | Close-up | A hand on the door | Knock |", text)

    def test_older_storyboards_are_summarised_from_their_long_descriptions(self):
        old = {"idx": 0, "visual_desc": "中景，<老猫>站在书架前。镜头缓缓推进，灰尘在光里浮动。", "audio_desc": "[Sound Effect] 挂钟滴答\n[Speaker] 老猫（低沉）：好，但你得先告诉我你的名字。"}
        silent = {"idx": 1, "visual_desc": "Wide shot of the shop", "audio_desc": "[Ambient Sound] Rain on the window. Distant traffic."}
        self.assertEqual(shot_rows([old, silent]), [
            {"number": 1, "shot_type": "", "summary": "中景，老猫站在书架前", "sound": "老猫：“好，但你得先告诉我你的名字。”"},
            {"number": 2, "shot_type": "", "summary": "Wide shot of the shop", "sound": "Rain on the window"},
        ])

    def test_heading_falls_back_to_the_location(self):
        environment = {"location": "狭长的旧书店，书架顶到天花板。木地板吱呀作响"}
        self.assertEqual(scene_heading(12, environment), "场景十二：狭长的旧书店，书架顶到天花板")
        self.assertEqual(scene_heading(None, None), "场景")
        self.assertEqual(scene_heading(3, {"title": "Old shop (night)"}, chinese=False), "Scene 3: Old shop (night)")


if __name__ == "__main__":
    unittest.main()
