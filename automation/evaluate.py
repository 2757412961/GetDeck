"""Compare an inspect JSON with independently annotated visible cards.

Usage: python -m automation.evaluate labels.json inspect.json
A missing ids list leaves identity unscored. Boxes use screenshot pixels.
"""
import argparse
import json
from pathlib import Path

from .vision import overlap


def evaluate(labels, prediction):
    if labels["size"] != prediction["size"]:
        raise ValueError("标注与检测结果的画面尺寸不同")
    report = {}
    for name, regions in (("hand", {"hand"}), ("field", {"selfMonster", "selfSpell", "selfField"})):
        truth = [c for c in labels["cards"] if c["region"] in regions]
        detected = [c for c in prediction["cards"] if c["region"] in regions]
        # One-to-one matching, highest IoU first within the same table region.
        pairs = sorted(((overlap(t["box"], d["box"]), i, j)
                        for i, t in enumerate(truth) for j, d in enumerate(detected)
                        if t["region"] == d["region"]), reverse=True)
        matched, used = set(), set()
        counts = dict(visible=len(truth), missed=0, extra=0, correct=0, wrong=0, unknown=0, unlabelled=0)
        for score, i, j in pairs:
            if score < 0.5:
                break
            if i in matched or j in used:
                continue
            matched.add(i)
            used.add(j)
            ids, cid = truth[i].get("ids"), detected[j].get("cardId")
            if ids is None:
                counts["unlabelled"] += 1
            elif cid is None:
                counts["unknown"] += 1
            else:
                counts["correct" if cid in ids else "wrong"] += 1
        counts["missed"] = len(truth) - len(matched)
        counts["extra"] = len(detected) - len(used)
        report[name] = counts
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    parser.add_argument("prediction", type=Path)
    args = parser.parse_args()
    print(json.dumps(evaluate(json.loads(args.labels.read_text(encoding="utf-8")),
                              json.loads(args.prediction.read_text(encoding="utf-8"))), indent=2))
