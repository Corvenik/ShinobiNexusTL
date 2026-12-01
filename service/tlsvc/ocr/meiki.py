"""MeikiOCR (Japanese text detection + recognition for games), on the CPU.

Adapted from meikiocr 0.3.5 by rtr46 (Apache-2.0, https://github.com/rtr46/meikiocr), ocr.py:
  - the same pinned ONNX models, preprocessing, recognition and NMS;
  - models come from our own verified download (no Hugging Face hub);
  - OpenCV's bilinear resize is replaced by an equivalent numpy one (pixel-centre sampling,
    no antialiasing, as cv2.INTER_LINEAR), so OpenCV isn't needed;
  - CPU only, two threads, so the game and the translation model keep the rest.
"""
import unicodedata
from pathlib import Path

import numpy as np

INPUT_DET_WIDTH, INPUT_DET_HEIGHT = 960, 544
INPUT_REC_HEIGHT, INPUT_REC_WIDTH = 32, 960
INPUT_VREC_WIDTH, INPUT_VREC_HEIGHT = 32, 480
VREC_MAX_CONTENT_HEIGHT = 420
VREC_OVERLAP_PX = 64
X_OVERLAP_THRESHOLD = Y_OVERLAP_THRESHOLD = 0.3
EPSILON = 1e-6
SWAPPED_PAIRS = {"儡傀": "傀儡", "談冗": "冗談", "汰淘": "淘汰", "沱滂": "滂沱",
                 "攣痙": "痙攣", "酊酩": "酩酊", "麭麺": "麺麭", "哭慟": "慟哭"}


def resize_linear(img: np.ndarray, width: int, height: int) -> np.ndarray:
    """Bilinear resize with OpenCV INTER_LINEAR's sampling (uint8 HxWxC in and out)."""
    src_h, src_w = img.shape[:2]

    def axis(dst, src):
        f = (np.arange(dst, dtype=np.float64) + 0.5) * (src / dst) - 0.5
        i0 = np.floor(f).astype(np.int64)
        frac = f - i0
        low = i0 < 0
        i0[low], frac[low] = 0, 0.0
        high = i0 >= src - 1
        i0[high], frac[high] = src - 1, 0.0
        return i0, np.minimum(i0 + 1, src - 1), frac.astype(np.float32)

    y0, y1, fy = axis(height, src_h)
    x0, x1, fx = axis(width, src_w)
    a = img.astype(np.float32)
    rows = a[y0] * (1 - fy)[:, None, None] + a[y1] * fy[:, None, None]
    out = rows[:, x0] * (1 - fx)[None, :, None] + rows[:, x1] * fx[None, :, None]
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


