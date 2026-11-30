import unittest
from types import SimpleNamespace

from utils.dialogue import dialogue_plan, parse_dialogue


class DialogueTests(unittest.TestCase):
    def test_spoken_lines_keep_speaker_and_manner(self):
        audio = (
            '[Sound Effect] Soft thump. [Speaker] Hǔgē (whispering): "The vines grow where the moonbeam touches the moss." '
            "[Ambient Sound] Gentle rustling. [Speaker] 胖橘：“快跟上！\n相信我！” [Speaker] 旁白（低沉）：‘夜深了。’"
        )
        self.assertEqual(parse_dialogue(audio), [
            {"speaker": "Hǔgē", "manner": "whispering", "line": "The vines grow where the moonbeam touches the moss."},
            {"speaker": "胖橘", "manner": "", "line": "快跟上！ 相信我！"},
            {"speaker": "旁白", "manner": "低沉", "line": "夜深了。"},
        ])

    def test_lines_without_quotation_marks_are_read_too(self):
        audio = "[Sound Effect] 挂钟的滴答声\n[Speaker] 无名之书（轻柔而期待）：带我去看日出。\n[Speaker] 老猫（低沉温和）：好，但你得先告诉我你的名字。"
        self.assertEqual(parse_dialogue(audio), [
            {"speaker": "无名之书", "manner": "轻柔而期待", "line": "带我去看日出。"},
            {"speaker": "老猫", "manner": "低沉温和", "line": "好，但你得先告诉我你的名字。"},
        ])
        self.assertEqual(parse_dialogue("[Speaker] Fox: 「跟我回家」")[0]["line"], "跟我回家")

    def test_sound_without_speech_has_no_dialogue(self):
        self.assertEqual(parse_dialogue("[Sound Effect] wind. [Ambient Sound] birds."), [])
        self.assertEqual(parse_dialogue("[Speaker] Fox sighs, saying nothing."), [])
        self.assertEqual(parse_dialogue(""), [])

    def test_plan_lists_lines_by_shot(self):
        shots = [
            SimpleNamespace(idx=0, audio_desc='[Speaker] Fox: "Hello."'),
            {"idx": 1, "audio_desc": "[Ambient Sound] Snow falling."},
            {"idx": 2, "audio_desc": '[Speaker] Rabbit (shivering): "I am lost." [Speaker] Fox: "Follow me."'},
        ]
        self.assertEqual(dialogue_plan(shots), [
            {"shot_idx": 0, "speaker": "Fox", "manner": "", "line": "Hello."},
            {"shot_idx": 2, "speaker": "Rabbit", "manner": "shivering", "line": "I am lost."},
            {"shot_idx": 2, "speaker": "Fox", "manner": "", "line": "Follow me."},
        ])


if __name__ == "__main__":
    unittest.main()
