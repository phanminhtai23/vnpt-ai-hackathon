"""Inspect completed gui.local jobs offline. No reference answers or task state access."""

import argparse
import json
from collections import Counter
from pathlib import Path


def records(path):
    if not path or not path.exists():
        return [], False
    rows = [json.loads(line) for line in path.read_text("utf8").splitlines() if line.strip()]
    if not rows or "_end" not in rows[-1]:
        return rows, False
    footer = rows.pop()
    return rows, footer.get("n") == len(rows)


def inspect(trial):
    artifacts = trial / "artifacts"
    actions, actions_ok = records(next(artifacts.rglob("action_log.jsonl"), None))
    changes, changes_ok = records(next(artifacts.rglob("db_diff.jsonl"), None))
    report_path = next(artifacts.rglob("answer.json"), None)
    trace_path = trial / "agent/trajectory.json"
    trace = json.loads(trace_path.read_text("utf8")) if trace_path.exists() else {}
    issues = []
    if trace.get("status") != "finished":
        issues.append("Agent chưa kết thúc bằng finish")
    if not actions_ok or not changes_ok:
        issues.append("Thiếu log hoặc số bản ghi khác dòng kết thúc")
    if not actions:
        issues.append("Không có thao tác màn hình")
    if not changes:
        issues.append("Không thấy thay đổi ứng dụng")
    report = {}
    if report_path is None:
        issues.append("Thiếu answer.json")
    else:
        try:
            report = json.loads(report_path.read_text("utf-8-sig"))
            if not isinstance(report, dict):
                issues.append("Báo cáo phải là JSON object")
                report = {}
        except (ValueError, OSError):
            issues.append("Không đọc được answer.json")
    identifiers = []
    if "da_duyet" in report or "tu_choi" in report:
        accepted, refused = report.get("da_duyet"), report.get("tu_choi")
        if not isinstance(accepted, list) or not isinstance(refused, dict) or not all(isinstance(x,str) for x in accepted):
            issues.append("Kiểm tra cấu trúc da_duyet, tu_choi")
        else:
            identifiers = accepted + list(refused)
            if len(identifiers) != len(set(identifiers)):
                issues.append("Mã trùng trong báo cáo")
            if not identifiers and changes:
                issues.append("Có thay đổi nhưng danh sách quyết định rỗng")
            rows = [json.dumps(c.get("row", {}), ensure_ascii=False) for c in changes]
            for item in identifiers:
                needle = json.dumps(item, ensure_ascii=False)
                if not any(needle in row for row in rows):
                    issues.append(f"Không đối chiếu được {item} trong bản ghi thay đổi")
                elif item in refused and not any(
                    needle in row and json.dumps(refused[item], ensure_ascii=False) in row for row in rows
                ):
                    issues.append(f"Không tìm thấy lý do từ chối của {item} trong cùng bản ghi")
    return {
        "trial":trial.name, "version":trace.get("harness_version"), "status":trace.get("status"),
        "turns":len(trace.get("steps", [])), "actions":len(actions),
        "action_errors":sum(row.get("ok") is False for row in actions),
        "db_changes":len(changes), "tables":dict(Counter(c.get("table","?") for c in changes)),
        "report":bool(report), "decision_ids":identifiers, "warnings":issues,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Kiểm tra artifact GUI, không tính điểm nghiệp vụ.")
    parser.add_argument("job", type=Path)
    args = parser.parse_args()
    trials = [p for p in args.job.iterdir() if p.is_dir() and (p/"agent").is_dir()]
    if not trials:
        parser.error("Không thấy thư mục trial trong job")
    for trial in sorted(trials):
        print(json.dumps(inspect(trial),ensure_ascii=False,indent=2))