class MeikiOCR:
    def __init__(self, det_path: Path, rec_path: Path, vrec_path: Path, threads: int = 2, max_batch_size: int = 8):
        import onnxruntime as ort
        ort.set_default_logger_severity(3)
        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        opts.intra_op_num_threads = threads
        opts.inter_op_num_threads = 1
        opts.add_session_config_entry("session.intra_op.allow_spinning", "0")
        opts.add_session_config_entry("session.inter_op.allow_spinning", "0")
        providers = ["CPUExecutionProvider"]
        self.det_session = ort.InferenceSession(str(det_path), sess_options=opts, providers=providers)
        self.rec_session = ort.InferenceSession(str(rec_path), sess_options=opts, providers=providers)
        self.vrec_session = ort.InferenceSession(str(vrec_path), sess_options=opts, providers=providers)
        self.max_batch_size = max_batch_size

    def run_ocr(self, image, det_threshold=0.5, rec_threshold=0.1, punct_conf_factor=1.0):
        """image: BGR uint8 HxWx3. Returns [{'bbox', 'text', 'chars': [{char, bbox, conf}], 'is_vertical'}]."""
        text_boxes = self.run_detection(image, det_threshold)
        if not text_boxes:
            return []
        results = [{"text": "", "chars": [], "is_vertical": False} for _ in text_boxes]
        h_idx, v_idx = [], []
        for i, tb in enumerate(text_boxes):
            x1, y1, x2, y2 = tb["bbox"]
            w, h = x2 - x1, y2 - y1
            if w <= 0 or h <= 0:
                continue
            (v_idx if h > w else h_idx).append(i)
        if h_idx:
            self._recognize(image, text_boxes, h_idx, results, rec_threshold, punct_conf_factor, False)
        if v_idx:
            self._recognize(image, text_boxes, v_idx, results, rec_threshold, punct_conf_factor, True)
        for tb, res in zip(text_boxes, results):
            res["bbox"] = tb["bbox"]
        return results

    def run_detection(self, image, conf_threshold=0.5):
        h, w = image.shape[:2]
        scale = min(INPUT_DET_WIDTH / w, INPUT_DET_HEIGHT / h)
        rw, rh = int(w * scale), int(h * scale)
        tensor = np.zeros((INPUT_DET_HEIGHT, INPUT_DET_WIDTH, 3), dtype=np.float32)
        tensor[:rh, :rw] = resize_linear(image, rw, rh).astype(np.float32) / 255.0
        tensor = np.transpose(tensor, (2, 0, 1))[None]
        inputs = {self.det_session.get_inputs()[0].name: tensor,
                  self.det_session.get_inputs()[1].name: np.array([[INPUT_DET_WIDTH / scale, INPUT_DET_HEIGHT / scale]],
                                                                  dtype=np.int64)}
        _, boxes, scores = self.det_session.run(None, inputs)
        boxes, scores = boxes[0], scores[0]
        keep = boxes[scores > conf_threshold]
        if keep.shape[0] == 0:
            return []
        clamped = np.clip(keep, 0, np.array([w, h, w, h])).astype(np.int32)
        out = [{"bbox": b.tolist()} for b in clamped]
        out.sort(key=lambda tb: tb["bbox"][1])
        return out

    def _recognize(self, image, text_boxes, indices, results, rec_threshold, punct_conf_factor, vertical):
        batch, valid, meta = self._prepare(image, text_boxes, indices, vertical)
        if batch is None:
            return
        chunks = [self._infer(batch[i:i + self.max_batch_size], vertical) for i in range(0, len(batch), self.max_batch_size)]
        raw = tuple(np.concatenate([c[k] for c in chunks], axis=0) for k in range(3))
        self._postprocess(raw, valid, meta, rec_threshold, results, punct_conf_factor, vertical)

    def _prepare(self, image, text_boxes, indices, vertical):
        tensors, valid, meta = [], [], []
        for i in indices:
            x1, y1, x2, y2 = text_boxes[i]["bbox"]
            crop = image[y1:y2, x1:x2]
            if crop.size == 0:
                continue
            h, w = crop.shape[:2]
            if not vertical:
                new_h = INPUT_REC_HEIGHT
                new_w = int(round(w * new_h / h))
                if new_w > INPUT_REC_WIDTH:
                    new_h = int(round(new_h * INPUT_REC_WIDTH / new_w))
                    new_w = INPUT_REC_WIDTH
                new_w, new_h = max(1, new_w), max(1, new_h)
                resized = resize_linear(crop, new_w, new_h)
                padded = np.pad(resized, ((0, INPUT_REC_HEIGHT - new_h), (0, INPUT_REC_WIDTH - new_w), (0, 0)))
                tensors.append((padded.astype(np.float32) / 255.0).transpose(2, 0, 1))
                valid.append(i)
                meta.append({"orig_bbox": [x1, y1, x2, y2], "effective_w": new_w, "effective_h": new_h})
                continue
            scale = INPUT_VREC_WIDTH / w
            if h * scale > INPUT_VREC_HEIGHT:
                max_h = VREC_MAX_CONTENT_HEIGHT
                seg_h = VREC_MAX_CONTENT_HEIGHT / scale
                stride = (VREC_MAX_CONTENT_HEIGHT - VREC_OVERLAP_PX) / scale
                starts, cur = [], y1
                while cur + seg_h < y2:
                    starts.append(cur)
                    cur += stride
                last = y2 - seg_h
                if not starts or last > starts[-1] + 1.0:
                    starts.append(last)
            else:
                max_h, starts, seg_h = INPUT_VREC_HEIGHT, [y1], y2 - y1
            for sy1_f in starts:
                sy1 = int(round(sy1_f))
                sy2 = min(int(round(sy1_f + seg_h)), y2)
                seg = image[sy1:sy2, x1:x2]
                if seg.shape[0] <= 0:
                    continue
                new_h = max(1, min(int(round(seg.shape[0] * scale)), max_h))
                resized = resize_linear(seg, INPUT_VREC_WIDTH, new_h)
                padded = np.pad(resized, ((0, INPUT_VREC_HEIGHT - new_h), (0, 0), (0, 0)))
                tensors.append((padded.astype(np.float32) / 255.0).transpose(2, 0, 1))
                valid.append(i)
                meta.append({"orig_bbox": [x1, sy1, x2, sy2], "effective_w": INPUT_VREC_WIDTH, "effective_h": new_h})
        if not tensors:
            return None, [], []
        return np.stack(tensors, axis=0), valid, meta

    def _infer(self, batch, vertical):
        if not vertical:
            size = np.array([[INPUT_REC_WIDTH, INPUT_REC_HEIGHT]], dtype=np.int64)
            return self.rec_session.run(None, {"images": batch, "orig_target_sizes": size})
        size = np.array([[INPUT_VREC_WIDTH, INPUT_VREC_HEIGHT]], dtype=np.int64)
        return self.vrec_session.run(None, {"images": batch, "orig_target_sizes": size})

    def _postprocess(self, raw, valid, meta, threshold, results, punct_conf_factor, vertical):
        labels_b, boxes_b, scores_b = raw
        candidates = {}
        for i, (labels, boxes, scores) in enumerate(zip(labels_b, boxes_b, scores_b)):
            idx, m = valid[i], meta[i]
            gx1, gy1, gx2, gy2 = m["orig_bbox"]
            cw, ch = gx2 - gx1, gy2 - gy1
            bucket = candidates.setdefault(idx, [])
            for lbl, box, scr in zip(labels, boxes, scores):
                if scr < threshold:
                    continue
                rx1, ry1, rx2, ry2 = box
                if not vertical:
                    ew = m["effective_w"]
                    if rx1 >= ew:
                        continue
                    rx1, rx2 = min(rx1, ew), min(rx2, ew)
                    cx1, cx2 = rx1 / ew * cw, rx2 / ew * cw
                    cy1, cy2 = ry1 / INPUT_REC_HEIGHT * ch, ry2 / INPUT_REC_HEIGHT * ch
                    b = [gx1 + int(cx1), gy1 + int(cy1), gx1 + int(cx2), gy1 + int(cy2)]
                    bucket.append({"char": chr(int(lbl)), "bbox": b, "conf": float(scr), "interval": (b[0], b[2])})
                else:
                    eh = m["effective_h"]
                    if ry1 >= eh:
                        continue
                    ry1, ry2 = min(ry1, eh), min(ry2, eh)
                    cx1, cx2 = rx1 / INPUT_VREC_WIDTH * cw, rx2 / INPUT_VREC_WIDTH * cw
                    cy1, cy2 = ry1 / eh * ch, ry2 / eh * ch
                    b = [gx1 + int(cx1), gy1 + int(cy1), gx1 + int(cx2), gy1 + int(cy2)]
                    if b[3] <= b[1]:
                        continue
                    bucket.append({"char": chr(int(lbl)), "bbox": b, "conf": float(scr), "interval": (b[1], b[3])})
        limit = Y_OVERLAP_THRESHOLD if vertical else X_OVERLAP_THRESHOLD
        for idx, cands in candidates.items():
            if punct_conf_factor != 1.0:
                for c in cands:
                    if unicodedata.category(c["char"]).startswith("P"):
                        c["conf"] *= punct_conf_factor
            cands.sort(key=lambda c: c["conf"], reverse=True)
            accepted, spans = [], []
            for c in cands:
                c1, c2 = c["interval"]
                overlap = False
                for a1, a2 in spans:
                    if c1 >= a2 or a1 >= c2:
                        continue
                    inter = max(0, min(c2, a2) - max(c1, a1))
                    if inter / min(c2 - c1 + EPSILON, a2 - a1 + EPSILON) > limit:
                        overlap = True
                        break
                if not overlap:
                    accepted.append(c)
                    spans.append(c["interval"])
            accepted.sort(key=lambda c: c["interval"][0])
            chars = [{"char": c["char"], "bbox": c["bbox"], "conf": c["conf"]} for c in accepted]
            text = "".join(c["char"] for c in chars)
            for wrong, right in SWAPPED_PAIRS.items():
                k = text.find(wrong)
                if k != -1 and k + 1 < len(chars):
                    text = text[:k] + right + text[k + 2:]
                    chars[k]["char"], chars[k + 1]["char"] = chars[k + 1]["char"], chars[k]["char"]
            results[idx] = {"text": text, "chars": chars, "is_vertical": vertical}
