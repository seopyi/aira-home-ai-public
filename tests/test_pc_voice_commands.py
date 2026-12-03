import unittest
from unittest.mock import patch

from tests.test_support import ensure_test_import_paths

ensure_test_import_paths()
import pc_controller as pc


class PCVoiceCommandTests(unittest.TestCase):
    def test_mentions_questions_quotes_and_negations_do_not_control_the_pc(self):
        phrases = (
            "내일 할 일로 메모 정리 적어줘", "메모 저장해줘", "설정 어떻게 해", "계산기 사용법 알려줘",
            "잠자기 전에 내일 일정 정리해줘", "컴퓨터 절전 모드가 뭐야?", "어제 화면 잠금 했어",
            "메모장 열지 마", "컴퓨터 꺼줘라고 말하면 되는 거야?", '"컴퓨터 꺼줘"',
            "크롬 열어줘라고 친구가 말했어", "컴퓨터 꺼줘 그리고 우유 사기 할일 추가해줘",
        )
        with patch.object(pc.subprocess, "Popen") as process, patch.object(pc.subprocess, "run") as run, patch.object(pc.webbrowser, "open") as browser:
            for phrase in phrases:
                with self.subTest(phrase=phrase):
                    self.assertIsNone(pc.handle_pc_command(phrase))
            process.assert_not_called()
            run.assert_not_called()
            browser.assert_not_called()

    def test_explicit_app_website_and_power_commands_still_work(self):
        cases = (("메모장 열어줘", "try_open_app"), ("크롬 좀 켜줘", "try_open_app"),
                 ("유튜브 열어 줄래?", "try_open_website"), ("컴퓨터 절전 모드로 전환해줘", "sleep_pc"),
                 ("화면 잠가줘", "lock_pc"), ("컴퓨터 꺼줘", "shutdown_pc"), ("종료 취소해줘", "cancel_shutdown"))
        # 크롬 is listed for macOS only; the parsing is the same on every host.
        for phrase, target in cases:
            with self.subTest(phrase=phrase), patch.object(pc, "_APP_MAP", pc._APP_MAP_MAC), \
                    patch.object(pc, target, return_value=(True, "ok")) as action:
                self.assertEqual(pc.handle_pc_command(phrase), (True, "ok"))
                action.assert_called_once()


if __name__ == "__main__":
    unittest.main()
