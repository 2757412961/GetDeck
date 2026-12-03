"""Fit the board plane to visible slot borders instead of stretching a screen-percentage grid."""
import cv2
import numpy as np

from .config import DEFAULT

ROWS = {"opponentSpell": 0, "opponentMonster": 1, "selfMonster": 3, "selfSpell": 4}


def border_anchors(image):
    h, w = image.shape[:2]
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    anchors = {}
    for source in (gray, cv2.createCLAHE(2, (8, 8)).apply(gray)):
        for low, high in ((10, 30), (20, 60), (35, 100)):
            edge = cv2.Canny(cv2.GaussianBlur(source, (3, 3), 0), low, high)
            for kernel in (None, 3, 5):
                mask = edge if kernel is None else cv2.morphologyEx(edge, cv2.MORPH_CLOSE, np.ones((kernel, kernel), np.uint8))
                contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
                for contour in contours:
                    area = cv2.contourArea(contour)
                    if not 0.001 * h * w < area < 0.014 * h * w:
                        continue
                    x, y, bw, bh = cv2.boundingRect(contour)
                    if not 0.65 < bw / bh < 1.65 or not 0.035 < bw / w < 0.10 or not 0.045 < bh / h < 0.15:
                        continue
                    polygon = cv2.approxPolyDP(contour, 0.025 * cv2.arcLength(contour, True), True)
                    if not 6 <= len(polygon) <= 10 or not cv2.isContourConvex(polygon):
                        continue
                    hull_area = cv2.contourArea(cv2.convexHull(polygon))
                    if hull_area <= 0 or cv2.contourArea(polygon) / hull_area < 0.97:
                        continue
                    cx, cy = (x + bw / 2) / w, (y + bh / 2) / h
                    for region, row in ROWS.items():
                        l, t, r, b = DEFAULT["regions"][region]
                        col = round((cx - l) / (r - l) * 5 - 0.5)
                        if not 0 <= col < 5:
                            continue
                        expected_x = l + (col + 0.5) * (r - l) / 5
                        if abs(cx - expected_x) > 0.035 or abs(cy - (t + b) / 2) > 0.045:
                            continue
                        key = region, col
                        candidate = {"region": region, "column": col, "row": row,
                                     "center": [x + bw / 2, y + bh / 2], "polygon": polygon[:, 0].tolist(), "area": area}
                        # Prefer the outer slot border over a smaller nested decoration.
                        if key not in anchors or anchors[key]["area"] < area:
                            anchors[key] = candidate
    return list(anchors.values())


def fit_board(image, anchors=None):
    h, w = image.shape[:2]
    anchors = border_anchors(image) if anchors is None else anchors
    empty = {"verified": False, "anchors": anchors, "slots": {}, "reason": "格子边缘证据不足，未生成精确网格"}
    if len(anchors) < 6 or len({a["row"] for a in anchors}) < 3 or len({a["column"] for a in anchors}) < 3:
        return empty
    logical = np.float32([[a["column"], a["row"]] for a in anchors])
    observed = np.float32([a["center"] for a in anchors])
    threshold = min(h, w) * 0.012
    transform, mask = cv2.findHomography(logical, observed, 0)
    if transform is not None:
        errors = np.linalg.norm(cv2.perspectiveTransform(logical[None], transform)[0] - observed, axis=1)
        if np.max(errors) > threshold:
            transform, mask = cv2.findHomography(logical, observed, cv2.RANSAC, threshold)
        else:
            mask = np.ones((len(anchors), 1), dtype=np.uint8)
    if transform is None or mask is None:
        return empty
    inliers = mask[:, 0].astype(bool)
    accepted = [a for a, keep in zip(anchors, inliers) if keep]
    if len(accepted) < max(6, len(anchors) * 0.8) or len({a["row"] for a in accepted}) < 3:
        return empty
    projected = cv2.perspectiveTransform(logical[None], transform)[0]
    rms = float(np.sqrt(np.mean(np.sum((projected[inliers] - observed[inliers]) ** 2, axis=1))))
    if rms > min(h, w) * 0.006:
        return empty
    inverse = np.linalg.inv(transform)
    sizes = {"monster": [], "spell": []}
    for anchor in accepted:
        points = cv2.perspectiveTransform(np.float32(anchor["polygon"])[None], inverse)[0]
        size = np.ptp(points, axis=0)
        if not (0.45 < size[0] < 1.1 and 0.3 < size[1] < 1.1):
            return empty
        sizes["spell" if anchor["region"].endswith("Spell") else "monster"].append(size)
    # Both glyph shapes need evidence; spell and monster slots need not have the same height.
    if any(not values for values in sizes.values()):
        return empty
    sizes = {key: np.median(value, axis=0) for key, value in sizes.items()}
    octagon = np.float32([[-0.25, -0.5], [0.25, -0.5], [0.5, -0.25], [0.5, 0.25],
                         [0.25, 0.5], [-0.25, 0.5], [-0.5, 0.25], [-0.5, -0.25]])
    lookup = {(a["region"], a["column"]): a for a in accepted}
    cells = {region: [(col, row) for col in range(5)] for region, row in ROWS.items()}
    cells.update(extraMonsterLeft=[(1, 2)], extraMonsterRight=[(3, 2)], selfField=[(-1, 3)], opponentField=[(5, 1)])
    slots = {}
    for region, coordinates in cells.items():
        slots[region] = []
        for index, (col, row) in enumerate(coordinates, 1):
            anchor = lookup.get((region, col))
            kind = "spell" if region.endswith("Spell") else "monster"
            points = cv2.perspectiveTransform((octagon * sizes[kind] + [col, row]).astype(np.float32)[None], transform)[0]
            center = cv2.perspectiveTransform(np.float32([[[col, row]]]), transform)[0, 0]
            if anchor:
                points = np.float32(anchor["polygon"])
                center = np.float32(anchor["center"])
            normalized = points / [w, h]
            if not np.isfinite(normalized).all() or (normalized < 0).any() or (normalized > 1).any():
                return empty
            slots[region].append({"index": index, "polygon": normalized.tolist(), "center": (center / [w, h]).tolist(),
                                  "source": "edges" if anchor else "grid-fit"})
    return {"verified": True, "anchors": accepted, "slots": slots, "rmsPixels": rms,
            "reason": "已用实际格子边缘拟合棋盘；非直接观测格子仍标为投影推算"}
