"""病例对话数据校验脚本
Usage: python scripts/validate_triage_dialogue_data.py
"""
import io, json, os, sys
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

BASE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "triage_data")
CASE_DIRS = ["cases", "cases_dynamic"]

PLACEHOLDER = {"根据病例资料回答。", "根据病例资料回答", "根据病例资料回答该项内容。"}


def normalize_answer(text):
    return str(text or "").strip().strip('"').strip("'").strip()


def configure_stdout():
    # Windows 控制台默认 GBK，命令行直接运行时中文/符号输出需强制 UTF-8。
    # 作为模块被 pytest 或其他服务导入时不能改写 sys.stdout，否则会破坏输出捕获。
    if hasattr(sys.stdout, "buffer"):
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")


def validate():
    issues = []
    for subdir in CASE_DIRS:
        d = os.path.join(BASE, subdir)
        if not os.path.isdir(d):
            continue
        for fname in sorted(os.listdir(d)):
            if not fname.endswith(".json"):
                continue
            path = os.path.join(d, fname)
            with open(path, "r", encoding="utf-8") as f:
                case = json.load(f)

            cid = case.get("external_id", fname)
            initial = case.get("initial_exposure", {}) or {}
            chief = str(initial.get("chief_complaint", "")).strip().strip('"').strip("'")
            opening = str(initial.get("opening_line", "")).strip().strip('"').strip("'")

            required_questions = case.get("required_questions") or []
            for question in required_questions:
                qid = question.get("id", "?")
                answer = normalize_answer(question.get("answer"))
                if not answer:
                    issues.append(f"[EMPTY_REQUIRED_ANSWER] {cid} / {qid}: 无 required_questions.answer")
                elif answer in PLACEHOLDER:
                    issues.append(f"[PLACEHOLDER_REQUIRED_ANSWER] {cid} / {qid}: {answer[:40]}")

            state = case.get("dialogue_state_machine", {})
            slots = state.get("slots", [])
            # Check 1: empty answer_facts
            for slot in slots:
                sid = slot.get("slot_id", "?")
                facts = slot.get("answer_facts") or []
                if not facts or not normalize_answer(facts[0]):
                    issues.append(f"[EMPTY] {cid} / {sid}: 无 answer_facts")

            # Check 2: placeholder answers
            for slot in slots:
                sid = slot.get("slot_id", "?")
                facts = slot.get("answer_facts") or []
                first = normalize_answer(facts[0]) if facts else ""
                if first in PLACEHOLDER:
                    issues.append(f"[PLACEHOLDER] {cid} / {sid}: {first[:40]}")

            # Check 3: non-chief slots duplicating chief/opening
            for slot in slots:
                sid = slot.get("slot_id", "?")
                if "chief" in sid.lower() or "主诉" in slot.get("label", ""):
                    continue
                facts = slot.get("answer_facts") or []
                first = normalize_answer(facts[0]) if facts else ""
                if first and (first == chief or first == opening):
                    issues.append(f"[DUP_CHIEF] {cid} / {sid}: = chief/opening line")

            # Check 4: same answer across >2 non-chief slots
            answer_counts = defaultdict(list)
            for slot in slots:
                sid = slot.get("slot_id", "?")
                if "chief" in sid.lower() or "主诉" in slot.get("label", ""):
                    continue
                facts = slot.get("answer_facts") or []
                first = normalize_answer(facts[0]) if facts else ""
                if first:
                    answer_counts[first].append(sid)
            for ans, sids in answer_counts.items():
                if len(sids) > 2:
                    issues.append(f"[DUPLICATE_{len(sids)}x] {cid}: same answer across slots {sids[:4]}")

    # Report
    if issues:
        print(f"=== 发现 {len(issues)} 个问题 ===")
        for issue in issues:
            print(f"  {issue}")
    else:
        print("=== 全部通过 ✅ === 无占位答案、无重复主诉、无空 slot/required answer")

    return issues


if __name__ == "__main__":
    configure_stdout()
    issues = validate()
    sys.exit(1 if issues else 0)
